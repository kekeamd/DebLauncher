# Fichier réalisé avec une assistance IA.
"""Tests du cycle de vie du contrôleur : démarrage et reprise.

Ces tests complètent les scénarios des sections I, J et K du cahier des
charges, avec le faux hôte de test et sans dépendance à GTK.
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
    RUN_SCRIPT,
    base_state,
    make_app,
    make_container,
)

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
    icon=None,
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
        "icon": icon or "",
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
        probe = OperationLock(self.data_dir)
        self.assertFalse(probe.held())
        self.assertFalse(probe.is_locked_by_other())
        probe.acquire()
        try:
            self.assertTrue(probe.held())
            self.assertTrue(OperationLock(self.data_dir).is_locked_by_other())
        finally:
            probe.release()
        self.assertFalse(probe.held())
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def probe_operation_lock(self, command):
        source = self.host.responses.get(
            command, self.host.defaults.get(command)
        )

        def checked(payload):
            self.assertTrue(
                OperationLock(self.data_dir).is_locked_by_other(),
                "le verrou d'opération doit être tenu pendant %s" % command,
            )
            if callable(source):
                return source(payload)
            if isinstance(source, Exception):
                raise source
            return copy.deepcopy(source)

        self.host.responses[command] = checked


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
        self.assertEqual(self.controller.set_idle_timeout(90), 90)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            90,
        )
        self.assert_lock_free()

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
        with open(self.store.state_path, encoding="utf-8") as handle:
            state_before = handle.read()
        with open(self.store.backup_path, encoding="utf-8") as handle:
            backup_before = handle.read()
        self.list_labeled("deblauncher-2")
        report = self.controller.startup()
        self.assertTrue(report.readonly)
        self.assertEqual(report.state_status, "readonly_newer")
        self.assertNotIn("list-labeled-containers", self.host.commands())
        with open(self.store.state_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), state_before)
        with open(self.store.backup_path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), backup_before)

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

    def test_startup_host_errors_do_not_mark_healthy_apps(self):
        app = make_app(desktop_paths=[DESKTOP_PATH])
        state = base_state(apps=[app], containers=[make_container()])
        for command in ("scan-desktop-entries", "container-info"):
            with self.subTest(command=command):
                self.store.save(state)
                self.host.calls.clear()
                self.host.responses.pop("scan-desktop-entries", None)
                self.host.responses.pop("container-info", None)
                self.host.responses[command] = HostBridgeError(
                    "host_error", "Panne de l'hôte."
                )
                report = self.controller.startup()
                saved = self.store.load().state
                self.assertFalse(report.readonly)
                self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
                self.assertEqual(saved["apps"][0]["repair_reason"], "")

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

    def test_startup_cleans_leftover_work_files(self):
        state = base_state(containers=[make_container()])
        self.store.save(state)
        leftover = os.path.join(self.work_dir, "install-interrompu.deb")
        with open(leftover, "wb") as handle:
            handle.write(b"paquet")
        self.assertTrue(os.path.exists(leftover))
        self.controller.startup()
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(os.path.exists(leftover))

    def test_startup_resume_install_scan_removes_only_stray_desktop_entry(self):
        kept_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.autre.desktop"
        )
        stray_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.paquet.desktop"
        )
        created_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.ancien.desktop"
        )
        other_container_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.autre-conteneur.desktop"
        )
        other_package_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.autre-paquet.desktop"
        )
        other_app = make_app(
            app_id="autre",
            package="autre",
            container=PRIMARY_CONTAINER,
            desktop_paths=[kept_path],
        )
        state = base_state(apps=[other_app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="paquet",
            created_paths=[created_path],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(
            installed=False, status="install ok not-installed", version=""
        )
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(
                    path=stray_path,
                    container=PRIMARY_CONTAINER,
                    package="paquet",
                    app_id="paquet",
                ),
                scan_entry(
                    path=kept_path,
                    container=PRIMARY_CONTAINER,
                    package="paquet",
                    app_id="paquet",
                ),
                scan_entry(
                    path=other_container_path,
                    container="deblauncher-2",
                    package="paquet",
                    app_id="paquet",
                ),
                scan_entry(
                    path=other_package_path,
                    container=PRIMARY_CONTAINER,
                    package="autre",
                    app_id="autre",
                ),
            ]
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("remove-managed-file"),
            [{"path": created_path}, {"path": stray_path}],
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])

    def test_startup_resume_install_scan_error_still_removes_created_paths(self):
        created_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.ancien.desktop"
        )
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="paquet",
            created_paths=[created_path],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(
            installed=False, status="install ok not-installed", version=""
        )
        self.host.responses["scan-desktop-entries"] = HostBridgeError(
            "host_error", "Le scan des entrées de menu a échoué."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("remove-managed-file"),
            [{"path": created_path}],
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])

    def test_startup_resume_install_uninstall_failure_keeps_everything(self):
        created_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.paquet.desktop"
        )
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="paquet",
            created_paths=[created_path],
            created_containers=["deblauncher-2"],
        )
        self.store.save(state)
        self.host.responses["package-status"] = package_status(installed=True)
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": package_status(installed=True),
        }
        self.host.responses["uninstall-package"] = {
            "remove": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: échec de désinstallation\n",
            },
            "autoremove": None,
            "clean": None,
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertEqual(pending["container_name"], PRIMARY_CONTAINER)
        self.assertEqual(pending["package_name"], "paquet")
        self.assertEqual(pending["created_paths"], [created_path])
        self.assertEqual(pending["created_containers"], ["deblauncher-2"])

    def test_startup_resume_install_removes_stray_desktop_after_menu(self):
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
            "status": package_status(installed=True),
        }
        self.successful_uninstall_package()
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(path=DESKTOP_PATH),
                scan_entry(path=OTHER_DESKTOP_PATH, package="autre"),
            ]
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("remove-managed-file"),
            [{"path": DESKTOP_PATH}],
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])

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

    def test_startup_resume_update_updates_version_when_menu_matches(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(
                    path=DESKTOP_PATH,
                    container=PRIMARY_CONTAINER,
                    package="gimp",
                    version="1.1-1",
                    name="GIMP",
                    app_id="gimp",
                )
            ]
        }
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
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")

    def test_startup_resumes_update_before_reconciliation(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(
                    path=DESKTOP_PATH,
                    container=PRIMARY_CONTAINER,
                    package="gimp",
                    version="1.1-1",
                    name="GIMP",
                    app_id="gimp",
                )
            ]
        }
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": package_status(version="1.1-1"),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        commands = self.host.commands()
        self.assertLess(
            commands.index("repair-dpkg"), commands.index("container-info")
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["version"], "1.1-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)

    def test_startup_unresolved_update_reports_and_marks_update_incomplete(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            status=STATUS_OK,
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
            step="updating",
        )
        self.store.save(state)
        self.host.responses["repair-dpkg"] = HostBridgeError(
            "host_error", "La réparation dpkg a échoué."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        unresolved = report.unresolved_operation
        self.assertIsNotNone(unresolved)
        self.assertEqual(unresolved["type"], OP_UPDATE)
        self.assertEqual(unresolved["step"], "updating")
        self.assertTrue(unresolved["message"])
        self.assertIsInstance(unresolved["remaining"], dict)
        saved = self.store.load().state
        self.assertIsNotNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )

    def test_startup_resume_update_marks_incomplete_when_menu_missing(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["scan-desktop-entries"] = {"entries": []}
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

    def test_startup_resume_remove_all_refreshes_orphan_report(self):
        listed = {"containers": [labeled_container("deblauncher-3")]}

        def destroy_container(payload):
            listed["containers"] = [
                item
                for item in listed["containers"]
                if item["name"] != payload["name"]
            ]
            return {"name": payload["name"], "removed": True, "already_absent": False}

        self.host.responses["list-labeled-containers"] = lambda _payload: listed
        self.host.responses["destroy-container"] = destroy_container
        state = default_state()
        state["pending_operation"] = pending_operation(
            OP_REMOVE_ALL,
            containers_left=["deblauncher-3"],
            data_paths_to_delete=[],
        )
        self.store.save(state)
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(report.orphan_containers, [])
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertIn(
            {"name": "deblauncher-3"},
            self.host.calls_for("destroy-container"),
        )
        self.assertIsNone(self.store.load().state["pending_operation"])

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

    def test_startup_resume_repair_launcher_rejects_mismatched_markers(self):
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
        content = ORIGINAL_DESKTOP.replace(
            "X-DebLauncher-Package=gimp", "X-DebLauncher-Package=autre"
        ).replace(
            "X-DebLauncher-Version=2.10.36-2", "X-DebLauncher-Version=9.9-9"
        )
        self.host.responses["read-desktop-entry"] = {"content": content}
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

    def test_startup_resume_update_preserves_unrelated_launcher_repair(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UPDATE,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            previous_version="1.0-1",
        )
        self.store.save(state)
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(
                    path=DESKTOP_PATH,
                    version="1.0-1",
                    try_exec="/old/run",
                    exec_value=(
                        "/old/run --container deblauncher "
                        "--app-id gimp -- gimp %U"
                    ),
                    app_id="gimp",
                )
            ]
        }
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": package_status(version="1.0-1"),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED
        )

    def test_startup_resume_install_clears_journal_when_created_container_missing(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[],
            created_containers=[PRIMARY_CONTAINER],
        )
        self.store.save(state)
        self.host.responses["package-status"] = HostBridgeError(
            "container_missing", "Le conteneur deblauncher n'existe pas."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["containers"], [])

    def test_startup_resume_remove_all_keeps_journal_when_destroy_returns_not_removed(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_REMOVE_ALL,
            containers_left=[PRIMARY_CONTAINER],
            managed_files=[],
            data_paths_to_delete=[],
        )
        self.store.save(state)
        self.host.responses["destroy-container"] = {
            "name": PRIMARY_CONTAINER,
            "removed": False,
            "already_absent": False,
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["containers_left"], [PRIMARY_CONTAINER])
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER],
        )
        self.host.responses["destroy-container"] = {
            "name": PRIMARY_CONTAINER,
            "removed": True,
            "already_absent": False,
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["containers"], [])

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

    def test_startup_resume_update_arms_idle_timer(self):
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
            "status": package_status(installed=True, version="1.0-1"),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )

    def test_startup_resume_remove_all_keeps_journal_on_host_errors(self):
        data_path = "/home/user/.config/gimp"
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_REMOVE_ALL,
            containers_left=[PRIMARY_CONTAINER],
            managed_files=[DESKTOP_PATH],
            data_paths_to_delete=[data_path],
        )
        self.store.save(state)
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        self.host.responses["remove-managed-file"] = HostBridgeError(
            "remove_failed", "Impossible de supprimer le fichier."
        )
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["containers_left"], [PRIMARY_CONTAINER])
        self.assertEqual(pending["managed_files"], [DESKTOP_PATH])
        self.assertEqual(pending["data_paths_to_delete"], [])

        self.host.responses["destroy-container"] = {
            "removed": True,
            "already_absent": False,
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["containers_left"], [])
        self.assertEqual(pending["managed_files"], [DESKTOP_PATH])
        self.assertEqual(pending["data_paths_to_delete"], [])

        self.host.responses["remove-managed-file"] = {
            "removed": True,
            "already_absent": False,
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["containers"], [])
        self.assertEqual(saved["apps"], [])
        self.assertIn(
            {"path": DESKTOP_PATH}, self.host.calls_for("remove-managed-file")
        )
        self.assertIn(
            {"path": data_path}, self.host.calls_for("delete-data-path")
        )

    def _launcher_repair_state(self):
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
        return state

    def test_startup_resume_repair_launcher_unreadable_content_keeps_journal(self):
        for response in (
            HostBridgeError("invalid_path", "Le fichier .desktop est illisible."),
            {"content": None},
        ):
            with self.subTest(response=response):
                self.host.calls.clear()
                self.store.save(self._launcher_repair_state())
                self.host.responses["read-desktop-entry"] = response
                report = self.controller.startup()
                self.assertTrue(report.resumed_operation)
                saved = self.store.load().state
                pending = saved["pending_operation"]
                self.assertIsNotNone(pending)
                self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
                self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
                self.assertEqual(
                    saved["apps"][0]["repair_reason"],
                    REPAIR_LAUNCHER_PATH_CHANGED,
                )
                self.assertNotIn("write-desktop-entry", self.host.commands())

    def test_startup_resume_repair_launcher_invalid_run_script_keeps_journal(self):
        self.store.save(self._launcher_repair_state())
        self.host.run_script = "relatif/deblauncher-run"
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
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

    def test_startup_resume_repair_launcher_write_error_keeps_journal(self):
        self.store.save(self._launcher_repair_state())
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

    def test_startup_unresolved_repair_launcher_marks_reason_and_reports(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_OK,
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
        unresolved = report.unresolved_operation
        self.assertIsNotNone(unresolved)
        self.assertEqual(unresolved["type"], OP_REPAIR_LAUNCHER)
        self.assertIn("An interrupted operation is still pending", unresolved["message"])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)

    def test_startup_resume_update_marks_incomplete_when_installed_version_invalid(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            desktop_paths=[DESKTOP_PATH],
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
            "status": package_status(version="1.0 beta"),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")


if __name__ == "__main__":
    unittest.main()
