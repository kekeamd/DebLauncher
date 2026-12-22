# Fichier réalisé avec une assistance IA.
"""Tests unitaires du cœur métier, sans GTK ni outils externes."""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import apt, locks, state, versions  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    DEFAULT_IDLE_SECONDS,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)


class VersionsTest(unittest.TestCase):
    def test_package_names_and_architectures(self):
        self.assertEqual(versions.validate_package_name("libgtk-3-0"), "libgtk-3-0")
        self.assertEqual(versions.validate_package_name("g++"), "g++")
        for invalid in ("", "Gimp", "a", "-foo", "foo bar", "foo/bar", None):
            with self.assertRaises(versions.VersionError):
                versions.validate_package_name(invalid)
        self.assertEqual(versions.validate_architecture("amd64"), "amd64")
        with self.assertRaises(versions.VersionError):
            versions.validate_architecture("AMD 64")

    def test_debian_version_compare(self):
        cases = [
            ("1.0", "1.0", 0),
            ("1.0", "1.0-0", 0),
            ("1.0~rc1", "1.0", -1),
            ("1.0~~", "1.0~", -1),
            ("1.0~", "1.0", -1),
            ("1:1.0", "2.0", 1),
            ("1.0-1", "1.0-2", -1),
            ("1.0", "1.0-1", -1),
            ("1.0a", "1.0", 1),
            ("1.0+git1", "1.0", 1),
            ("1.0-1ubuntu1", "1.0-1", 1),
            ("2.10.36-2", "2.10.36-10", -1),
            ("1.2+really1.1", "1.2", 1),
            ("0:1.0", "1.0", 0),
        ]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(versions.compare_versions(left, right), expected)
                self.assertEqual(
                    versions.compare_versions(right, left), -expected
                )

    def test_architecture_compatibility(self):
        self.assertTrue(versions.architecture_compatible("all", "amd64"))
        self.assertTrue(versions.architecture_compatible("amd64", "amd64"))
        self.assertFalse(versions.architecture_compatible("arm64", "amd64"))

    def test_update_decision(self):
        self.assertEqual(versions.decide_update("1.0", "1.1", STATUS_OK), "update")
        with self.assertRaises(versions.VersionError):
            versions.decide_update("1.0", "1.0", STATUS_OK)
        with self.assertRaises(versions.VersionError):
            versions.decide_update("2.0", "1.9", STATUS_OK)
        self.assertEqual(
            versions.decide_update("1.0", "1.0", STATUS_NEEDS_REPAIR), "reinstall"
        )
        self.assertEqual(
            versions.decide_update("1.0", "1.1", STATUS_NEEDS_REPAIR), "update"
        )
        with self.assertRaises(versions.VersionError):
            versions.decide_update("2.0", "1.9", STATUS_NEEDS_REPAIR)


class AptTest(unittest.TestCase):
    SIMULATION = """\
Reading package lists...
Note, selecting 'gimp' instead of './gimp.deb'
The following additional packages will be installed:
  libgegl-0.4-0 libgimp2.0
The following packages will be REMOVED:
  old-plugin
The following NEW packages will be installed:
  gimp libgegl-0.4-0 libgimp2.0
The following packages will be upgraded:
  libcurl4
Need to get 1,600 kB of archives.
After this operation, 3,456 kB of additional disk space will be used.
Inst libgegl-0.4-0 (1:0.4.44-1 amd64 [2.1 MB])
Inst libgimp2.0 (2.10.36-2 amd64 [5.8 MB])
Inst gimp (2.10.36-2 amd64 [121.5 MB])
Inst libcurl4 [8.5.0-2ubuntu10] (8.5.0-2ubuntu10.1 amd64 [0.3 MB])
Remv old-plugin [1.0]
Conf gimp (2.10.36-2 amd64 [121.5 MB])
"""

    def test_parse_install_plan(self):
        plan = apt.parse_plan(self.SIMULATION)
        self.assertEqual(len(plan.installs), 4)
        self.assertEqual(plan.installs[0].name, "libgegl-0.4-0")
        self.assertEqual(plan.installs[0].version, "1:0.4.44-1")
        self.assertEqual(plan.installs[0].architecture, "amd64")
        self.assertEqual(plan.installs[0].size, "2.1 MB")
        self.assertEqual(plan.download_size, "1,600 kB")
        self.assertEqual(plan.disk_space, "3,456 kB")
        self.assertEqual(plan.removes[0].name, "old-plugin")
        self.assertEqual(
            [entry.name for entry in plan.dependencies("gimp")],
            ["libgegl-0.4-0", "libgimp2.0", "libcurl4"],
        )
        self.assertEqual([entry.name for entry in plan.upgrades()], ["libcurl4"])

    def test_parse_size_and_uninstall_plan(self):
        self.assertEqual(apt.parse_size_bytes("1,600 kB"), 1600000)
        self.assertEqual(apt.parse_size_bytes("2.1 MB"), 2100000)
        self.assertIsNone(apt.parse_size_bytes("beaucoup"))
        uninstall = """\
Remv gimp [2.10.36-2]
Purg gimp-data [2.10.36-2]
Remv libgimp2.0 [2.10.36-2]
After this operation, 42 MB disk space will be freed.
"""
        plan = apt.parse_uninstall_plan(uninstall)
        self.assertEqual(
            [entry.name for entry in plan.removes],
            ["gimp", "gimp-data", "libgimp2.0"],
        )
        with self.assertRaises(apt.AptError):
            apt.parse_uninstall_plan("rien")

    def test_parse_sizes(self):
        output = (
            "Need to get 133 kB of archives.\n"
            "After this operation, 752 kB of additional disk space will be used.\n"
        )
        self.assertEqual(apt.parse_sizes(output), ("133 kB", "752 kB", False))
        freed = (
            "Need to get 133 kB of archives.\n"
            "After this operation, 42 MB disk space will be freed.\n"
        )
        self.assertEqual(apt.parse_sizes(freed), ("133 kB", "42 MB", True))
        self.assertEqual(apt.parse_sizes(""), ("", "", False))
        cases = (
            ("Need to get 123 MB of archives.\n", "123 MB"),
            ("Need to get 18.8 MB/23.5 MB of archives.\n", "18.8 MB"),
            ("Need to get 0 B/23.5 MB of archives.\n", "0 B"),
            ("Need to get 1,600 kB/2,048 kB of archives.\n", "1,600 kB"),
        )
        for line, expected in cases:
            with self.subTest(line=line):
                output = (
                    line
                    + "After this operation, 752 kB of additional disk space will be used.\n"
                )
                self.assertEqual(
                    apt.parse_sizes(output), (expected, "752 kB", False)
                )

    def test_classify_errors(self):
        self.assertEqual(
            apt.classify_apt_error("E: Unable to correct problems, you have held broken packages."),
            "conflict",
        )
        self.assertEqual(
            apt.classify_apt_error("The following packages have unmet dependencies:"),
            "conflict",
        )
        self.assertEqual(
            apt.classify_apt_error("E: Failed to fetch http://deb.debian.org/..."),
            "fatal",
        )
        self.assertEqual(
            apt.classify_apt_error("E: Unable to acquire the dpkg frontend lock"),
            "fatal",
        )
        self.assertEqual(
            apt.classify_apt_error("dpkg-deb: error: './x.deb' is not a Debian format archive"),
            "fatal",
        )
        self.assertEqual(apt.classify_apt_error("une erreur inconnue"), "fatal")

    def test_desktop_entries(self):
        files = [
            "/usr/share/applications/gimp.desktop",
            "/usr/bin/gimp",
            "/usr/share/icons/hicolor/256x256/apps/gimp.png",
            "/usr/share/applications/../evil.desktop",
        ]
        self.assertTrue(apt.has_desktop_entry(files))
        self.assertEqual(apt.desktop_entries(files), ["/usr/share/applications/gimp.desktop"])
        self.assertFalse(apt.has_desktop_entry(["/usr/bin/gimp"]))


class StateTest(unittest.TestCase):
    def make_app(self, container="deblauncher", status=STATUS_OK, reason=""):
        return {
            "id": "gimp",
            "display_name": "GIMP",
            "package_name": "gimp",
            "version": "2.10.36-2",
            "architecture": "amd64",
            "container_name": container,
            "status": status,
            "repair_reason": reason,
            "desktop_entry_paths": ["/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"],
            "icon_paths": [],
            "data_name_hints": ["gimp", "GIMP"],
            "installed_at": "2026-12-17T10:00:00+00:00",
            "updated_at": "2026-12-17T10:00:00+00:00",
        }

    def make_primary(self):
        return {
            "name": "deblauncher",
            "primary": True,
            "image": "debian:stable",
            "order": 0,
        }

    def test_default_state_valid(self):
        state.validate_state(state.default_state())
        self.assertEqual(
            state.default_state()["settings"]["container_idle_stop_seconds"],
            DEFAULT_IDLE_SECONDS,
        )
        self.assertEqual(state.clamp_idle_seconds(1), 30)
        self.assertEqual(state.clamp_idle_seconds(99999), 3600)
        with self.assertRaises(state.StateError):
            state.clamp_idle_seconds(True)

    def test_validate_invariants(self):
        current = state.default_state()
        current["containers"].append(self.make_primary())
        current["apps"].append(self.make_app())
        state.validate_state(current)

        duplicate = json.loads(json.dumps(current))
        duplicate["containers"].append(self.make_primary())
        with self.assertRaises(state.StateError):
            state.validate_state(duplicate)

        wrong_name = json.loads(json.dumps(current))
        wrong_name["containers"].append(
            {"name": "deblauncher-1", "primary": False, "image": "x", "order": 1}
        )
        with self.assertRaises(state.StateError):
            state.validate_state(wrong_name)

        bad_status = json.loads(json.dumps(current))
        bad_status["apps"][0]["status"] = STATUS_NEEDS_REPAIR
        bad_status["apps"][0]["repair_reason"] = ""
        with self.assertRaises(state.StateError):
            state.validate_state(bad_status)

        bad_reason = json.loads(json.dumps(current))
        bad_reason["apps"][0]["status"] = STATUS_NEEDS_REPAIR
        bad_reason["apps"][0]["repair_reason"] = "inconnue"
        with self.assertRaises(state.StateError):
            state.validate_state(bad_reason)

        orphan_app = json.loads(json.dumps(current))
        orphan_app["containers"] = []
        with self.assertRaises(state.StateError):
            state.validate_state(orphan_app)

        bad_seconds = json.loads(json.dumps(current))
        bad_seconds["settings"]["container_idle_stop_seconds"] = 10
        with self.assertRaises(state.StateError):
            state.validate_state(bad_seconds)

    def test_save_load_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            current = state.default_state()
            store.save(current)
            self.assertTrue(os.path.exists(store.state_path))
            current["settings"]["deb_association_prompted"] = True
            store.save(current)
            self.assertTrue(os.path.exists(store.backup_path))
            with open(store.backup_path, encoding="utf-8") as handle:
                backup = json.load(handle)
            self.assertFalse(backup["settings"]["deb_association_prompted"])
            loaded = store.load()
            self.assertEqual(loaded.status, "ok")
            self.assertTrue(loaded.state["settings"]["deb_association_prompted"])

    def test_corrupt_state_restores_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            store.save(state.default_state())
            current = state.default_state()
            current["settings"]["deb_association_prompted"] = True
            store.save(current)
            with open(store.state_path, "w", encoding="utf-8") as handle:
                handle.write("{pas du json")
            loaded = store.load()
            self.assertEqual(loaded.status, "restored_backup")
            self.assertFalse(loaded.state["settings"]["deb_association_prompted"])
            restored = store.load()
            self.assertEqual(restored.status, "ok")

    def test_corrupt_state_and_backup_gives_empty_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            store.save(state.default_state())
            for path in (store.state_path, store.backup_path):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write("x")
            loaded = store.load()
            self.assertEqual(loaded.status, "empty_lost")
            self.assertEqual(loaded.state, state.default_state())

    def test_missing_files_gives_empty_new(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            loaded = store.load()
            self.assertEqual(loaded.status, "empty_new")

    def test_newer_schema_is_readonly(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            raw = {"schema_version": STATE_SCHEMA_VERSION + 1, "future": True}
            with open(store.state_path, "w", encoding="utf-8") as handle:
                json.dump(raw, handle)
            loaded = store.load()
            self.assertEqual(loaded.status, "readonly_newer")
            self.assertTrue(loaded.readonly)
            with self.assertRaises(state.StateError):
                store.save(loaded.state)

    def test_older_schema_is_migrated(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            raw = {
                "schema_version": 0,
                "settings": {"deb_association_prompted": False},
            }
            with open(store.state_path, "w", encoding="utf-8") as handle:
                json.dump(raw, handle)
            loaded = store.load()
            self.assertEqual(loaded.status, "migrated")
            self.assertEqual(loaded.state["schema_version"], STATE_SCHEMA_VERSION)
            self.assertEqual(
                loaded.state["settings"]["container_idle_stop_seconds"],
                DEFAULT_IDLE_SECONDS,
            )
            self.assertEqual(loaded.state["containers"], [])
            self.assertEqual(loaded.state["apps"], [])
            with open(store.backup_path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle)["schema_version"], 0)


class LocksTest(unittest.TestCase):
    def test_operation_lock_is_exclusive(self):
        with tempfile.TemporaryDirectory() as directory:
            first = locks.OperationLock(directory)
            second = locks.OperationLock(directory)
            self.assertFalse(first.is_locked_by_other())
            first.acquire()
            try:
                self.assertTrue(first.held())
                self.assertTrue(second.is_locked_by_other())
                with self.assertRaises(locks.OperationBusy):
                    second.acquire()
            finally:
                first.release()
            self.assertFalse(second.is_locked_by_other())
            with second.held_operation():
                self.assertTrue(second.held())
            self.assertFalse(second.held())

    def test_references_are_added_filtered_and_purged(self):
        with tempfile.TemporaryDirectory() as directory:
            path = locks.add_reference(directory, "deblauncher", "gimp")
            self.assertTrue(os.path.exists(path))
            active = locks.active_references(directory)
            self.assertEqual(len(active), 1)
            self.assertEqual(active[0]["app_id"], "gimp")
            self.assertEqual(
                len(locks.active_references(directory, container="deblauncher-2")), 0
            )
            self.assertEqual(
                len(locks.active_references(directory, app_id="gimp")), 1
            )
            refs_dir = os.path.dirname(path)
            stale = os.path.join(refs_dir, "999999-1.json")
            with open(stale, "w", encoding="utf-8") as handle:
                json.dump(
                    {
                        "pid": 999999,
                        "start_time": "1",
                        "container": "deblauncher",
                        "app_id": "absent",
                        "created_at": 0,
                    },
                    handle,
                )
            bad = os.path.join(refs_dir, "pas-json.json")
            with open(bad, "w", encoding="utf-8") as handle:
                handle.write("{")
            active = locks.active_references(directory)
            self.assertEqual([record["app_id"] for record in active], ["gimp"])
            self.assertFalse(os.path.exists(stale))
            self.assertFalse(os.path.exists(bad))
            locks.remove_reference(path)
            self.assertEqual(locks.active_references(directory), [])

    def test_invalid_reference_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(locks.LockError):
                locks.add_reference(directory, "deblauncher-1", "gimp")
            with self.assertRaises(locks.LockError):
                locks.add_reference(directory, "deblauncher", "")

    def test_process_alive_checks_start_time(self):
        start = locks.process_start_time(os.getpid())
        self.assertIsNotNone(start)
        self.assertTrue(locks.process_alive(os.getpid(), start))
        self.assertFalse(locks.process_alive(os.getpid(), "0"))
        self.assertFalse(locks.process_alive(999999))


if __name__ == "__main__":
    unittest.main()
