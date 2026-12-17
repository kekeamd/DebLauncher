# Fichier réalisé avec une assistance IA.
"""Tests approfondis du cœur métier, des verrous, des .desktop et du pont hôte."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import apt, desktop, host_bridge, locks, state, versions  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    OPERATION_TYPES,
    PRIMARY_CONTAINER,
    REPAIR_MENU_MISSING,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402

RUN = "/opt/deblauncher/active/files/bin/deblauncher-run"
DESKTOP_TEXT = """\
[Desktop Entry]
Type=Application
Name=GIMP
Name=GIMP bis
Exec=gimp %U
Exec=gimp --fallback
Icon=gimp
Categories=Graphics;

[Desktop Action new]
Name=New image
Exec=gimp --new
"""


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
    return {
        "name": PRIMARY_CONTAINER,
        "primary": True,
        "image": "debian:stable",
        "order": 0,
    }


def state_with_app(**overrides):
    current = state.default_state()
    current["containers"].append(primary())
    current["apps"].append(make_app(**overrides))
    return current


def write_json(path, value):
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle)


class VersionsDeepTest(unittest.TestCase):
    def test_compare_versions_tilde_and_punctuation_rules(self):
        cases = [
            ("1.0~", "1.0~", 0),
            ("1.0~", "1.0", -1),
            ("1.0~rc1", "1.0~rc1", 0),
            ("1.0~~~~", "1.0~~~", -1),
            ("1.0+", "1.0.", -1),
            ("1.0+1", "1.0+1", 0),
            ("1.0-1", "1.0-01", 0),
            ("1:0", "1:0", 0),
            ("1:1.0", "0:9.0", 1),
        ]
        for left, right, expected in cases:
            with self.subTest(left=left, right=right):
                self.assertEqual(versions.compare_versions(left, right), expected)
                self.assertEqual(
                    versions.compare_versions(right, left), -expected
                )

    def test_compare_versions_rejects_each_invalid_side(self):
        for left, right in (
            ("1.0 beta", "1.0"),
            ("1.0", "1.0 beta"),
            ("abc:1.0", "1.0"),
            ("1.0", ":1.0"),
            ("1.0-", "1.0"),
            ("1.0", "-1"),
            (None, "1.0"),
            ("1.0", 123),
        ):
            with self.subTest(left=left, right=right):
                with self.assertRaises(versions.VersionError):
                    versions.compare_versions(left, right)

    def test_decide_update_epoch_and_invalid_candidates(self):
        with self.assertRaises(versions.VersionError):
            versions.decide_update("0:1.0", "1.0", STATUS_OK)
        self.assertEqual(
            versions.decide_update(
                "0:1.0", "1.1", STATUS_NEEDS_REPAIR
            ),
            "update",
        )
        for installed, candidate, status in (
            ("mauvaise version", "1.0", STATUS_OK),
            ("1.0", "mauvaise version", STATUS_OK),
            ("1.0", "1.1", "recovered"),
            ("1.0", "1.1", 1),
        ):
            with self.subTest(
                installed=installed, candidate=candidate, status=status
            ):
                with self.assertRaises(versions.VersionError):
                    versions.decide_update(installed, candidate, status)


class AptDeepTest(unittest.TestCase):
    def test_plan_dependencies_order_and_upgrades_filter(self):
        output = (
            "Inst dep-b (1.0 amd64 [1 MB])\n"
            "Inst main [0.9] (1.0 amd64 [2 MB])\n"
            "Inst dep-a (1.0 amd64 [3 MB])\n"
            "Need to get 5 MB of archives.\n"
            "After this operation, 10 MB of additional disk space will be used.\n"
        )
        plan = apt.parse_plan(output)
        self.assertEqual(
            [entry.name for entry in plan.dependencies("main")],
            ["dep-b", "dep-a"],
        )
        self.assertEqual(
            [entry.name for entry in plan.upgrades()], ["main"]
        )
        self.assertEqual(plan.download_size, "5 MB")
        self.assertEqual(plan.disk_space, "10 MB")

    def test_parse_size_whitespace_decimal_and_types(self):
        self.assertEqual(apt.parse_size_bytes(" 1,5 kB "), 15000)
        self.assertEqual(apt.parse_size_bytes("2.5 GB"), 2_500_000_000)
        self.assertEqual(apt.parse_size_bytes("1,000 B"), 1000)
        self.assertEqual(apt.parse_size_bytes("0 B"), 0)
        for value in ("", " ", "1", "1 Ko", "1.2.3", "MB", True, [], 10.0):
            with self.subTest(value=value):
                self.assertIsNone(apt.parse_size_bytes(value))

    def test_classify_errors_is_case_insensitive(self):
        self.assertEqual(
            apt.classify_apt_error("FAILED TO FETCH HTTP://X"), "fatal"
        )
        self.assertEqual(
            apt.classify_apt_error("NO SPACE LEFT ON DEVICE"), "fatal"
        )
        self.assertEqual(
            apt.classify_apt_error("UNMET DEPENDENCIES"), "conflict"
        )
        self.assertEqual(
            apt.classify_apt_error("TRYING TO OVERWRITE /usr/bin/x"),
            "conflict",
        )
        self.assertEqual(
            apt.classify_apt_error(
                "CONFLICTS: a\nREAD-ONLY FILE SYSTEM"
            ),
            "fatal",
        )

    def test_desktop_entries_reject_only_invalid_inputs(self):
        self.assertFalse(
            apt.has_desktop_entry(["/usr/share/applications/../evil.desktop"])
        )
        self.assertFalse(apt.has_desktop_entry([None, 3, b"/usr/share/applications/x.desktop"]))
        self.assertTrue(
            apt.has_desktop_entry(["/usr/local/share/applications/x.desktop"])
        )
        self.assertEqual(apt.desktop_entries([]), [])
        self.assertEqual(
            apt.desktop_entries(
                [
                    "/usr/share/applications/",
                    "/usr/share/applications/.desktop",
                    "/usr/share/applications/a/b.desktop",
                    "/usr/share/applications/a.desktop",
                    " /usr/local/share/applications/b.desktop ",
                ]
            ),
            [
                "/usr/share/applications/.desktop",
                "/usr/share/applications/a/b.desktop",
                "/usr/share/applications/a.desktop",
                "/usr/local/share/applications/b.desktop",
            ],
        )


class StateDeepTest(unittest.TestCase):
    def test_default_state_has_exact_root_and_settings_types(self):
        current = state.default_state()
        self.assertEqual(
            set(current),
            {"schema_version", "settings", "containers", "apps", "pending_operation"},
        )
        self.assertIs(current["schema_version"], STATE_SCHEMA_VERSION)
        self.assertIsInstance(current["schema_version"], int)
        self.assertNotIsInstance(current["schema_version"], bool)
        self.assertIs(current["pending_operation"], None)
        self.assertIs(current["settings"]["deb_association_prompted"], False)
        self.assertIs(current["settings"]["deb_association_enabled"], False)
        settings = state.default_settings()
        for key in ("deb_association_prompted", "deb_association_enabled"):
            bad = dict(settings)
            bad[key] = 1
            with self.subTest(key=key), self.assertRaises(state.StateError):
                state.validate_settings(bad)

    def test_pending_operation_is_false_and_unknown_types(self):
        for value in (
            {"type": None},
            {"type": True},
            {"type": 1},
            {"type": []},
            {"type": {}, "started_at": True},
            {"type": "install", "target_paths": "x"},
            {"type": "install", "package_name": ["gimp"]},
        ):
            with self.subTest(value=value), self.assertRaises(state.StateError):
                state.validate_pending_operation(value)
        for operation_type in OPERATION_TYPES:
            state.validate_pending_operation({"type": operation_type})

    def test_validate_app_ok_rejects_non_empty_reason(self):
        for reason in ("menu_missing", "inconnue", "x"):
            with self.subTest(reason=reason), self.assertRaises(state.StateError):
                state.validate_app_record(
                    make_app(status=STATUS_OK, repair_reason=reason),
                    {PRIMARY_CONTAINER},
                )

    def test_validate_app_needs_repair_reason_priority(self):
        for reason in ("", "inconnue", None, 1):
            with self.subTest(reason=reason):
                with self.assertRaises(state.StateError):
                    state.validate_app_record(
                        make_app(
                            status=STATUS_NEEDS_REPAIR,
                            repair_reason=reason,
                        ),
                        {PRIMARY_CONTAINER},
                    )
        state.validate_app_record(
            make_app(
                status=STATUS_NEEDS_REPAIR,
                repair_reason=REPAIR_MENU_MISSING,
            ),
            {PRIMARY_CONTAINER},
        )

    def test_validate_app_rejects_bool_timestamps_and_hints_items(self):
        for changes in (
            {"installed_at": True},
            {"updated_at": 123},
            {"data_name_hints": ["ok", 12]},
            {"desktop_entry_paths": [True]},
            {"icon_paths": [None]},
        ):
            with self.subTest(changes=changes), self.assertRaises(state.StateError):
                state.validate_app_record(
                    make_app(**changes), {PRIMARY_CONTAINER}
                )

    def test_validate_state_rejects_missing_pending_operation(self):
        current = state_with_app()
        del current["pending_operation"]
        with self.assertRaises(state.StateError):
            state.validate_state(current)

    def test_store_absent_with_corrupt_backup_reports_empty_lost(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            with open(store.backup_path, "w", encoding="utf-8") as handle:
                handle.write("{")
            self.assertEqual(store.load().status, "empty_lost")

    def test_store_absent_with_newer_backup_is_readonly(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            write_json(
                store.backup_path,
                {"schema_version": STATE_SCHEMA_VERSION + 1, "future": True},
            )
            outcome = store.load()
            self.assertEqual(outcome.status, "readonly_newer")
            self.assertTrue(outcome.readonly)
            self.assertFalse(os.path.exists(store.state_path))

    def test_store_absent_with_older_backup_migrates_and_saves(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            old = {"schema_version": 0, "apps": [], "containers": []}
            write_json(store.backup_path, old)
            outcome = store.load()
            self.assertEqual(outcome.status, "migrated")
            self.assertFalse(outcome.readonly)
            self.assertEqual(outcome.state["schema_version"], STATE_SCHEMA_VERSION)
            self.assertIn("settings", outcome.state)
            self.assertTrue(os.path.exists(store.state_path))
            with open(store.backup_path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), old)

    def test_store_load_rejects_unknown_root_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            current = state.default_state()
            current["extra"] = "x"
            write_json(store.state_path, current)
            self.assertEqual(store.load().status, "empty_lost")

    def test_store_save_failure_after_backup_keeps_state_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            store = state.StateStore(directory)
            first = state.default_state()
            store.save(first)
            second = state.default_state()
            second["settings"]["container_idle_stop_seconds"] = 60
            store.save(second)
            with open(store.state_path, encoding="utf-8") as handle:
                before_state = handle.read()
            third = state.default_state()
            third["settings"]["container_idle_stop_seconds"] = 90
            real_replace = os.replace

            def fail_state_replace(src, dst):
                if os.path.abspath(dst) == os.path.abspath(store.state_path):
                    raise OSError("disque plein")
                return real_replace(src, dst)

            with mock.patch.object(state.os, "replace", side_effect=fail_state_replace):
                with self.assertRaises(OSError):
                    store.save(third)
            with open(store.state_path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), before_state)
            with open(store.backup_path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), before_state)
            leftovers = [
                name
                for name in os.listdir(directory)
                if name.startswith(".state-") and name.endswith(".tmp")
            ]
            self.assertEqual(leftovers, [])


class LocksDeepTest(unittest.TestCase):
    def test_reference_replaces_existing_tmp_and_filters_both(self):
        with tempfile.TemporaryDirectory() as directory:
            pid = os.getpid()
            start = locks.process_start_time(pid)
            self.assertIsNotNone(start)
            path = locks.ref_path(directory, pid, start)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            temporary = path + ".tmp"
            with open(temporary, "w", encoding="utf-8") as handle:
                handle.write("ancien")
            created = locks.add_reference(directory, "deblauncher", "gimp")
            self.assertEqual(created, path)
            self.assertFalse(os.path.exists(temporary))

            refs_dir = os.path.dirname(path)
            for name, container, app_id in (
                ("a.json", "deblauncher", "gimp"),
                ("b.json", "deblauncher", "inkscape"),
                ("c.json", "deblauncher-2", "gimp"),
            ):
                write_json(
                    os.path.join(refs_dir, name),
                    {
                        "pid": pid,
                        "start_time": start,
                        "container": container,
                        "app_id": app_id,
                        "created_at": 1,
                    },
                )
            matches = locks.active_references(
                directory, container="deblauncher", app_id="gimp"
            )
            self.assertEqual(len(matches), 2)

    def test_reference_missing_pid_is_ignored_and_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            refs_dir = os.path.join(directory, "locks", "refs")
            os.makedirs(refs_dir)
            path = os.path.join(refs_dir, "missing-pid.json")
            write_json(
                path,
                {
                    "start_time": "1",
                    "container": "deblauncher",
                    "app_id": "gimp",
                },
            )
            self.assertEqual(locks.active_references(directory), [])
            self.assertFalse(os.path.exists(path))

    def test_lock_file_unlocked_and_process_alive_matching(self):
        with tempfile.TemporaryDirectory() as directory:
            lock = locks.OperationLock(directory)
            os.makedirs(os.path.dirname(lock.lock_path), exist_ok=True)
            with open(lock.lock_path, "w", encoding="utf-8") as handle:
                handle.write("123\n")
            self.assertFalse(lock.is_locked_by_other())
            lock.acquire()
            try:
                self.assertTrue(locks.OperationLock(directory).is_locked_by_other())
            finally:
                lock.release()
            self.assertFalse(locks.OperationLock(directory).is_locked_by_other())

            start = locks.process_start_time(os.getpid())
            self.assertTrue(locks.process_alive(os.getpid(), start))
            self.assertTrue(locks.process_alive(os.getpid(), None))
            self.assertFalse(locks.process_alive(os.getpid(), "%s-x" % start))
            self.assertFalse(locks.process_alive(-1))


class DesktopDeepTest(unittest.TestCase):
    def test_build_launcher_rejects_exec_nul_and_version_errors(self):
        with self.assertRaises(desktop.DesktopError):
            desktop.build_launcher_desktop(
                "[Desktop Entry]\nExec=gimp\x00 --x\n",
                "deblauncher",
                "gimp",
                "1.0",
                "gimp",
                RUN,
            )
        for package, version in (("Gimp", "1.0"), ("gimp", "1.0-")):
            with self.subTest(package=package, version=version):
                with self.assertRaises(desktop.DesktopError):
                    desktop.build_launcher_desktop(
                        DESKTOP_TEXT,
                        "deblauncher",
                        package,
                        version,
                        "gimp",
                        RUN,
                    )

    def test_build_launcher_rejects_exec_newline_and_nul(self):
        for value in ("gimp\n--x", "gimp\x00--x"):
            with self.subTest(value=value), mock.patch.object(
                desktop, "parse_desktop_keys", return_value={"Exec": value}
            ):
                with self.assertRaises(desktop.DesktopError):
                    desktop.build_launcher_desktop(
                        DESKTOP_TEXT,
                        "deblauncher",
                        "gimp",
                        "1.0",
                        "gimp",
                        RUN,
                    )

    def test_build_launcher_replaces_duplicate_exec_once_and_keeps_actions(self):
        content = desktop.build_launcher_desktop(
            DESKTOP_TEXT,
            "deblauncher",
            "gimp",
            "2.10.36-2",
            "gimp",
            RUN,
        )
        lines = content.splitlines()
        try:
            start = lines.index("[Desktop Entry]")
        except ValueError:
            self.fail("Section Desktop Entry absente")
        end = lines.index("[Desktop Action new]")
        entry_lines = lines[start:end]
        exec_lines = [line for line in entry_lines if line.startswith("Exec=")]
        self.assertEqual(len(exec_lines), 1)
        self.assertIn("-- gimp %U", exec_lines[0])
        self.assertIn("Exec=gimp --new", lines[end:])
        self.assertEqual(
            len([line for line in entry_lines if line.startswith("Name=")]), 2
        )
        keys = desktop.parse_desktop_keys(content)
        self.assertEqual(keys["Name"], "GIMP")

    def test_rewrite_launcher_rejects_each_incomplete_prefix(self):
        base = (
            "[Desktop Entry]\n"
            "TryExec=/old/run\n"
            "Exec=/old/run --container deblauncher --app-id gimp -- gimp %U\n"
            "X-DebLauncher-Container=deblauncher\n"
            "X-DebLauncher-Package=gimp\n"
            "X-DebLauncher-Version=1.0\n"
        )
        for exec_line in (
            "Exec=/old/run --container deblauncher --app-id gimp\n",
            "Exec=/old/run --container deblauncher -- gimp\n",
            "Exec=/old/run --container --app-id gimp -- gimp\n",
            "Exec=/old/run --container deblauncher-1 --app-id gimp -- gimp\n",
        ):
            content = base.replace(
                "Exec=/old/run --container deblauncher --app-id gimp -- gimp %U",
                exec_line.rstrip("\n"),
            )
            with self.subTest(exec_line=exec_line), self.assertRaises(
                desktop.DesktopError
            ):
                desktop.rewrite_launcher_desktop(content, RUN)

    def test_parse_desktop_keys_ignores_actions_and_keeps_first(self):
        keys = desktop.parse_desktop_keys(DESKTOP_TEXT)
        self.assertEqual(keys["Name"], "GIMP")
        self.assertEqual(keys["Exec"], "gimp %U")
        self.assertNotIn("Name", desktop.parse_desktop_keys(
            "[Desktop Action new]\nName=Autre\nExec=gimp --new\n"
        ))
        for value in (None, 12, []):
            with self.subTest(value=value), self.assertRaises(
                desktop.DesktopError
            ):
                desktop.parse_desktop_keys(value)


class HostBridgeDeepTest(unittest.TestCase):
    def make_deployment(self, directory):
        deployment = os.path.join(directory, "deployment")
        commit = os.path.join(deployment, "commit")
        bin_dir = os.path.join(commit, "files", "bin")
        os.makedirs(bin_dir)
        for name in ("deblauncher-host", "deblauncher-run"):
            path = os.path.join(bin_dir, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/usr/bin/env python3\n")
            os.chmod(path, 0o755)
        os.symlink("commit", os.path.join(deployment, "active"))
        info = os.path.join(directory, "flatpak-info")
        with open(info, "w", encoding="utf-8") as handle:
            handle.write(
                "[Instance]\napp-path=%s\n" % os.path.join(commit, "files")
            )
        return deployment, commit, bin_dir, info

    def test_stable_bin_dir_rejects_missing_and_non_symlink_active(self):
        with tempfile.TemporaryDirectory() as directory:
            deployment, commit, _bin_dir, info = self.make_deployment(directory)
            active = os.path.join(deployment, "active")
            os.unlink(active)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertEqual(context.exception.code, "flatpak_active_missing")
            os.makedirs(active)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertEqual(context.exception.code, "flatpak_active_missing")
            os.rmdir(active)
            wrong = os.path.join(deployment, "other")
            os.makedirs(wrong)
            os.symlink("other", active)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertEqual(context.exception.code, "flatpak_active_mismatch")
            os.unlink(active)
            os.symlink("commit", active)
            for name in os.listdir(commit):
                path = os.path.join(commit, name)
                if os.path.isdir(path) and not os.path.islink(path):
                    import shutil
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info)
            self.assertEqual(context.exception.code, "flatpak_stable_files_missing")

    def test_stable_bin_dir_missing_info_and_constructor_exec(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(os.path.join(directory, "absent"))
            self.assertEqual(context.exception.code, "flatpak_info_missing")
            deployment, _commit, bin_dir, info = self.make_deployment(directory)
            os.chmod(os.path.join(bin_dir, "deblauncher-run"), 0o600)
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.HostBridge(info, runner=lambda *a, **k: None)
            self.assertEqual(context.exception.code, "stable_script_missing")
            self.assertIsNotNone(deployment)

    def test_call_invalid_response_shapes_and_defaults(self):
        def proc(code=0, stdout="", stderr=""):
            return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

        with tempfile.TemporaryDirectory() as directory:
            deployment, _commit, _bin_dir, info = self.make_deployment(directory)
            bridge = host_bridge.HostBridge(
                info, runner=lambda *a, **k: proc(0, "[]", "")
            )
            with self.assertRaises(HostBridgeError) as context:
                bridge.call("package-files", {})
            self.assertEqual(context.exception.code, "host_invalid_response")

            responses = [
                json.dumps({"ok": True, "result": None}),
                json.dumps({"ok": False, "error": {}}),
                json.dumps({"ok": False, "error": {"code": "x", "message": "m"}}),
            ]

            def runner(argv, **kwargs):
                return proc(0, responses.pop(0), "")

            bridge = host_bridge.HostBridge(info, runner=runner)
            self.assertIsNone(bridge.call("package-files", {}))
            with self.assertRaises(HostBridgeError) as context:
                bridge.call("package-files", {})
            self.assertEqual(context.exception.code, "host_error")
            self.assertEqual(context.exception.detail, "")
            with self.assertRaises(HostBridgeError) as context:
                bridge.call("package-files", {})
            self.assertEqual(context.exception.code, "x")
            self.assertEqual(context.exception.detail, "")
            self.assertIsNotNone(deployment)


class RegressionDeepTest(unittest.TestCase):
    def test_parse_size_bytes_rejects_malformed_number(self):
        self.assertIsNone(apt.parse_size_bytes("1.2.3 MB"))
        self.assertIsNone(apt.parse_size_bytes("--1 MB"))

    def test_process_start_time_rejects_invalid_types(self):
        self.assertIsNone(locks.process_start_time(None))
        self.assertIsNone(locks.process_start_time("abc"))
        self.assertIsNone(locks.process_start_time(-1))


if __name__ == "__main__":
    unittest.main()
