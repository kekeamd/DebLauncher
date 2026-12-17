# Fichier réalisé avec une assistance IA.
"""Tests du cycle de vie du contrôleur : démarrage, réglages, verrou, orphelins.

Ces tests complètent les scénarios des sections I, J et K du cahier des
charges. Les corps du contrôleur ne sont pas encore écrits : chaque test
échoue avec NotImplementedError tant que la méthode appelée n'est pas
implémentée.
"""

import copy
import json
import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from test_controller import (  # noqa: E402
    ControllerTestBase,
    FakePrompts,
    RUN_SCRIPT,
    TIMESTAMP_PREFIX,
    base_state,
    configure_install_responses,
    make_app,
    make_container,
)

from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    OP_INSTALL,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_CONTAINER_MISSING,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_MENU_MISSING,
    REPAIR_RECOVERED,
    REPAIR_UPDATE_INCOMPLETE,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock, add_reference  # noqa: E402
from deblauncher.core.state import default_state  # noqa: E402

DESKTOP_PATH = (
    "/home/user/.local/share/applications/"
    "io.github.kekeamd.DebLauncher.gimp.desktop"
)
OBSIDIAN_DESKTOP_PATH = (
    "/home/user/.local/share/applications/"
    "io.github.kekeamd.DebLauncher.obsidian.desktop"
)
OTHER_DESKTOP_PATH = (
    "/home/user/.local/share/applications/"
    "io.github.kekeamd.DebLauncher.inkscape.desktop"
)
ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
ORIGINAL_DESKTOP = (
    "[Desktop Entry]\n"
    "Name=GIMP\n"
    "TryExec=/old/run\n"
    "Exec=/old/run --container deblauncher --app-id gimp -- gimp %U\n"
    "Icon=/home/user/icon.png\n"
    "X-DebLauncher-Container=deblauncher\n"
    "X-DebLauncher-Package=gimp\n"
    "X-DebLauncher-Version=2.10.36-2\n"
)


def pending_operation(operation_type, **fields):
    pending = {
        "type": operation_type,
        "step": "test",
        "started_at": "2026-12-17T11:55:00+00:00",
    }
    pending.update(fields)
    return pending


def scan_entry(
    path=DESKTOP_PATH,
    container=PRIMARY_CONTAINER,
    package="gimp",
    version="2.10.36-2",
    name="GIMP",
    try_exec=RUN_SCRIPT,
    exec_value=None,
    app_id=None,
):
    if exec_value is None:
        command_id = app_id if app_id is not None else package
        exec_value = (
            RUN_SCRIPT
            + " --container "
            + container
            + " --app-id "
            + command_id
            + " -- "
            + package
            + " %U"
        )
    return {
        "path": path,
        "container": container,
        "package": package,
        "version": version,
        "name": name,
        "try_exec": try_exec,
        "exec": exec_value,
    }


def labeled_container(name):
    return {
        "name": name,
        "running": False,
        "created": "2026-12-17T10:00:00Z",
        "size": "1.0 GB",
    }


def package_status(installed=True, status="install ok installed", version="2.10.36-2"):
    return {
        "returncode": 0,
        "installed": installed,
        "status": status,
        "version": version,
        "architecture": "amd64",
        "stderr": "",
    }


class ControllerLifecycleBase(ControllerTestBase):
    """Helpers communs aux scénarios de cycle de vie."""

    def scan_entry_for_app(self, app, path=None):
        return scan_entry(
            path=path or app["desktop_entry_paths"][0],
            container=app["container_name"],
            package=app["package_name"],
            version=app["version"],
            name=app["display_name"],
            app_id=app["id"],
        )

    def save_and_start(self, state, entries=None):
        self.store.save(state)
        if entries is None:
            entries = []
            for app in state["apps"]:
                for path in app["desktop_entry_paths"]:
                    entries.append(self.scan_entry_for_app(app, path))
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        return self.controller.startup()

    def write_raw_state(self, payload, path=None):
        target = path or self.store.state_path
        with open(target, "w", encoding="utf-8") as handle:
            if isinstance(payload, str):
                handle.write(payload)
            else:
                json.dump(payload, handle)

    def write_readonly_state(self):
        raw = default_state()
        raw["schema_version"] = STATE_SCHEMA_VERSION + 98
        self.write_raw_state(raw)
        with open(self.store.state_path, encoding="utf-8") as handle:
            return handle.read()

    def list_labeled(self, *names):
        self.host.responses["list-labeled-containers"] = {
            "containers": [labeled_container(name) for name in names]
        }

    def set_container_info(self, name, exists=True, has_label=True, running=False):
        def container_info(payload):
            if payload["name"] == name:
                return {
                    "exists": exists,
                    "running": running if exists else False,
                    "has_label": has_label if exists else False,
                    "created": "2026-12-17T10:00:00Z" if exists else "",
                    "size": "1.0 GB" if exists else None,
                }
            return {
                "exists": True,
                "running": True,
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        self.host.responses["container-info"] = container_info

    def successful_uninstall_package(self):
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }

    def acquire_lock(self):
        lock = OperationLock(self.data_dir)
        lock.acquire()
        self.addCleanup(lock.release)
        return lock

    def assert_lock_free(self):
        lock = OperationLock(self.data_dir)
        self.assertFalse(lock.held())
        self.assertFalse(lock.is_locked_by_other())


class StartupLifecycleTest(ControllerLifecycleBase):
    def test_startup_keeps_healthy_app_ok_with_empty_reason(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH], icon_paths=[ICON_PATH])],
            containers=[make_container()],
        )
        self.host.set_container_running(PRIMARY_CONTAINER, False)
        report = self.save_and_start(state)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertEqual(len(report.apps), 1)

    def test_startup_does_not_start_stopped_container_or_modify_state(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH])],
            containers=[make_container()],
        )
        self.host.set_container_running(PRIMARY_CONTAINER, False)
        before = copy.deepcopy(state)
        self.save_and_start(state)
        self.assertNotIn("start-container", self.host.commands())
        self.assertNotIn("create-container", self.host.commands())
        self.assertEqual(self.store.load().state, before)

    def test_startup_does_not_list_tracked_container_as_orphan(self):
        state = base_state(containers=[make_container()])
        self.list_labeled(PRIMARY_CONTAINER)
        report = self.save_and_start(state)
        self.assertEqual(report.orphan_containers, [])
        self.assertEqual(self.controller.list_orphan_containers(), [])

    def test_startup_orphans_keep_stable_sorted_order(self):
        self.list_labeled("deblauncher-3", "deblauncher-2")
        report = self.save_and_start(base_state())
        self.assertEqual(
            [item["name"] for item in report.orphan_containers],
            ["deblauncher-2", "deblauncher-3"],
        )
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-2", "deblauncher-3"],
        )

    def test_startup_ignores_desktop_entry_of_another_application(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH])],
            containers=[make_container()],
        )
        entries = [
            scan_entry(
                path=OTHER_DESKTOP_PATH,
                container="deblauncher-2",
                package="inkscape",
                name="Inkscape",
                app_id="inkscape",
            )
        ]
        self.save_and_start(state, entries)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_marks_entry_with_wrong_container_as_menu_missing(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH])],
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ],
        )
        entries = [
            scan_entry(path=DESKTOP_PATH, container="deblauncher-2", app_id="gimp")
        ]
        self.save_and_start(state, entries)
        saved = self.store.load().state
        app = [item for item in saved["apps"] if item["id"] == "gimp"][0]
        self.assertEqual(app["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(app["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_marks_entry_with_wrong_version_as_menu_missing(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH])],
            containers=[make_container()],
        )
        entries = [scan_entry(path=DESKTOP_PATH, version="1.0-1", app_id="gimp")]
        self.save_and_start(state, entries)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_marks_empty_try_exec_or_exec_as_menu_missing(self):
        state = base_state(
            apps=[
                make_app(
                    app_id="gimp",
                    package="gimp",
                    desktop_paths=[DESKTOP_PATH],
                ),
                make_app(
                    app_id="obsidian",
                    package="obsidian",
                    display_name="Obsidian",
                    desktop_paths=[OBSIDIAN_DESKTOP_PATH],
                ),
            ],
            containers=[make_container()],
        )
        entries = [
            scan_entry(path=DESKTOP_PATH, try_exec="", app_id="gimp"),
            scan_entry(
                path=OBSIDIAN_DESKTOP_PATH,
                package="obsidian",
                name="Obsidian",
                exec_value="",
                app_id="obsidian",
            ),
        ]
        self.save_and_start(state, entries)
        saved = self.store.load().state
        apps = {app["id"]: app for app in saved["apps"]}
        for app_id in ("gimp", "obsidian"):
            with self.subTest(app_id=app_id):
                self.assertEqual(apps[app_id]["status"], STATUS_NEEDS_REPAIR)
                self.assertEqual(
                    apps[app_id]["repair_reason"], REPAIR_MENU_MISSING
                )

    def test_startup_prioritizes_menu_missing_over_launcher_path_changed(self):
        state = base_state(
            apps=[
                make_app(
                    desktop_paths=[OTHER_DESKTOP_PATH, DESKTOP_PATH],
                )
            ],
            containers=[make_container()],
        )
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                try_exec="/old/bin/deblauncher-run",
                exec_value=(
                    "/old/bin/deblauncher-run --container deblauncher "
                    "--app-id gimp -- gimp %U"
                ),
                app_id="gimp",
            )
        ]
        self.save_and_start(state, entries)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_prioritizes_container_missing_over_menu_missing(self):
        state = base_state(
            apps=[make_app(desktop_paths=[DESKTOP_PATH])],
            containers=[make_container()],
        )
        self.host.configure_container(PRIMARY_CONTAINER, exists=False)
        self.save_and_start(state, [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_CONTAINER_MISSING)

    def test_startup_restored_backup_reports_status_and_is_writable(self):
        backup = default_state()
        backup["settings"]["container_idle_stop_seconds"] = 60
        self.write_raw_state(backup, self.store.backup_path)
        report = self.controller.startup()
        self.assertEqual(report.state_status, "restored_backup")
        self.assertFalse(report.readonly)
        self.assertTrue(os.path.exists(self.store.state_path))
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            60,
        )

    def test_startup_migrates_older_schema(self):
        self.write_raw_state(
            {"schema_version": 0, "apps": [], "containers": []}
        )
        report = self.controller.startup()
        self.assertEqual(report.state_status, "migrated")
        self.assertFalse(report.readonly)
        saved = self.store.load().state
        self.assertEqual(saved["schema_version"], STATE_SCHEMA_VERSION)
        self.assertIn("settings", saved)
        self.assertIsNone(saved["pending_operation"])

    def test_startup_empty_lost_with_unreadable_backup_proposes_adoption(self):
        self.write_raw_state("{")
        self.write_raw_state("pas du json", self.store.backup_path)
        self.list_labeled("deblauncher-2")
        report = self.controller.startup()
        self.assertEqual(report.state_status, "empty_lost")
        self.assertFalse(report.readonly)
        self.assertEqual(
            [item["name"] for item in report.orphan_containers],
            ["deblauncher-2"],
        )

    def test_startup_readonly_newer_schema_blocks_writes_and_inspection(self):
        before = self.write_readonly_state()
        self.list_labeled("deblauncher-2")
        report = self.controller.startup()
        self.assertTrue(report.readonly)
        self.assertEqual(report.state_status, "readonly_newer")
        self.assertEqual(report.orphan_containers, [])
        self.assertFalse(report.show_association_prompt)
        self.assertNotIn("list-labeled-containers", self.host.commands())
        self.assertNotIn("start-container", self.host.commands())
        self.assertNotIn("create-container", self.host.commands())
        with open(self.store.state_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_startup_readonly_newer_backup_is_readonly(self):
        self.write_raw_state("{")
        self.write_raw_state({"schema_version": STATE_SCHEMA_VERSION + 98}, self.store.backup_path)
        self.list_labeled("deblauncher-2")
        report = self.controller.startup()
        self.assertTrue(report.readonly)
        self.assertEqual(report.state_status, "readonly_newer")
        self.assertNotIn("list-labeled-containers", self.host.commands())

    def test_startup_purges_tmp_and_stale_refs_and_keeps_active(self):
        active_path = add_reference(self.data_dir, PRIMARY_CONTAINER, "gimp")
        refs_dir = os.path.dirname(active_path)
        stale_path = os.path.join(refs_dir, "999999-1.json")
        with open(stale_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "pid": 999999,
                    "start_time": "1",
                    "container": PRIMARY_CONTAINER,
                    "app_id": "absent",
                },
                handle,
            )
        temporary_path = os.path.join(refs_dir, "x.tmp")
        with open(temporary_path, "w", encoding="utf-8") as handle:
            handle.write("x")
        self.save_and_start(base_state())
        self.assertTrue(os.path.exists(active_path))
        self.assertFalse(os.path.exists(stale_path))
        self.assertFalse(os.path.exists(temporary_path))

    def test_startup_resume_install_keeps_journal_when_repair_fails(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[DESKTOP_PATH],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(installed=True)
        self.host.responses["repair-dpkg"] = HostBridgeError(
            "host_error", "La réparation dpkg a échoué."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("destroy-container", self.host.commands())

    def test_startup_resume_install_keeps_journal_when_status_unreadable(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(installed=True)
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": {
                "returncode": 1,
                "installed": False,
                "status": "",
                "version": "",
                "architecture": "",
                "stderr": "dpkg-query indisponible",
            },
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertNotIn("uninstall-package", self.host.commands())

    def test_startup_resume_install_half_installed_repairs_then_removes(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[],
            created_containers=[],
        )
        self.store.save(state)
        damaged = package_status(
            installed=False,
            status="install ok half-installed",
            version="2.10.36-2",
        )
        self.host.responses["package-status"] = damaged
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": damaged,
        }
        self.successful_uninstall_package()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertTrue(self.host.calls_for("repair-dpkg"))
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("destroy-container", self.host.commands())

    def test_startup_resume_install_with_empty_created_lists_cleans_nothing(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(
            installed=False, status="install ok not-installed", version=""
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("destroy-container", self.host.commands())

    def test_startup_resume_install_keeps_journal_when_file_removal_fails(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[DESKTOP_PATH],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(
            installed=False, status="install ok not-installed", version=""
        )
        self.host.responses["remove-managed-file"] = HostBridgeError(
            "remove_failed", "Impossible de supprimer le lanceur."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertIn(DESKTOP_PATH, pending["created_paths"])

    def test_startup_resume_update_package_absent_marks_update_incomplete(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": package_status(
                installed=False, status="install ok not-installed", version=""
            ),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )

    def test_startup_resume_update_keeps_needs_repair_at_new_version(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.1-1",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_UPDATE_INCOMPLETE,
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": package_status(version="1.1-1"),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["version"], "1.1-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )

    def test_startup_resume_uninstall_folder_failure_keeps_journal(self):
        app = make_app(
            app_id="gimp", package="gimp", desktop_paths=[DESKTOP_PATH]
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UNINSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            data_paths_to_delete=["/home/user/.config/gimp"],
        )
        self.store.save(state)
        self.successful_uninstall_package()
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(
            pending["data_paths_to_delete"], ["/home/user/.config/gimp"]
        )

    def test_startup_resume_uninstall_package_already_absent(self):
        app = make_app(
            app_id="gimp", package="gimp", desktop_paths=[DESKTOP_PATH]
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UNINSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            data_paths_to_delete=[],
        )
        self.store.save(state)
        self.host.responses["uninstall-package"] = {
            "remove": {
                "returncode": 0,
                "stdout": "Package 'gimp' is not installed, so not removed\n",
                "stderr": "",
            },
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])
        self.assertIn(
            {"path": DESKTOP_PATH}, self.host.calls_for("remove-managed-file")
        )

    def test_startup_resume_remove_all_partial_on_container_failure(self):
        state = default_state()
        state["pending_operation"] = pending_operation(
            OP_REMOVE_ALL,
            containers_left=[PRIMARY_CONTAINER, "deblauncher-2"],
            data_paths_to_delete=[],
        )
        self.store.save(state)

        def destroy_container(payload):
            if payload["name"] == "deblauncher-2":
                raise HostBridgeError(
                    "destroy_failed", "Impossible de supprimer le conteneur."
                )
            return {
                "name": payload["name"],
                "removed": True,
                "already_absent": False,
            }

        self.host.responses["destroy-container"] = destroy_container
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        destroyed = {
            payload["name"] for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})

    def test_startup_resume_repair_launcher_unreadable_keeps_journal(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_REPAIR_LAUNCHER, target_paths=[DESKTOP_PATH]
        )
        self.store.save(state)
        self.host.responses["read-desktop-entry"] = HostBridgeError(
            "invalid_path", "Le fichier .desktop est illisible."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED
        )
        self.assertNotIn("write-desktop-entry", self.host.commands())

    def test_startup_resume_repair_launcher_write_failure_keeps_journal(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_REPAIR_LAUNCHER, target_paths=[DESKTOP_PATH]
        )
        self.store.save(state)
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = HostBridgeError(
            "menu_failed", "Impossible d'écrire le fichier .desktop."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED
        )
        self.assertTrue(self.host.calls_for("write-desktop-entry"))

    def test_startup_malformed_pending_operation_falls_back_to_empty_lost(self):
        raw = default_state()
        raw["pending_operation"] = {"type": "inconnu"}
        self.write_raw_state(raw)
        report = self.controller.startup()
        self.assertEqual(report.state_status, "empty_lost")
        self.assertFalse(report.readonly)
        self.assertFalse(report.resumed_operation)
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertNotIn("destroy-container", self.host.commands())

    def test_check_prerequisites_propagates_host_error(self):
        self.host.responses["check-prerequisites"] = HostBridgeError(
            "host_error", "L'assistant hôte a échoué."
        )
        with self.assertRaises(HostBridgeError) as context:
            self.controller.check_prerequisites()
        self.assertEqual(context.exception.code, "host_error")

    def test_list_apps_before_startup_returns_empty(self):
        self.assertEqual(self.controller.list_apps(), [])
        self.assertEqual(self.host.calls, [])

    def test_list_orphan_containers_before_startup_returns_empty(self):
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.host.calls, [])


class SettingsLockReadonlyTest(ControllerLifecycleBase):
    def test_set_idle_timeout_accepts_bounds_and_clamps_negative(self):
        self.startup_with(base_state())
        self.assertEqual(self.controller.set_idle_timeout(30), 30)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            30,
        )
        self.assertEqual(self.controller.set_idle_timeout(3600), 3600)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            3600,
        )
        self.assertEqual(self.controller.set_idle_timeout(-5), 30)
        self.assertEqual(self.controller.set_idle_timeout(9999), 3600)

    def test_set_idle_timeout_rejects_invalid_types(self):
        self.startup_with(base_state())
        for value in (True, False, 120.0, None, "120"):
            with self.subTest(value=value), self.assertRaises(
                ControllerError
            ) as context:
                self.controller.set_idle_timeout(value)
            self.assertEqual(context.exception.code, "invalid_argument")
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            120,
        )

    def test_set_idle_timeout_readonly_state(self):
        before = self.write_readonly_state()
        self.controller.startup()
        with self.assertRaises(ControllerError) as context:
            self.controller.set_idle_timeout(60)
        self.assertEqual(context.exception.code, "readonly_state")
        with open(self.store.state_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_set_deb_association_rejects_non_boolean_values(self):
        self.startup_with(base_state())
        for value in (1, 0, None, "oui"):
            with self.subTest(value=value), self.assertRaises(
                ControllerError
            ) as context:
                self.controller.set_deb_association(value)
            self.assertEqual(context.exception.code, "invalid_argument")
        self.assertEqual(self.host.calls_for("set-deb-association"), [])
        settings = self.store.load().state["settings"]
        self.assertFalse(settings["deb_association_prompted"])
        self.assertFalse(settings["deb_association_enabled"])

    def test_set_deb_association_false_without_prompt(self):
        self.startup_with(base_state())
        self.assertFalse(self.controller.set_deb_association(False))
        settings = self.store.load().state["settings"]
        self.assertTrue(settings["deb_association_prompted"])
        self.assertFalse(settings["deb_association_enabled"])
        self.assertEqual(
            self.host.calls_for("set-deb-association"), [{"enabled": False}]
        )

    def test_set_deb_association_host_failure_keeps_state(self):
        self.startup_with(base_state())
        self.host.responses["set-deb-association"] = HostBridgeError(
            "host_error", "Impossible de modifier l'association."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.set_deb_association(True)
        self.assertEqual(context.exception.code, "host_error")
        settings = self.store.load().state["settings"]
        self.assertFalse(settings["deb_association_prompted"])
        self.assertFalse(settings["deb_association_enabled"])

    def test_set_deb_association_readonly_state(self):
        self.write_readonly_state()
        self.controller.startup()
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.set_deb_association(True)
        self.assertEqual(context.exception.code, "readonly_state")
        self.assertEqual(self.host.calls, [])

    def test_readonly_state_refuses_all_mutations_and_preparations(self):
        before = self.write_readonly_state()
        self.controller.startup()
        self.host.calls.clear()
        source = self.make_source()
        actions = [
            ("set_idle_timeout", lambda: self.controller.set_idle_timeout(60)),
            ("set_deb_association", lambda: self.controller.set_deb_association(True)),
            (
                "install_deb",
                lambda: self.controller.install_deb(source, FakePrompts()),
            ),
            (
                "update_app",
                lambda: self.controller.update_app("gimp", source, FakePrompts()),
            ),
            ("uninstall_app", lambda: self.controller.uninstall_app("gimp", [])),
            ("repair_launcher", lambda: self.controller.repair_launcher("gimp")),
            (
                "prepare_uninstall",
                lambda: self.controller.prepare_uninstall("gimp"),
            ),
            (
                "prepare_remove_all",
                lambda: self.controller.prepare_remove_all(),
            ),
            (
                "remove_all",
                lambda: self.controller.remove_all([], confirmed=True),
            ),
        ]
        for label, action in actions:
            with self.subTest(action=label), self.assertRaises(
                ControllerError
            ) as context:
                action()
            self.assertEqual(context.exception.code, "readonly_state")
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.work_entries(), [])
        with open(self.store.state_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_operations_refuse_when_operation_lock_held(self):
        app = make_app(desktop_paths=[DESKTOP_PATH])
        state = base_state(apps=[app], containers=[make_container()])
        self.list_labeled("deblauncher-2")
        self.startup_with(state)
        self.host.calls.clear()
        source = self.make_source()
        self.acquire_lock()
        actions = [
            (
                "set_deb_association",
                lambda: self.controller.set_deb_association(True),
            ),
            (
                "install_deb",
                lambda: self.controller.install_deb(source, FakePrompts()),
            ),
            (
                "update_app",
                lambda: self.controller.update_app("gimp", source, FakePrompts()),
            ),
            ("uninstall_app", lambda: self.controller.uninstall_app("gimp", [])),
            ("repair_launcher", lambda: self.controller.repair_launcher("gimp")),
            (
                "remove_all",
                lambda: self.controller.remove_all([], confirmed=True),
            ),
            (
                "prepare_uninstall",
                lambda: self.controller.prepare_uninstall("gimp"),
            ),
            (
                "prepare_remove_all",
                lambda: self.controller.prepare_remove_all(),
            ),
            (
                "adopt_container",
                lambda: self.controller.adopt_container("deblauncher-2"),
            ),
            (
                "delete_orphan_container",
                lambda: self.controller.delete_orphan_container(
                    "deblauncher-2", confirmed=True
                ),
            ),
        ]
        for label, action in actions:
            with self.subTest(action=label), self.assertRaises(
                ControllerError
            ) as context:
                action()
            self.assertEqual(context.exception.code, "operation_busy")
        self.assertEqual(self.host.calls, [])

    def test_set_deb_association_releases_lock_after_success(self):
        self.startup_with(base_state())
        self.assertTrue(self.controller.set_deb_association(True))
        self.assert_lock_free()

    def test_install_success_releases_lock_and_never_acquires_twice(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)

        def install_deb(payload):
            probe = OperationLock(self.data_dir)
            self.assertTrue(probe.is_locked_by_other())
            return {
                "install": {
                    "returncode": 0,
                    "stdout": "Setting up gimp\n",
                    "stderr": "",
                },
                "mark_manual": {"returncode": 0, "stdout": "", "stderr": ""},
            }

        self.host.responses["install-deb"] = install_deb
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assert_lock_free()

    def test_update_success_releases_lock(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "updated")
        self.assert_lock_free()

    def test_uninstall_success_releases_lock(self):
        app = make_app(
            app_id="gimp", package="gimp", desktop_paths=[DESKTOP_PATH]
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.successful_uninstall_package()
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assert_lock_free()

    def test_repair_launcher_success_releases_lock(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = {"path": DESKTOP_PATH}
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assert_lock_free()

    def test_remove_all_success_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assert_lock_free()

    def test_set_deb_association_failure_releases_lock(self):
        self.startup_with(base_state())
        self.host.responses["set-deb-association"] = HostBridgeError(
            "host_error", "Impossible de modifier l'association."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.set_deb_association(True)
        self.assertEqual(context.exception.code, "host_error")
        self.assert_lock_free()

    def test_install_cancel_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assert_lock_free()

    def test_update_cancel_releases_lock(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts(update_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assert_lock_free()

    def test_uninstall_running_app_error_releases_lock(self):
        app = make_app(
            app_id="gimp", package="gimp", desktop_paths=[DESKTOP_PATH]
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [
                {
                    "pid": 42,
                    "container": PRIMARY_CONTAINER,
                    "app_id": "gimp",
                }
            ],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", [])
        self.assertEqual(context.exception.code, "app_running")
        self.assert_lock_free()

    def test_repair_launcher_invalid_desktop_error_releases_lock(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = HostBridgeError(
            "invalid_path", "Le fichier .desktop est illisible."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "invalid_path")
        self.assert_lock_free()

    def test_remove_all_refusal_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=False)
        self.assertEqual(context.exception.code, "confirmation_required")
        self.assert_lock_free()

    def test_check_prerequisites_and_list_apps_do_not_take_lock(self):
        expected = {
            "checks": {"distrobox": True, "podman": True},
            "all_ok": True,
        }
        self.host.responses["check-prerequisites"] = expected
        self.assertEqual(self.controller.check_prerequisites(), expected)
        lock = OperationLock(self.data_dir)
        self.assertFalse(os.path.exists(lock.lock_path))
        self.assertFalse(lock.is_locked_by_other())
        self.startup_with(base_state())
        self.assertFalse(os.path.exists(lock.lock_path))
        self.assertEqual(self.controller.list_apps(), [])
        self.assertFalse(lock.is_locked_by_other())


class OrphanLifecycleTest(ControllerLifecycleBase):
    def test_list_orphan_containers_ignores_tracked_and_ignored(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.list_labeled(PRIMARY_CONTAINER, "deblauncher-2", "deblauncher-3")
        self.startup_with(state)
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-3"],
        )
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-3"],
        )
        self.controller.ignore_container("deblauncher-3")
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(
            [item["name"] for item in self.store.load().state["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )

    def test_ignore_container_rejects_invalid_name_and_tracked_container(self):
        state = base_state(containers=[make_container()])
        self.startup_with(state)
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.ignore_container("../evil")
        self.assertEqual(context.exception.code, "invalid_argument")
        with self.assertRaises(ControllerError) as context:
            self.controller.ignore_container(PRIMARY_CONTAINER)
        self.assertEqual(context.exception.code, "container_tracked")
        self.assertEqual(self.store.load().state, before)

    def test_ignore_container_does_not_modify_saved_state(self):
        state = base_state(containers=[make_container()])
        self.list_labeled(PRIMARY_CONTAINER, "deblauncher-2")
        self.startup_with(state)
        before = self.store.load().state
        self.controller.ignore_container("deblauncher-2")
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_rejects_invalid_name_and_tracked_container(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("../evil")
        self.assertEqual(context.exception.code, "invalid_argument")
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "container_tracked")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_rejects_missing_and_unlabeled_container(self):
        self.list_labeled("deblauncher-2")
        self.startup_with(base_state())
        before = self.store.load().state
        self.set_container_info("deblauncher-2", exists=False)
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "container_missing")
        self.set_container_info("deblauncher-2", exists=True, has_label=False)
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "container_not_owned")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_requires_desktop_entry(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        self.host.responses["scan-desktop-entries"] = {"entries": []}
        self.startup_with(base_state())
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "no_desktop_entries")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_rejects_entry_without_package(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container="deblauncher-2",
                package="",
                version="1.0-1",
            )
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state())
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "invalid_desktop_entry")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_rejects_entry_with_invalid_version(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container="deblauncher-2",
                package="gimp",
                version="version invalide",
            )
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state())
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "invalid_desktop_entry")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_rebuilds_multiple_apps_as_recovered(self):
        state = base_state(containers=[make_container()])
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container="deblauncher-2",
                package="gimp",
                version="2.10.36-2",
                name="GIMP",
                app_id="gimp",
            ),
            scan_entry(
                path=OBSIDIAN_DESKTOP_PATH,
                container="deblauncher-2",
                package="obsidian",
                version="1.5.0-1",
                name="Obsidian",
                app_id="obsidian",
            ),
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(state)
        result = self.controller.adopt_container("deblauncher-2")
        self.assertEqual(result["container"], "deblauncher-2")
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        adopted = saved["containers"][1]
        self.assertFalse(adopted["primary"])
        self.assertEqual(adopted["order"], 1)
        self.assertEqual(len(saved["apps"]), 2)
        packages = {app["package_name"]: app for app in saved["apps"]}
        self.assertEqual(set(packages), {"gimp", "obsidian"})
        for package, app in packages.items():
            with self.subTest(package=package):
                self.assertEqual(app["container_name"], "deblauncher-2")
                self.assertEqual(app["status"], STATUS_NEEDS_REPAIR)
                self.assertEqual(app["repair_reason"], REPAIR_RECOVERED)
                self.assertEqual(app["architecture"], "unknown")
                self.assertTrue(
                    app["installed_at"].startswith(TIMESTAMP_PREFIX)
                )
                self.assertTrue(
                    app["updated_at"].startswith(TIMESTAMP_PREFIX)
                )
        self.assertEqual(packages["gimp"]["desktop_entry_paths"], [DESKTOP_PATH])
        self.assertEqual(packages["gimp"]["display_name"], "GIMP")
        self.assertEqual(len(result["apps"]), 2)

    def test_adopt_container_merges_duplicate_package_entries(self):
        second_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.gimp-extra.desktop"
        )
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container="deblauncher-2",
                package="gimp",
                version="2.10.36-2",
                name="GIMP",
                app_id="gimp",
            ),
            scan_entry(
                path=second_path,
                container="deblauncher-2",
                package="gimp",
                version="2.10.36-2",
                name="GIMP",
                app_id="gimp",
            ),
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        self.controller.adopt_container("deblauncher-2")
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 1)
        app = saved["apps"][0]
        self.assertEqual(app["package_name"], "gimp")
        self.assertEqual(app["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(app["repair_reason"], REPAIR_RECOVERED)
        self.assertEqual(
            set(app["desktop_entry_paths"]), {DESKTOP_PATH, second_path}
        )

    def test_adopt_container_refuses_orphan_not_in_startup_list(self):
        self.startup_with(base_state())
        self.set_container_info("deblauncher-2")
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "not_orphan")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_after_ignore_is_refused(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        self.startup_with(base_state())
        before = self.store.load().state
        self.controller.ignore_container("deblauncher-2")
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "container_ignored")
        self.assertEqual(self.store.load().state, before)

    def test_delete_orphan_container_validation_and_confirmation_types(self):
        state = base_state(containers=[make_container()])
        self.list_labeled(PRIMARY_CONTAINER, "deblauncher-2")
        self.startup_with(state)
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.delete_orphan_container("../evil", confirmed=True)
        self.assertEqual(context.exception.code, "invalid_argument")
        with self.assertRaises(ControllerError) as context:
            self.controller.delete_orphan_container(
                PRIMARY_CONTAINER, confirmed=True
            )
        self.assertEqual(context.exception.code, "container_tracked")
        for value in ("oui", 1, 0, None):
            with self.subTest(confirmed=value), self.assertRaises(
                ControllerError
            ) as context:
                self.controller.delete_orphan_container(
                    "deblauncher-2", confirmed=value
                )
            self.assertEqual(context.exception.code, "invalid_argument")
        with self.assertRaises(ControllerError) as context:
            self.controller.delete_orphan_container(
                "deblauncher-2", confirmed=False
            )
        self.assertEqual(context.exception.code, "confirmation_required")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(self.store.load().state, before)

    def test_delete_orphan_container_rejects_ignored_orphan(self):
        self.list_labeled("deblauncher-2")
        self.startup_with(base_state())
        self.controller.ignore_container("deblauncher-2")
        with self.assertRaises(ControllerError) as context:
            self.controller.delete_orphan_container(
                "deblauncher-2", confirmed=True
            )
        self.assertEqual(context.exception.code, "container_ignored")
        self.assertEqual(self.host.calls_for("destroy-container"), [])

    def test_delete_orphan_container_propagates_host_error(self):
        self.list_labeled("deblauncher-2")
        self.startup_with(base_state())
        before = self.store.load().state
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        with self.assertRaises(HostBridgeError) as context:
            self.controller.delete_orphan_container(
                "deblauncher-2", confirmed=True
            )
        self.assertEqual(context.exception.code, "destroy_failed")
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-2"],
        )
        self.assertEqual(self.store.load().state, before)

    def test_delete_orphan_container_success_removes_orphan_keeps_state(self):
        self.list_labeled("deblauncher-2", "deblauncher-3")
        self.startup_with(base_state())
        before = self.store.load().state
        self.host.responses["destroy-container"] = {
            "name": "deblauncher-2",
            "removed": True,
            "already_absent": False,
        }
        result = self.controller.delete_orphan_container(
            "deblauncher-2", confirmed=True
        )
        self.assertTrue(result["removed"])
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-3"],
        )
        self.assertEqual(self.store.load().state, before)

    def test_delete_orphan_container_already_absent_is_success(self):
        self.list_labeled("deblauncher-2")
        self.startup_with(base_state())
        before = self.store.load().state
        self.host.responses["destroy-container"] = {
            "name": "deblauncher-2",
            "removed": False,
            "already_absent": True,
        }
        result = self.controller.delete_orphan_container(
            "deblauncher-2", confirmed=True
        )
        self.assertTrue(
            result.get("removed") or result.get("already_absent")
        )
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.store.load().state, before)

    def test_startup_never_destroys_orphan(self):
        self.store.save(base_state())
        self.host.responses["scan-desktop-entries"] = {"entries": []}
        self.list_labeled("deblauncher-2")

        def destroy_container(payload):
            raise AssertionError("startup ne doit jamais détruire un orphelin")

        self.host.responses["destroy-container"] = destroy_container
        report = self.controller.startup()
        self.assertEqual(
            [item["name"] for item in report.orphan_containers],
            ["deblauncher-2"],
        )
        self.assertNotIn("destroy-container", self.host.commands())


if __name__ == "__main__":
    unittest.main()
