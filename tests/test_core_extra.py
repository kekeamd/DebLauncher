# Fichier réalisé avec une assistance IA.
"""Tests complémentaires du cœur métier, du pont hôte et des .desktop."""

import configparser
import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import apt, desktop, host_bridge, locks, state, versions  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    OP_INSTALL,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    OP_UPDATE,
    OPERATION_TYPES,
    PRIMARY_CONTAINER,
    REPAIR_CONTAINER_MISSING,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402

RUN = "/opt/deblauncher/active/files/bin/deblauncher-run"
DESKTOP_TEXT = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=GIMP\n"
    "Exec=gimp %U\n"
    "Icon=gimp\n"
    "Categories=Graphics;\n"
    "\n"
    "[Desktop Action new]\n"
    "Name=New image\n"
    "Exec=gimp --new\n"
)
MARKED = (
    "[Desktop Entry]\n"
    "Name=GIMP\n"
    "TryExec=/old/run\n"
    "Exec=/old/run --container deblauncher --app-id gimp -- gimp %U\n"
    "Icon=/home/user/icon.png\n"
    "X-DebLauncher-Container=deblauncher\n"
    "X-DebLauncher-Package=gimp\n"
    "X-DebLauncher-Version=2.10.36-2\n"
)


def make_app(**overrides):
    app = {
        "id": "gimp",
        "display_name": "GIMP",
        "package_name": "gimp",
        "version": "2.10.36-2",
        "architecture": "amd64",
        "container_name": PRIMARY_CONTAINER,
        "status": STATUS_OK,
        "repair_reason": "",
        "desktop_entry_paths": [
            "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
        ],
        "icon_paths": [],
        "data_name_hints": ["gimp", "GIMP"],
        "installed_at": "2026-12-17T10:00:00+00:00",
        "updated_at": "2026-12-17T10:00:00+00:00",
    }
    app.update(overrides)
    return app


def primary():
    return {"name": PRIMARY_CONTAINER, "primary": True, "image": "debian:stable", "order": 0}


def state_with_app(**overrides):
    current = state.default_state()
    current["containers"].append(primary())
    current["apps"].append(make_app(**overrides))
    return current


class VersionsExtraTest(unittest.TestCase):
    def test_validate_version_rejects_invalid_values(self):
        for value in (
            "", "1.0 beta", "1.0\n", "abc:1.0", ":1.0", "-1", "1.0-", None, 123,
        ):
            with self.subTest(value=value), self.assertRaises(versions.VersionError):
                versions.validate_version(value)

    def test_package_name_and_architecture_validation(self):
        for value in ("a", "Gimp", "gimp_x", "gimp.", None, 42):
            with self.subTest(value=value), self.assertRaises(versions.VersionError):
                versions.validate_package_name(value)
        for value in ("g++", "libgtk-3-0", "foo.bar", "a+b", "foo-"):
            self.assertEqual(versions.validate_package_name(value), value)
        for value in ("", "AMD64", "amd 64", "amd_64", None, 12):
            with self.subTest(value=value), self.assertRaises(versions.VersionError):
                versions.validate_architecture(value)

    def test_architecture_compatibility_and_errors(self):
        self.assertTrue(versions.architecture_compatible("all", "arm64"))
        self.assertFalse(versions.architecture_compatible("amd64", "arm64"))
        with self.assertRaises(versions.VersionError):
            versions.architecture_compatible("AMD64", "amd64")
        with self.assertRaises(versions.VersionError):
            versions.architecture_compatible("amd64", "bad arch")

    def test_compare_versions_edges(self):
        cases = [
            ("0:1.0", "1.0", 0),
            ("1.0~", "1.0~~", 1),
            ("1.0~rc1", "1.0~rc2", -1),
            ("1.0A", "1.0a", -1),
            ("1.0a", "1.0Z", 1),
            ("1.10", "1.9", 1),
            ("1.01", "1.1", 0),
            ("1.0+git1", "1.0.git1", -1),
            ("1.0-1", "1.0", 1),
        ]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(versions.compare_versions(left, right), expected)
                self.assertEqual(versions.compare_versions(right, left), -expected)
        with self.assertRaises(versions.VersionError):
            versions.compare_versions("1.0", "bad version")
        with self.assertRaises(versions.VersionError):
            versions.compare_versions("", "1.0")

    def test_decide_update_errors(self):
        with self.assertRaises(versions.VersionError):
            versions.decide_update("1.0", "1.1", "inconnu")
        with self.assertRaises(versions.VersionError):
            versions.decide_update("2.0", "1.0", STATUS_NEEDS_REPAIR)
        with self.assertRaises(versions.VersionError):
            versions.decide_update("1.0", "1.0", STATUS_OK)
        with self.assertRaises(versions.VersionError):
            versions.decide_update("1.0", "1.1", None)


class AptExtraTest(unittest.TestCase):
    def test_parse_size_units_and_invalid(self):
        cases = {
            "1 B": 1,
            "2 kB": 2000,
            "3 MB": 3_000_000,
            "4 GB": 4_000_000_000,
            "5 TB": 5_000_000_000_000,
            "1,600 kB": 1_600_000,
            "2.1 MB": 2_100_000,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(apt.parse_size_bytes(text), expected)
        for value in ("", "-1 MB", "1 XB", None, 12):
            with self.subTest(value=value):
                self.assertIsNone(apt.parse_size_bytes(value))

    def test_parse_plan_ignores_non_package_lines_and_reads_upgrade(self):
        output = (
            "Reading package lists...\n"
            "The following packages will be REMOVED:\n"
            "  old\n"
            "Conf gimp (2.10.36-2 amd64 [1 MB])\n"
            "Inst gimp [1.0-1] (2.10.36-2 amd64 [121.5 MB])\n"
            "Purg gimp-data [1.0-1]\n"
            "ligne mal formée Inst ???\n"
        )
        plan = apt.parse_plan(output)
        self.assertEqual(len(plan.installs), 1)
        self.assertEqual(plan.installs[0].old_version, "1.0-1")
        self.assertEqual(plan.installs[0].size, "121.5 MB")
        self.assertEqual([entry.name for entry in plan.removes], ["gimp-data"])
        self.assertEqual(plan.download_size, "")
        self.assertEqual(plan.disk_space, "")
        empty = apt.parse_plan("")
        self.assertEqual((empty.installs, empty.removes), ([], []))
        self.assertEqual(plan.dependencies("gimp"), [])
        self.assertEqual([entry.name for entry in plan.upgrades()], ["gimp"])
        malformed = apt.parse_plan("Inst ???\nRemv\nNeed to get\nAfter this operation,\n")
        self.assertEqual(malformed.installs, [])
        self.assertEqual(malformed.removes, [])

    def test_uninstall_plan_requires_removal_lines(self):
        for output in ("", "Reading package lists...\n", "Inst gimp (1.0 amd64 [1 MB])\n"):
            with self.subTest(output=output), self.assertRaises(apt.AptError):
                apt.parse_uninstall_plan(output)
        plan = apt.parse_uninstall_plan("Purg gimp [1.0]\n")
        self.assertEqual(plan.removes[0].name, "gimp")

    def test_classify_errors_markers_and_priority(self):
        fatal = (
            "Failed to fetch http://x", "Temporary failure resolving 'x'",
            "Could not resolve 'x'", "Unable to fetch file",
            "Network is unreachable", "No space left on device",
            "Not enough free space", "Could not get lock /var/lib/dpkg/lock",
            "Unable to acquire the dpkg frontend lock",
            "Is another process using it?", "is not a valid Deb archive",
            "Not a valid deb archive", "Malformed archive",
            "Could not open lock file", "Read-only file system",
            "Input/output error",
        )
        for text in fatal:
            with self.subTest(text=text):
                self.assertEqual(apt.classify_apt_error(text), "fatal")
        conflicts = (
            "Unmet dependencies", "Unable to correct problems",
            "You have held broken packages", "conflicts: foo",
            "breaks: bar", "depends: baz",
            "dpkg: dependency problems prevent configuration",
            "trying to overwrite '/usr/bin/x'",
        )
        for text in conflicts:
            with self.subTest(text=text):
                self.assertEqual(apt.classify_apt_error(text), "conflict")
        self.assertEqual(
            apt.classify_apt_error("Failed to fetch x; conflicts: y"), "fatal"
        )
        self.assertEqual(apt.classify_apt_error(""), "fatal")
        self.assertEqual(apt.classify_apt_error("ERREUR INCONNUE"), "fatal")

    def test_desktop_entry_helpers(self):
        self.assertFalse(apt.has_desktop_entry(["/usr/share/applications/../evil.desktop"]))
        self.assertFalse(apt.has_desktop_entry([42, None]))
        self.assertTrue(apt.has_desktop_entry(["/usr/local/share/applications/x.desktop"]))
        files = [
            "/usr/share/applications/a.desktop",
            "/usr/local/share/applications/b.desktop",
            "/usr/bin/c.desktop",
            "/usr/share/applications/d.txt",
            "/usr/share/applications/../evil.desktop",
            "/opt/share/applications/e.desktop",
            None,
        ]
        self.assertEqual(
            apt.desktop_entries(files),
            [
                "/usr/share/applications/a.desktop",
                "/usr/local/share/applications/b.desktop",
            ],
        )


class StateExtraTest(unittest.TestCase):
    def test_validate_settings(self):
        s = state.default_settings()
        state.validate_settings(s)
        s["container_idle_stop_seconds"] = 30
        state.validate_settings(s)
        s["container_idle_stop_seconds"] = 3600
        state.validate_settings(s)
        for value in (True, False, 29, 3601, "120", 30.0, None):
            with self.subTest(value=value):
                bad = state.default_settings()
                bad["container_idle_stop_seconds"] = value
                with self.assertRaises(state.StateError):
                    state.validate_settings(bad)
        bad = state.default_settings()
        bad["inconnu"] = 1
        with self.assertRaises(state.StateError):
            state.validate_settings(bad)

    def test_validate_container_record(self):
        state.validate_container_record(primary())
        cases = [
            {"primary": "oui"},
            {"name": 12},
            {"name": "deblauncher-1"},
            {"image": ""},
            {"order": -1},
            {"order": True},
            {"primary": False},
            {"name": "deblauncher-2", "primary": True},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                record = primary()
                record.update(changes)
                with self.assertRaises(state.StateError):
                    state.validate_container_record(record)

    def test_validate_app_record_errors(self):
        state.validate_state(state_with_app())
        for key in make_app():
            with self.subTest(missing=key):
                app = make_app()
                del app[key]
                with self.assertRaises(state.StateError):
                    state.validate_app_record(app, {PRIMARY_CONTAINER})
        bad_cases = [
            {"unknown": 1},
            {"id": ""},
            {"display_name": ""},
            {"package_name": "Gimp"},
            {"package_name": "gimp."},
            {"version": "1.0 beta"},
            {"version": "1.0-"},
            {"architecture": "AMD64"},
            {"container_name": "deblauncher-9"},
            {"status": "inconnu"},
            {"repair_reason": "inconnue"},
            {"desktop_entry_paths": ["relatif.desktop"]},
            {"icon_paths": ["icone.png"]},
            {"data_name_hints": "gimp"},
            {"data_name_hints": [1]},
            {"installed_at": "hier"},
            {"updated_at": "2026-12-17"},
        ]
        for changes in bad_cases:
            with self.subTest(changes=changes):
                with self.assertRaises(state.StateError):
                    state.validate_app_record(make_app(**changes), {PRIMARY_CONTAINER})
        needs = make_app(status=STATUS_NEEDS_REPAIR, repair_reason="")
        with self.assertRaises(state.StateError):
            state.validate_app_record(needs, {PRIMARY_CONTAINER})
        needs["repair_reason"] = "menu_missing"
        state.validate_app_record(needs, {PRIMARY_CONTAINER})

    def test_validate_pending_operation(self):
        state.validate_pending_operation(None)
        valid_fields = {
            OP_INSTALL: {
                "type": OP_INSTALL, "container_name": "deblauncher",
                "package_name": "gimp", "step": "install",
                "created_paths": ["/tmp/a"], "created_containers": ["deblauncher-2"],
            },
            OP_UPDATE: {
                "type": OP_UPDATE, "container_name": "deblauncher",
                "package_name": "gimp", "previous_version": "1.0",
            },
            OP_UNINSTALL: {
                "type": OP_UNINSTALL, "container_name": "deblauncher",
                "package_name": "gimp", "data_paths_to_delete": ["/home/u/.config/gimp"],
            },
            OP_REPAIR_LAUNCHER: {
                "type": OP_REPAIR_LAUNCHER, "target_paths": ["/home/u/a.desktop"],
            },
            OP_REMOVE_ALL: {
                "type": OP_REMOVE_ALL, "containers_left": ["deblauncher-2"],
                "managed_files": ["/home/u/.local/share/applications/a.desktop"],
                "data_paths_to_delete": ["/home/u/.config/gimp"],
            },
        }
        self.assertEqual(set(valid_fields), set(OPERATION_TYPES))
        for operation_type, payload in valid_fields.items():
            with self.subTest(operation_type=operation_type):
                state.validate_pending_operation(payload)
        bad_cases = [
            {"type": "inconnu"},
            {"type": OP_INSTALL, "unknown": 1},
            {"type": OP_INSTALL, "created_paths": "x"},
            {"type": OP_INSTALL, "created_paths": [1]},
            {"type": OP_INSTALL, "created_containers": ["deblauncher-1"]},
            {"type": OP_REMOVE_ALL, "containers_left": ["deblauncher-1"]},
            {"type": OP_INSTALL, "started_at": 123},
            {"type": OP_INSTALL, "started_at": True},
            {"type": OP_INSTALL, "container_name": 5},
            {"type": OP_INSTALL, "package_name": False},
        ]
        for payload in bad_cases:
            with self.subTest(payload=payload), self.assertRaises(state.StateError):
                state.validate_pending_operation(payload)

    def test_validate_state_root_and_invariants(self):
        state.validate_state(state.default_state())
        current = state_with_app()
        for key in ("schema_version", "settings", "containers", "apps"):
            with self.subTest(missing=key):
                bad = json.loads(json.dumps(current))
                del bad[key]
                with self.assertRaises(state.StateError):
                    state.validate_state(bad)
        bad = json.loads(json.dumps(current))
        bad["extra"] = 1
        with self.assertRaises(state.StateError):
            state.validate_state(bad)
        for version in (True, False, "1", 99, None):
            with self.subTest(version=version):
                bad = json.loads(json.dumps(current))
                bad["schema_version"] = version
                with self.assertRaises(state.StateError):
                    state.validate_state(bad)
        dup = state_with_app()
        dup["apps"].append(make_app())
        with self.assertRaises(state.StateError):
            state.validate_state(dup)
        two_primary = state_with_app()
        two_primary["containers"].append(primary())
        with self.assertRaises(state.StateError):
            state.validate_state(two_primary)
        unknown = json.loads(json.dumps(current))
        unknown["apps"][0]["extra"] = 1
        with self.assertRaises(state.StateError):
            state.validate_state(unknown)

    def test_store_backup_restore_and_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            original = state_with_app()
            store.save(original)
            self.assertFalse(os.path.exists(store.backup_path))
            updated = json.loads(json.dumps(original))
            updated["settings"]["container_idle_stop_seconds"] = 60
            store.save(updated)
            self.assertTrue(os.path.exists(store.backup_path))
            os.unlink(store.state_path)
            outcome = store.load()
            self.assertEqual(outcome.status, "restored_backup")
            self.assertFalse(outcome.readonly)
            self.assertEqual(
                outcome.state["settings"]["container_idle_stop_seconds"], 120
            )
            self.assertTrue(os.path.exists(store.state_path))

    def test_store_invalid_backup_and_newer_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            with open(store.state_path, "w", encoding="utf-8") as handle:
                handle.write("{")
            with open(store.backup_path, "w", encoding="utf-8") as handle:
                handle.write("pas du json")
            self.assertEqual(store.load().status, "empty_lost")
            newer = {"schema_version": 99}
            with open(store.backup_path, "w", encoding="utf-8") as handle:
                json.dump(newer, handle)
            outcome = store.load()
            self.assertEqual(outcome.status, "readonly_newer")
            self.assertTrue(outcome.readonly)
            self.assertEqual(outcome.state, newer)
            with open(store.state_path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "{")
            with open(store.backup_path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), newer)

    def test_store_structurally_invalid_state_falls_back(self):
        for field, value in (("containers", {}), ("apps", {})):
            with self.subTest(field=field):
                with tempfile.TemporaryDirectory() as directory:
                    store = state.StateStore(directory)
                    invalid = state.default_state()
                    invalid[field] = value
                    with open(store.state_path, "w", encoding="utf-8") as handle:
                        json.dump(invalid, handle)
                    self.assertFalse(os.path.exists(store.backup_path))
                    outcome = store.load()
                    self.assertEqual(outcome.status, "empty_lost")
                    self.assertEqual(outcome.state, state.default_state())
                    self.assertFalse(outcome.readonly)
                    self.assertFalse(os.path.exists(store.backup_path))

    def test_validate_state_explicit_errors_for_lists_and_primary(self):
        cases = [
            ("containers", {}, "containers doit être une liste."),
            ("apps", {}, "apps doit être une liste."),
        ]
        for field, value, message in cases:
            with self.subTest(field=field):
                bad = state.default_state()
                bad[field] = value
                with self.assertRaises(state.StateError) as context:
                    state.validate_state(bad)
                self.assertEqual(str(context.exception), message)
        for second, expected in (
            (primary(), "Nom de conteneur en double : deblauncher"),
            (
                {
                    "name": "deblauncher-2",
                    "primary": True,
                    "image": "debian:stable",
                    "order": 1,
                },
                "Le conteneur principal doit s'appeler deblauncher.",
            ),
        ):
            with self.subTest(second=second["name"]):
                bad = state_with_app()
                bad["containers"].append(second)
                with self.assertRaises(state.StateError) as context:
                    state.validate_state(bad)
                self.assertEqual(str(context.exception), expected)

    def test_store_corrupted_state_migrates_valid_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            with open(store.state_path, "w", encoding="utf-8") as handle:
                handle.write("{")
            old = {"schema_version": 0, "apps": [], "containers": []}
            with open(store.backup_path, "w", encoding="utf-8") as handle:
                json.dump(old, handle)
            outcome = store.load()
            self.assertEqual(outcome.status, "migrated")
            self.assertEqual(
                outcome.state["schema_version"], STATE_SCHEMA_VERSION
            )
            self.assertIn("settings", outcome.state)
            self.assertEqual(outcome.state["pending_operation"], None)
            with open(store.state_path, encoding="utf-8") as handle:
                saved = json.load(handle)
            self.assertEqual(saved["schema_version"], STATE_SCHEMA_VERSION)
            self.assertIn("settings", saved)

    def test_store_older_schema_migration(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            old = {"schema_version": 0, "apps": [], "containers": []}
            with open(store.backup_path, "w", encoding="utf-8") as handle:
                json.dump(old, handle)
            outcome = store.load()
            self.assertEqual(outcome.status, "migrated")
            self.assertEqual(outcome.state["schema_version"], STATE_SCHEMA_VERSION)
            self.assertIn("settings", outcome.state)
            self.assertEqual(outcome.state["pending_operation"], None)
            self.assertTrue(os.path.exists(store.state_path))

            with open(store.state_path, "w", encoding="utf-8") as handle:
                json.dump({"schema_version": 0, "apps": []}, handle)
            os.unlink(store.backup_path)
            outcome = store.load()
            self.assertEqual(outcome.status, "migrated")
            self.assertIn("containers", outcome.state)
            self.assertIn("settings", outcome.state)

    def test_store_rejects_non_object_and_preserves_on_invalid_save(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            with open(store.state_path, "w", encoding="utf-8") as handle:
                json.dump([], handle)
            self.assertEqual(store.load().status, "empty_lost")
            original = state_with_app()
            store.save(original)
            with open(store.state_path, encoding="utf-8") as handle:
                before_state = handle.read()
            if os.path.exists(store.backup_path):
                with open(store.backup_path, encoding="utf-8") as handle:
                    before_backup = handle.read()
            else:
                before_backup = None
            invalid = json.loads(json.dumps(original))
            invalid["schema_version"] = True
            with self.assertRaises(state.StateError):
                store.save(invalid)
            with open(store.state_path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), before_state)
            if before_backup is None:
                self.assertFalse(os.path.exists(store.backup_path))
            else:
                with open(store.backup_path, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), before_backup)

            unknown = json.loads(json.dumps(original))
            unknown["apps"][0]["extra"] = 1
            with self.assertRaises(state.StateError):
                store.save(unknown)

    def test_store_save_removes_temp_on_error(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            current = state.default_state()
            store.save(current)
            original_replace = state.os.replace

            def failing_replace(src, dst):
                raise OSError("disque plein")

            with mock.patch.object(state.os, "replace", side_effect=failing_replace):
                with self.assertRaises(OSError):
                    store.save(current)
            self.assertEqual(
                [name for name in os.listdir(directory) if name.startswith(".state-")], []
            )
            self.assertIs(os.replace, original_replace)

    def test_clamp_idle_seconds_types_and_bounds(self):
        self.assertEqual(state.clamp_idle_seconds(-5), 30)
        self.assertEqual(state.clamp_idle_seconds(0), 30)
        self.assertEqual(state.clamp_idle_seconds(30), 30)
        self.assertEqual(state.clamp_idle_seconds(3600), 3600)
        for value in (True, False, 120.0, None, "120"):
            with self.subTest(value=value), self.assertRaises(state.StateError):
                state.clamp_idle_seconds(value)


class LocksExtraTest(unittest.TestCase):
    def test_lock_release_and_held_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = locks.OperationLock(directory)
            lock.release()
            lock.release()
            self.assertFalse(lock.is_locked_by_other())
            with self.assertRaises(RuntimeError):
                with lock.held_operation() as held:
                    self.assertIs(held, lock)
                    self.assertTrue(lock.held())
                    raise RuntimeError("échec")
            self.assertFalse(lock.held())
            with lock.held_operation():
                self.assertTrue(lock.held())
            self.assertFalse(lock.held())
            lock.acquire()
            try:
                self.assertTrue(os.path.isdir(os.path.join(directory, "locks")))
                with open(lock.lock_path, encoding="ascii") as handle:
                    self.assertEqual(handle.read().strip(), str(os.getpid()))
            finally:
                lock.release()

    def test_reference_validation_and_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            for container in ("deblauncher-1", "", "../x", None):
                with self.assertRaises(locks.LockError):
                    locks.add_reference(directory, container, "gimp")
            for app_id in ("", None, 3):
                with self.assertRaises(locks.LockError):
                    locks.add_reference(directory, "deblauncher", app_id)
            with self.assertRaises(locks.LockError):
                locks.add_reference(directory, "deblauncher", "gimp", pid=999999)
            path = locks.add_reference(directory, "deblauncher", "gimp")
            refs_dir = os.path.dirname(path)
            tmp = os.path.join(refs_dir, "x.tmp")
            with open(tmp, "w", encoding="utf-8") as handle:
                handle.write("x")
            locks.active_references(directory)
            self.assertFalse(os.path.exists(tmp))
            symlink = os.path.join(refs_dir, "lien.json")
            os.symlink(path, symlink)
            other = os.path.join(refs_dir, "notes.txt")
            with open(other, "w", encoding="utf-8") as handle:
                handle.write("x")
            missing = os.path.join(refs_dir, "1-1.json")
            with open(missing, "w", encoding="utf-8") as handle:
                json.dump({"pid": os.getpid()}, handle)
            refs = locks.active_references(directory)
            self.assertEqual(len(refs), 1)
            self.assertEqual(locks.active_references(directory, container="deblauncher", app_id="gimp")[0]["app_id"], "gimp")
            self.assertEqual(locks.active_references(directory, container="deblauncher-2"), [])
            self.assertTrue(os.path.exists(symlink))
            self.assertTrue(os.path.exists(other))
            self.assertFalse(os.path.exists(missing))
            locks.remove_reference(path)
            locks.remove_reference(path)
            locks.remove_reference(os.path.join(directory, "absent"))

    def test_reference_start_time_and_filters(self):
        with tempfile.TemporaryDirectory() as directory:
            path = locks.add_reference(directory, "deblauncher", "gimp")
            with open(path, encoding="utf-8") as handle:
                record = json.load(handle)
            record["start_time"] = "0"
            bad = os.path.join(os.path.dirname(path), "1-1.json")
            with open(bad, "w", encoding="utf-8") as handle:
                json.dump(record, handle)
            active = locks.active_references(directory)
            self.assertEqual([item["app_id"] for item in active], ["gimp"])
            self.assertFalse(os.path.exists(bad))
            with open(path, encoding="utf-8") as handle:
                current = json.load(handle)
            changed = dict(current)
            changed["start_time"] = "0"
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(changed, handle)
            self.assertEqual(locks.active_references(directory), [])
            self.assertFalse(os.path.exists(path))

    def test_process_helpers_and_valid_types(self):
        self.assertTrue(locks.process_alive(os.getpid()))
        self.assertIsNone(locks.process_start_time("abc"))
        self.assertIsNone(locks.process_start_time(-1))
        self.assertIsNone(locks.process_start_time(999999))
        for operation_type in OPERATION_TYPES:
            self.assertTrue(locks.valid_pending_operation_type(operation_type))
        for value in ("", "autre", None, 1, True):
            self.assertFalse(locks.valid_pending_operation_type(value))


class DesktopExtraTest(unittest.TestCase):
    def test_quote_exec_arg(self):
        self.assertEqual(desktop.quote_exec_arg("simple"), "simple")
        self.assertEqual(desktop.quote_exec_arg("a b"), '"a b"')
        quoted = desktop.quote_exec_arg('a"b\\c$d`e')
        self.assertTrue(quoted.startswith('"') and quoted.endswith('"'))
        self.assertIn('\\"', quoted)
        self.assertIn("\\\\", quoted)
        self.assertIn("\\$", quoted)
        self.assertIn("\\`", quoted)
        self.assertEqual(desktop.quote_exec_arg(""), '""')
        for value in ("a\nb", "a\x00b", None, 12):
            with self.subTest(value=value), self.assertRaises(desktop.DesktopError):
                desktop.quote_exec_arg(value)

    def test_stable_run_path(self):
        self.assertEqual(desktop.validate_stable_run_path(RUN), RUN)
        for value in ("relatif", "/tmp/a\nb", "/tmp/a\x00b", None, 12):
            with self.subTest(value=value), self.assertRaises(desktop.DesktopError):
                desktop.validate_stable_run_path(value)

    def test_parse_desktop_keys_details(self):
        text = (
            "[Desktop Action new]\nExec=other\n"
            "[Desktop Entry]\nName=First\nName=Second\nKey=v\n"
        )
        keys = desktop.parse_desktop_keys(text)
        self.assertEqual(keys["Name"], "First")
        self.assertNotIn("Exec", keys)
        with self.assertRaises(desktop.DesktopError):
            desktop.parse_desktop_keys(None)

    def test_rewrite_launcher_rejections_and_quotes(self):
        for key in ("X-DebLauncher-Container", "X-DebLauncher-Package", "X-DebLauncher-Version"):
            lines = [line for line in MARKED.splitlines() if not line.startswith(key + "=")]
            with self.subTest(key=key), self.assertRaises(desktop.DesktopError):
                desktop.rewrite_launcher_desktop("\n".join(lines) + "\n", RUN)
        bad_cases = [
            MARKED.replace(" -- gimp %U", ""),
            MARKED.replace("--container deblauncher", "--container"),
            MARKED.replace("X-DebLauncher-Container=deblauncher", "X-DebLauncher-Container=deblauncher-2"),
            MARKED.replace("--container deblauncher", "--container deblauncher-1"),
        ]
        for content in bad_cases:
            with self.subTest(content=content), self.assertRaises(desktop.DesktopError):
                desktop.rewrite_launcher_desktop(content, RUN)
        quoted = MARKED.replace("--app-id gimp", '--app-id "gimp"').replace(
            "--container deblauncher", '--container "deblauncher"'
        )
        rewritten = desktop.rewrite_launcher_desktop(quoted, RUN)
        keys = desktop.parse_desktop_keys(rewritten)
        self.assertIn('--container deblauncher --app-id gimp -- gimp %U', keys["Exec"])
        self.assertIn("Icon=/home/user/icon.png", rewritten)
        self.assertEqual(keys["X-DebLauncher-Package"], "gimp")


class HostBridgeExtraTest(unittest.TestCase):
    def make_deployment(self, directory):
        deployment = os.path.join(directory, "deployment")
        commit = os.path.join(deployment, "commit")
        bin_dir = os.path.join(commit, "files", "bin")
        os.makedirs(bin_dir)
        for name in ("deblauncher-host", "deblauncher-run"):
            path = os.path.join(bin_dir, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n")
            os.chmod(path, 0o755)
        os.symlink("commit", os.path.join(deployment, "active"))
        info = os.path.join(directory, "flatpak-info")
        with open(info, "w", encoding="utf-8") as handle:
            handle.write("[Instance]\napp-path=%s\n" % os.path.join(commit, "files"))
        return deployment, bin_dir, info

    def make_bridge(self, directory, runner):
        _deployment, _bin_dir, info = self.make_deployment(directory)
        return host_bridge.HostBridge(info, runner=runner)

    def test_stable_bin_dir_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            deployment, bin_dir, info = self.make_deployment(directory)
            with open(info, "w", encoding="utf-8") as handle:
                handle.write("[Instance]\n")
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertEqual(context.exception.code, "flatpak_app_path_missing")
            with open(info, "w", encoding="utf-8") as handle:
                handle.write("[Instance]\napp-path=%s\n" % os.path.join(deployment, "absent"))
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertIn(context.exception.code, ("flatpak_active_mismatch", "flatpak_active_missing"))
            self.assertTrue(os.path.isdir(bin_dir))

    def test_constructor_requires_executable_scripts(self):
        with tempfile.TemporaryDirectory() as directory:
            _deployment, bin_dir, info = self.make_deployment(directory)
            os.chmod(os.path.join(bin_dir, "deblauncher-host"), 0o644)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.HostBridge(info, runner=lambda *a, **k: None)
            self.assertEqual(context.exception.code, "stable_script_missing")
            os.unlink(os.path.join(bin_dir, "deblauncher-run"))
            os.chmod(os.path.join(bin_dir, "deblauncher-host"), 0o755)
            with self.assertRaises(HostBridgeError):
                host_bridge.HostBridge(info, runner=lambda *a, **k: None)

    def test_call_errors_timeout_and_parsing(self):
        def proc(code=0, stdout="", stderr=""):
            return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

        with tempfile.TemporaryDirectory() as directory:
            bridge = self.make_bridge(directory, lambda *a, **k: proc())
            for command in ("", None, 12):
                with self.subTest(command=command), self.assertRaises(HostBridgeError) as context:
                    bridge.call(command)
                self.assertEqual(context.exception.code, "invalid_command")

            def missing(*args, **kwargs):
                raise FileNotFoundError("absent")

            with tempfile.TemporaryDirectory() as directory:
                bridge = self.make_bridge(directory, missing)
                with self.assertRaises(HostBridgeError) as context:
                    bridge.call("package-files", {})
                self.assertEqual(context.exception.code, "flatpak_spawn_missing")

            def timeout(*args, **kwargs):
                raise host_bridge.subprocess.TimeoutExpired("x", 1)

            with tempfile.TemporaryDirectory() as directory:
                bridge = self.make_bridge(directory, timeout)
                with self.assertRaises(HostBridgeError) as context:
                    bridge.call("package-files", {})
                self.assertEqual(context.exception.code, "host_timeout")

            calls = []

            def verbose(argv, **kwargs):
                calls.append((argv, kwargs))
                return proc(0, "bavardage\n" + json.dumps({"ok": True}) + "\n", "")

            with tempfile.TemporaryDirectory() as directory:
                bridge = self.make_bridge(directory, verbose)
                self.assertIsNone(bridge.call("package-files", {"a": 1}, timeout=7))
                argv, kwargs = calls[-1]
                self.assertEqual(argv[:3], ["flatpak-spawn", "--host", bridge.host_script])
                self.assertEqual(argv[3], "package-files")
                self.assertEqual(json.loads(kwargs["input"]), {"a": 1})
                self.assertEqual(kwargs["timeout"], 7)

            def default_error(argv, **kwargs):
                return proc(1, json.dumps({"ok": False, "error": {}}), "")

            with tempfile.TemporaryDirectory() as directory:
                bridge = self.make_bridge(directory, default_error)
                with self.assertRaises(HostBridgeError) as context:
                    bridge.call("package-files", {})
                self.assertEqual(context.exception.code, "host_error")
                self.assertEqual(str(context.exception), "L'assistant hôte a échoué.")
                self.assertEqual(context.exception.detail, "")


if __name__ == "__main__":
    unittest.main()
