# Fichier réalisé avec une assistance IA.
"""Tests du contrôleur pour la désinstallation, la réparation et la suppression totale.

Couvre les sections N, O et P du cahier des charges. Les méthodes du
contrôleur lèvent encore NotImplementedError : ces tests échouent donc avec
cette erreur tant que les corps ne sont pas écrits.
"""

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
    TIMESTAMP_PREFIX,
    base_state,
    make_app,
    make_container,
)

from deblauncher.controller import (  # noqa: E402
    ControllerError,
    RemoveAllPlan,
    UninstallPlan,
)
from deblauncher.core.constants import (  # noqa: E402
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    PRIMARY_CONTAINER,
    REPAIR_CONTAINER_MISSING,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_MENU_MISSING,
    REPAIR_RECOVERED,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402
from deblauncher.core.state import default_state  # noqa: E402

DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
SECOND_DESKTOP_PATH = (
    "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp-second.desktop"
)
ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
SECOND_ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.svg"
DATA_PATH = "/home/user/.config/gimp"
SECOND_DATA_PATH = "/home/user/.cache/gimp"
ORIGINAL_DESKTOP = (
    "[Desktop Entry]\n"
    "Type=Application\n"
    "Name=GIMP\n"
    "TryExec=/old/run\n"
    "Exec=/old/run --container deblauncher --app-id gimp -- gimp %U\n"
    "Icon=/home/user/icon.png\n"
    "Categories=Graphics;\n"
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


def successful_uninstall_responses(host):
    host.responses["uninstall-package"] = {
        "remove": {"returncode": 0, "stdout": "", "stderr": ""},
        "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
        "clean": {"returncode": 0, "stdout": "", "stderr": ""},
    }


def successful_simulation(host, output="Remv gimp [2.10.36-2]\n"):
    host.responses["simulate-uninstall"] = {
        "simulate": {"returncode": 0, "stdout": output, "stderr": ""}
    }


def successful_destroy(payload):
    return {
        "name": payload["name"],
        "removed": True,
        "already_absent": False,
    }


class UninstallSectionNTest(ControllerTestBase):
    """Section N : préparation et exécution de la désinstallation."""

    def gimp_app(self, container=PRIMARY_CONTAINER, **overrides):
        values = {
            "app_id": "gimp",
            "package": "gimp",
            "version": "2.10.36-2",
            "container": container,
            "desktop_paths": [DESKTOP_PATH],
            "icon_paths": [ICON_PATH],
            "hints": ["gimp", "GIMP"],
        }
        values.update(overrides)
        return make_app(**values)

    def obsidian_app(self, container=PRIMARY_CONTAINER):
        return make_app(
            app_id="obsidian",
            package="obsidian",
            display_name="Obsidian",
            container=container,
            hints=["obsidian"],
        )

    def test_prepare_uninstall_running_app_does_not_start_stopped_container(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        started = {"done": False}

        def container_info(payload):
            return {
                "exists": True,
                "running": started["done"],
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        def start_container(payload):
            started["done"] = True
            return {"name": payload["name"], "running": True, "already_running": False}

        self.host.responses["container-info"] = container_info
        self.host.responses["start-container"] = start_container
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [
                {"pid": 42, "container": PRIMARY_CONTAINER, "app_id": "gimp"}
            ],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "app_running")
        self.assertEqual(self.host.calls_for("start-container"), [])
        self.assertEqual(self.host.calls_for("simulate-uninstall"), [])

    def test_prepare_uninstall_rejects_success_without_removal_lines(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_simulation(
            self.host, output="Reading package lists...\nInst gimp (1.0 amd64 [1 MB])\n"
        )
        self.host.responses["find-data-folders"] = {"folders": []}
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "simulation_failed")
        self.assertNotIn("uninstall-package", self.host.commands())

    def test_prepare_uninstall_find_data_folders_failure(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_simulation(self.host)
        self.host.responses["find-data-folders"] = HostBridgeError(
            "host_error", "Impossible de chercher les dossiers de données."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "host_error")
        self.assertEqual(len(self.store.load().state["apps"]), 1)

    def test_prepare_uninstall_reserved_names_and_clean_hints(self):
        apps = [
            self.gimp_app(),
            self.obsidian_app(),
        ]
        self.startup_with(base_state(apps=apps, containers=[make_container()]))
        successful_simulation(self.host)
        payloads = []

        def find_folders(payload):
            payloads.append(payload)
            return {
                "folders": [
                    {
                        "path": DATA_PATH,
                        "size_bytes": 100,
                        "mtime": 1,
                    }
                ]
            }

        self.host.responses["find-data-folders"] = find_folders
        plan = self.controller.prepare_uninstall("gimp")
        self.assertIsInstance(plan, UninstallPlan)
        self.assertEqual(
            plan.data_folders,
            [{"path": DATA_PATH, "size_bytes": 100, "mtime": 1}],
        )
        hints = payloads[0]["hints"]
        self.assertEqual(len(hints), len(set(hints)))
        self.assertIn("gimp", hints)
        self.assertIn("GIMP", hints)
        self.assertIn("obsidian", payloads[0]["reserved"])

    def test_prepare_uninstall_does_not_modify_state_or_delete_anything(self):
        state = base_state(apps=[self.gimp_app()], containers=[make_container()])
        self.startup_with(state)
        successful_simulation(self.host)
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 100, "mtime": 1}]
        }
        plan = self.controller.prepare_uninstall("gimp")
        self.assertIsInstance(plan, UninstallPlan)
        self.assertEqual(len(self.store.load().state["apps"]), 1)
        expected = state["apps"][0]
        self.assertEqual(self.store.load().state["apps"][0], expected)
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertNotIn("delete-data-path", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())

    def test_uninstall_app_unknown_app(self):
        self.startup_with(base_state())
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", [])
        self.assertEqual(context.exception.code, "app_not_found")
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertNotIn("check-app-running", self.host.commands())

    def test_uninstall_app_starts_stopped_container(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        started = {"done": False}

        def container_info(payload):
            return {
                "exists": True,
                "running": started["done"],
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        def start_container(payload):
            started["done"] = True
            return {"name": payload["name"], "running": True, "already_running": False}

        self.host.responses["container-info"] = container_info
        self.host.responses["start-container"] = start_container
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(
            self.host.calls_for("start-container"), [{"name": PRIMARY_CONTAINER}]
        )
        self.assertTrue(self.host.calls_for("uninstall-package"))

    def test_uninstall_app_package_already_absent(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.host.responses["package-status"] = {
            "returncode": 1,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "dpkg-query: no packages found matching gimp\n",
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_uninstall_app_autoremove_failure_is_reported(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 100, "stdout": "", "stderr": "E: autoremove\n"},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertTrue(result["errors"])
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_uninstall_app_clean_failure_keeps_installation_success(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 100, "stdout": "", "stderr": "E: clean\n"},
        }
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_uninstall_app_writes_journal_before_uninstall_package(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        seen = {}

        def uninstall_package(payload):
            seen.update(self.store.load().state["pending_operation"] or {})
            return {
                "remove": {"returncode": 0, "stdout": "", "stderr": ""},
                "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
                "clean": {"returncode": 0, "stdout": "", "stderr": ""},
            }

        self.host.responses["uninstall-package"] = uninstall_package
        result = self.controller.uninstall_app("gimp", [DATA_PATH])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(seen.get("type"), OP_UNINSTALL)
        self.assertEqual(seen.get("container_name"), PRIMARY_CONTAINER)
        self.assertEqual(seen.get("package_name"), "gimp")
        self.assertEqual(seen.get("data_paths_to_delete"), [DATA_PATH])

    def test_uninstall_app_removes_all_desktops_and_icons(self):
        app = self.gimp_app(
            desktop_paths=[DESKTOP_PATH, SECOND_DESKTOP_PATH],
            icon_paths=[ICON_PATH, SECOND_ICON_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["errors"], [])
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(
            removed,
            {DESKTOP_PATH, SECOND_DESKTOP_PATH, ICON_PATH, SECOND_ICON_PATH},
        )

    def test_uninstall_app_continues_after_file_removal_failure(self):
        app = self.gimp_app(
            desktop_paths=[DESKTOP_PATH, SECOND_DESKTOP_PATH],
            icon_paths=[ICON_PATH, SECOND_ICON_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        successful_uninstall_responses(self.host)

        def remove_file(payload):
            if payload["path"] == DESKTOP_PATH:
                raise HostBridgeError("invalid_path", "Suppression impossible.")
            return {"removed": True, "already_absent": False}

        self.host.responses["remove-managed-file"] = remove_file
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(len(result["errors"]), 1)
        attempted = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(
            attempted,
            {DESKTOP_PATH, SECOND_DESKTOP_PATH, ICON_PATH, SECOND_ICON_PATH},
        )
        self.assertEqual(self.store.load().state["apps"], [])

    def test_uninstall_app_deletes_multiple_data_paths(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [DATA_PATH, SECOND_DATA_PATH])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["remaining_data_paths"], [])
        self.assertEqual(
            self.host.calls_for("delete-data-path"),
            [{"path": DATA_PATH}, {"path": SECOND_DATA_PATH}],
        )

    def test_uninstall_app_keeps_only_failed_path_with_multiple_data_paths(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)

        def delete_data(payload):
            if payload["path"] == SECOND_DATA_PATH:
                raise HostBridgeError(
                    "delete_failed", "Impossible de supprimer le dossier."
                )
            return {"deleted": True, "already_absent": False}

        self.host.responses["delete-data-path"] = delete_data
        result = self.controller.uninstall_app("gimp", [DATA_PATH, SECOND_DATA_PATH])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["remaining_data_paths"], [SECOND_DATA_PATH])
        self.assertTrue(result["errors"])
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["data_paths_to_delete"], [SECOND_DATA_PATH])

    def test_uninstall_app_refuses_path_outside_xdg_without_deleting(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        self.host.responses["delete-data-path"] = HostBridgeError(
            "invalid_path", "Chemin de données hors des dossiers autorisés."
        )
        result = self.controller.uninstall_app("gimp", ["/etc/passwd"])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["remaining_data_paths"], ["/etc/passwd"])
        self.assertTrue(result["errors"])
        self.assertEqual(
            self.host.calls_for("delete-data-path"), [{"path": "/etc/passwd"}]
        )

    def test_uninstall_app_destroys_empty_secondary_container(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        self.startup_with(
            base_state(
                apps=[self.gimp_app(container="deblauncher-2")],
                containers=containers,
            )
        )
        successful_uninstall_responses(self.host)
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(
            self.host.calls_for("destroy-container"), [{"name": "deblauncher-2"}]
        )
        saved = self.store.load().state
        self.assertEqual([item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER])
        self.assertEqual(saved["apps"], [])

    def test_uninstall_app_destroy_failure_keeps_partial_journal(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        self.startup_with(
            base_state(
                apps=[self.gimp_app(container="deblauncher-2")],
                containers=containers,
            )
        )
        successful_uninstall_responses(self.host)
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)

    def test_uninstall_app_keeps_secondary_container_with_other_app(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        apps = [
            self.gimp_app(container="deblauncher-2"),
            self.obsidian_app(container="deblauncher-2"),
        ]
        self.startup_with(base_state(apps=apps, containers=containers))
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertNotIn("destroy-container", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )

    def test_uninstall_app_primary_does_not_destroy_and_keeps_other_app(self):
        gimp = self.gimp_app()
        obsidian = self.obsidian_app()
        obsidian["installed_at"] = "2026-12-16T08:00:00+00:00"
        obsidian["updated_at"] = "2026-12-16T08:00:00+00:00"
        apps = [gimp, obsidian]
        self.startup_with(base_state(apps=apps, containers=[make_container()]))
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(self.host.calls_for("arm-idle-timer"), [])
        saved = self.store.load().state
        self.assertEqual([app["id"] for app in saved["apps"]], ["obsidian"])
        self.assertEqual(
            saved["apps"][0]["installed_at"], "2026-12-16T08:00:00+00:00"
        )
        self.assertEqual(
            saved["apps"][0]["updated_at"], "2026-12-16T08:00:00+00:00"
        )

    def test_uninstall_app_primary_arms_timer_when_no_app_remains(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertNotIn("destroy-container", self.host.commands())
        armed = self.host.calls_for("arm-idle-timer")
        self.assertTrue(armed)
        self.assertEqual(armed[-1]["container"], PRIMARY_CONTAINER)

    def test_uninstall_app_success_clears_pending_operation(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])

    def test_uninstall_app_releases_operation_lock_after_success(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_uninstall_app_releases_operation_lock_after_failure(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 100, "stdout": "", "stderr": "E: remove failed\n"},
            "autoremove": None,
            "clean": None,
        }
        with self.assertRaises(ControllerError):
            self.controller.uninstall_app("gimp", [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())


class RepairLauncherSectionOTest(ControllerTestBase):
    """Section O : réparation des lanceurs dont le chemin a changé."""

    def repair_app(self, **overrides):
        values = {
            "app_id": "gimp",
            "package": "gimp",
            "version": "2.10.36-2",
            "status": STATUS_NEEDS_REPAIR,
            "reason": REPAIR_LAUNCHER_PATH_CHANGED,
            "desktop_paths": [DESKTOP_PATH],
        }
        values.update(overrides)
        return make_app(**values)

    def test_repair_launcher_invalid_app_id(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        for app_id in ("", "Bad Id", "../gimp"):
            with self.subTest(app_id=app_id):
                with self.assertRaises(ControllerError) as context:
                    self.controller.repair_launcher(app_id)
                self.assertEqual(context.exception.code, "invalid_argument")
        self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_without_desktop_paths(self):
        self.startup_with(
            base_state(
                apps=[self.repair_app(desktop_paths=[])],
                containers=[make_container()],
            )
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_not_supported")
        self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_rejects_every_other_reason(self):
        for reason in (
            REPAIR_CONTAINER_MISSING,
            REPAIR_MENU_MISSING,
            REPAIR_UPDATE_INCOMPLETE,
            REPAIR_RECOVERED,
        ):
            with self.subTest(reason=reason):
                app = self.repair_app(reason=reason)
                self.startup_with(
                    base_state(apps=[app], containers=[make_container()])
                )
                with self.assertRaises(ControllerError) as context:
                    self.controller.repair_launcher("gimp")
                self.assertEqual(context.exception.code, "repair_not_supported")
                self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_rejects_ok_app(self):
        self.startup_with(
            base_state(
                apps=[self.repair_app(status=STATUS_OK, reason="")],
                containers=[make_container()],
            )
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_not_supported")
        self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_works_with_stopped_container(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.responses["container-info"] = {
            "exists": True,
            "running": False,
            "has_label": True,
            "created": "2026-12-17T10:00:00Z",
            "size": None,
        }
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = lambda payload: {
            "path": payload["path"]
        }
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assertNotIn("start-container", self.host.commands())

    def test_repair_launcher_rejects_unmarked_desktop(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        unmarked = (
            "[Desktop Entry]\n"
            "Name=GIMP\n"
            "TryExec=/old/run\n"
            "Exec=/old/run -- gimp %U\n"
            "Icon=/home/user/icon.png\n"
        )
        self.host.responses["read-desktop-entry"] = {"content": unmarked}
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_failed")
        self.assertNotIn("write-desktop-entry", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)

    def test_repair_launcher_rejects_desktop_for_other_container(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        other_container = ORIGINAL_DESKTOP.replace(
            "X-DebLauncher-Container=deblauncher",
            "X-DebLauncher-Container=deblauncher-2",
        ).replace(
            "--container deblauncher", "--container deblauncher-2"
        )
        self.host.responses["read-desktop-entry"] = {"content": other_container}
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_failed")
        self.assertNotIn("write-desktop-entry", self.host.commands())

    def test_repair_launcher_invalid_stable_run_path(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.run_script = "relative/run"
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_failed")
        self.assertNotIn("write-desktop-entry", self.host.commands())

    def test_repair_launcher_writes_journal_before_first_desktop(self):
        app = self.repair_app(desktop_paths=[DESKTOP_PATH, SECOND_DESKTOP_PATH])
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = lambda payload: {
            "content": ORIGINAL_DESKTOP
        }
        seen = []
        write_index = {"value": 0}

        def write_desktop(payload):
            write_index["value"] += 1
            if write_index["value"] == 1:
                seen.append(self.store.load().state["pending_operation"] or {})
            return {"path": payload["path"]}

        self.host.responses["write-desktop-entry"] = write_desktop
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assertTrue(seen)
        self.assertEqual(seen[0].get("type"), OP_REPAIR_LAUNCHER)
        self.assertEqual(
            seen[0].get("target_paths"), [DESKTOP_PATH, SECOND_DESKTOP_PATH]
        )

    def test_repair_launcher_second_desktop_failure_keeps_journal(self):
        app = self.repair_app(desktop_paths=[DESKTOP_PATH, SECOND_DESKTOP_PATH])
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = lambda payload: {
            "content": ORIGINAL_DESKTOP
        }

        def write_desktop(payload):
            if payload["path"] == SECOND_DESKTOP_PATH:
                raise HostBridgeError(
                    "write_failed", "Impossible d'écrire le fichier .desktop."
                )
            return {"path": payload["path"]}

        self.host.responses["write-desktop-entry"] = write_desktop
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_failed")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
        self.assertEqual(
            pending["target_paths"], [DESKTOP_PATH, SECOND_DESKTOP_PATH]
        )

    def test_repair_launcher_only_changes_tryexec_exec_and_keeps_icon(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = lambda payload: {
            "path": payload["path"]
        }
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        written = self.host.calls_for("write-desktop-entry")[0]
        content = written["content"]
        self.assertIn("TryExec=" + RUN_SCRIPT, content)
        self.assertIn(
            "Exec=" + RUN_SCRIPT + " --container deblauncher --app-id gimp -- gimp %U",
            content,
        )
        self.assertIn("Icon=/home/user/icon.png", content)
        self.assertIn("Categories=Graphics;", content)
        self.assertIn("Name=GIMP", content)
        self.assertNotIn("/old/run", content)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertTrue(saved["apps"][0]["updated_at"].startswith(TIMESTAMP_PREFIX))
        self.assertIsNone(saved["pending_operation"])

    def test_repair_launcher_propagates_read_failure(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.responses["read-desktop-entry"] = HostBridgeError(
            "invalid_path", "Le fichier .desktop est introuvable."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "invalid_path")
        self.assertNotIn("write-desktop-entry", self.host.commands())
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_repair_launcher_releases_operation_lock_after_success(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = lambda payload: {
            "path": payload["path"]
        }
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_repair_launcher_releases_operation_lock_after_failure(self):
        self.startup_with(
            base_state(apps=[self.repair_app()], containers=[make_container()])
        )
        self.host.responses["read-desktop-entry"] = HostBridgeError(
            "invalid_path", "Le fichier .desktop est introuvable."
        )
        with self.assertRaises(ControllerError):
            self.controller.repair_launcher("gimp")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_repair_launcher_readonly_state(self):
        raw = default_state()
        raw["schema_version"] = 99
        raw["apps"] = [self.repair_app()]
        raw["containers"] = [make_container()]
        with open(self.store.state_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        self.controller.startup()
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "readonly_state")
        self.assertEqual(self.host.calls, [])


class RemoveAllSectionPTest(ControllerTestBase):
    """Section P : préparation et exécution de la suppression totale."""

    def apps_and_containers(self):
        apps = [
            make_app(
                app_id="gimp",
                package="gimp",
                desktop_paths=[DESKTOP_PATH],
                icon_paths=[ICON_PATH],
                hints=["gimp"],
            ),
            make_app(
                app_id="obsidian",
                package="obsidian",
                container="deblauncher-2",
                hints=["obsidian"],
            ),
        ]
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        return base_state(apps=apps, containers=containers)

    def orphan_container(self, name="deblauncher-3"):
        return {
            "name": name,
            "running": False,
            "created": "2026-12-17T10:00:00Z",
            "size": "480 MB",
        }

    def test_prepare_remove_all_refuses_secondary_running_app(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["check-app-running"] = lambda payload: {
            "running": payload.get("app_id") == "obsidian",
            "references": (
                [
                    {
                        "pid": 43,
                        "container": "deblauncher-2",
                        "app_id": "obsidian",
                    }
                ]
                if payload.get("app_id") == "obsidian"
                else []
            ),
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_prepare_remove_all_reports_first_running_app_in_order(self):
        self.startup_with(self.apps_and_containers())
        checked = []

        def check_running(payload):
            checked.append(payload.get("app_id"))
            return {
                "running": True,
                "references": [
                    {
                        "pid": 42,
                        "container": PRIMARY_CONTAINER,
                        "app_id": payload.get("app_id"),
                    }
                ],
            }

        self.host.responses["check-app-running"] = check_running
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertEqual(checked, ["gimp"])

    def test_prepare_remove_all_includes_labeled_orphans(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["list-labeled-containers"] = {
            "containers": [self.orphan_container()]
        }
        self.host.responses["find-data-folders"] = {"folders": []}
        plan = self.controller.prepare_remove_all()
        self.assertIsInstance(plan, RemoveAllPlan)
        self.assertEqual(
            [item["name"] for item in plan.untracked_containers],
            ["deblauncher-3"],
        )
        self.assertEqual(
            [item["name"] for item in plan.containers],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )

    def test_prepare_remove_all_list_containers_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["list-labeled-containers"] = HostBridgeError(
            "podman_failed", "Impossible de lister les conteneurs."
        )
        with self.assertRaises(ControllerError):
            self.controller.prepare_remove_all()
        self.assertNotIn("destroy-container", self.host.commands())

    def test_prepare_remove_all_deduplicates_multiple_data_folders(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = {
            "folders": [
                {"path": DATA_PATH, "size_bytes": 10, "mtime": 1},
                {"path": DATA_PATH, "size_bytes": 10, "mtime": 1},
                {"path": SECOND_DATA_PATH, "size_bytes": 20, "mtime": 2},
            ]
        }
        plan = self.controller.prepare_remove_all()
        self.assertEqual(len(plan.data_folders), 2)
        self.assertEqual(
            [item["path"] for item in plan.data_folders],
            [DATA_PATH, SECOND_DATA_PATH],
        )

    def test_prepare_remove_all_empty_state(self):
        self.startup_with(base_state())
        self.host.responses["list-labeled-containers"] = {"containers": []}
        self.host.responses["find-data-folders"] = {"folders": []}
        plan = self.controller.prepare_remove_all()
        self.assertIsInstance(plan, RemoveAllPlan)
        self.assertEqual(plan.apps, [])
        self.assertEqual(plan.containers, [])
        self.assertEqual(plan.untracked_containers, [])
        self.assertEqual(plan.data_folders, [])

    def test_prepare_remove_all_does_not_modify_state_or_host(self):
        state = self.apps_and_containers()
        self.startup_with(state)
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 10, "mtime": 1}]
        }
        plan = self.controller.prepare_remove_all()
        self.assertIsInstance(plan, RemoveAllPlan)
        saved = self.store.load().state
        self.assertEqual(saved["apps"], state["apps"])
        self.assertEqual(saved["containers"], state["containers"])
        self.assertIsNone(saved["pending_operation"])
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("delete-data-path", self.host.commands())

    def test_remove_all_rejects_non_boolean_confirmation(self):
        self.startup_with(self.apps_and_containers())
        for confirmed in (1, "oui", None):
            with self.subTest(confirmed=confirmed):
                with self.assertRaises(ControllerError) as context:
                    self.controller.remove_all([], confirmed=confirmed)
                self.assertEqual(context.exception.code, "confirmation_required")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_remove_all_writes_journal_before_first_destroy(self):
        self.startup_with(self.apps_and_containers())
        seen = {}

        def destroy_container(payload):
            if not seen:
                seen.update(self.store.load().state["pending_operation"] or {})
            return {
                "name": payload["name"],
                "removed": True,
                "already_absent": False,
            }

        self.host.responses["destroy-container"] = destroy_container
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertEqual(seen.get("type"), OP_REMOVE_ALL)
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_remove_all_readonly_state(self):
        raw = default_state()
        raw["schema_version"] = 99
        raw["apps"] = self.apps_and_containers()["apps"]
        raw["containers"] = self.apps_and_containers()["containers"]
        with open(self.store.state_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        self.controller.startup()
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "readonly_state")
        self.assertEqual(self.host.calls, [])

    def test_remove_all_continues_after_untracked_orphan_destroy_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["list-labeled-containers"] = {
            "containers": [self.orphan_container()]
        }

        def destroy_container(payload):
            if payload["name"] == "deblauncher-3":
                raise HostBridgeError(
                    "destroy_failed", "Impossible de supprimer le conteneur."
                )
            return {
                "name": payload["name"],
                "removed": True,
                "already_absent": False,
            }

        self.host.responses["destroy-container"] = destroy_container
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertIn("deblauncher-3", result["containers_left"])
        self.assertTrue(result["errors"])
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertIn("deblauncher-3", pending["containers_left"])
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertIn("deblauncher-3", destroyed)
        self.assertIn(PRIMARY_CONTAINER, destroyed)
        self.assertIn("deblauncher-2", destroyed)
        self.assertNotIn(PRIMARY_CONTAINER, result["containers_left"])
        self.assertNotIn("deblauncher-2", result["containers_left"])

    def test_remove_all_keeps_primary_container_on_destroy_failure(self):
        self.startup_with(self.apps_and_containers())

        def destroy_container(payload):
            if payload["name"] == PRIMARY_CONTAINER:
                raise HostBridgeError(
                    "destroy_failed", "Impossible de supprimer le conteneur."
                )
            return {
                "name": payload["name"],
                "removed": True,
                "already_absent": False,
            }

        self.host.responses["destroy-container"] = destroy_container
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertIn(PRIMARY_CONTAINER, result["containers_left"])
        saved = self.store.load().state
        self.assertIn(
            PRIMARY_CONTAINER,
            [item["name"] for item in saved["containers"]],
        )

    def test_remove_all_continues_after_desktop_removal_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = successful_destroy

        def remove_file(payload):
            if payload["path"] == DESKTOP_PATH:
                raise HostBridgeError("invalid_path", "Suppression impossible.")
            return {"removed": True, "already_absent": False}

        self.host.responses["remove-managed-file"] = remove_file
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertIn(DESKTOP_PATH, removed)
        self.assertIn(ICON_PATH, removed)
        self.assertEqual(result["containers_left"], [])
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})

    def test_remove_all_continues_after_icon_removal_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = successful_destroy

        def remove_file(payload):
            if payload["path"] == ICON_PATH:
                raise HostBridgeError("invalid_path", "Suppression impossible.")
            return {"removed": True, "already_absent": False}

        self.host.responses["remove-managed-file"] = remove_file
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertIn(ICON_PATH, removed)
        self.assertIn(DESKTOP_PATH, removed)
        self.assertEqual(result["containers_left"], [])
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})

    def test_remove_all_lists_all_remaining_data_paths_on_cleanup_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = successful_destroy
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.remove_all(
            [DATA_PATH, SECOND_DATA_PATH], confirmed=True
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["data_paths_left"], [DATA_PATH, SECOND_DATA_PATH])
        self.assertTrue(result["errors"])
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["data_paths_to_delete"], [DATA_PATH, SECOND_DATA_PATH])

    def test_prepare_remove_all_find_data_folders_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = HostBridgeError(
            "host_error", "Impossible de chercher les dossiers."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "host_error")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("delete-data-path", self.host.commands())

    def test_remove_all_removes_leftover_managed_desktops_without_apps(self):
        leftover = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.old.desktop"
        self.startup_with(base_state())
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                {
                    "path": leftover,
                    "container": PRIMARY_CONTAINER,
                    "package": "old",
                    "version": "1.0",
                    "name": "Old",
                    "try_exec": RUN_SCRIPT,
                    "exec": RUN_SCRIPT + " --container deblauncher --app-id old -- old",
                }
            ]
        }
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertIn(leftover, removed)
        self.assertEqual(self.store.load().state["apps"], [])

    def test_remove_all_removes_all_icons_and_desktops(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            desktop_paths=[DESKTOP_PATH, SECOND_DESKTOP_PATH],
            icon_paths=[ICON_PATH, SECOND_ICON_PATH],
            hints=["gimp"],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertTrue(
            {
                DESKTOP_PATH,
                SECOND_DESKTOP_PATH,
                ICON_PATH,
                SECOND_ICON_PATH,
            }
            <= removed
        )

    def test_remove_all_success_clears_state_and_preserves_settings(self):
        state = self.apps_and_containers()
        state["settings"]["container_idle_stop_seconds"] = 60
        state["settings"]["deb_association_enabled"] = True
        self.startup_with(state)
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([DATA_PATH], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertEqual(result["containers_left"], [])
        self.assertEqual(result["data_paths_left"], [])
        self.assertEqual(result["errors"], [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["settings"]["container_idle_stop_seconds"], 60)
        self.assertTrue(saved["settings"]["deb_association_enabled"])

    def test_remove_all_partial_result_shape(self):
        self.startup_with(self.apps_and_containers())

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
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.remove_all([DATA_PATH], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["containers_left"], ["deblauncher-2"])
        self.assertEqual(result["data_paths_left"], [DATA_PATH])
        self.assertTrue(result["errors"])
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        self.assertEqual(pending["data_paths_to_delete"], [DATA_PATH])

    def test_remove_all_treats_already_absent_container_as_success(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": False,
            "already_absent": True,
        }
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertEqual(result["containers_left"], [])
        self.assertEqual(result["errors"], [])

    def test_remove_all_destroys_each_container_only_once(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["list-labeled-containers"] = {
            "containers": [self.orphan_container(PRIMARY_CONTAINER)]
        }
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        names = [
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        ]
        self.assertEqual(sorted(names), sorted([PRIMARY_CONTAINER, "deblauncher-2"]))
        self.assertEqual(len(names), len(set(names)))

    def test_remove_all_releases_operation_lock_after_success(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_remove_all_releases_operation_lock_after_failure(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_remove_all_releases_operation_lock_after_refusal(self):
        self.startup_with(self.apps_and_containers())
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=False)
        self.assertEqual(context.exception.code, "confirmation_required")
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())


if __name__ == "__main__":
    unittest.main()
