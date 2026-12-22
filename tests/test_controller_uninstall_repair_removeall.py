# Fichier réalisé avec une assistance IA.
"""Tests du contrôleur pour la désinstallation, la réparation et la suppression totale.

Couvre les sections N et O du cahier des charges, avec le faux hôte de
test et sans dépendance à GTK.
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
    FakePrompts,
    RUN_SCRIPT,
    TIMESTAMP_PREFIX,
    base_state,
    configure_install_responses,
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

    def test_prepare_uninstall_passes_before_and_new_folder_is_accepted(self):
        before = ["/home/user/.config/existant"]
        new_path = "/home/user/.config/gimp-nouveau"
        apps = [self.gimp_app(data_folders_before=before)]
        self.startup_with(base_state(apps=apps, containers=[make_container()]))
        successful_simulation(self.host)
        successful_uninstall_responses(self.host)
        payloads = []

        def find_folders(payload):
            payloads.append(payload)
            return {
                "folders": [
                    {
                        "path": new_path,
                        "size_bytes": 10,
                        "mtime": 1,
                        "match": "new",
                    }
                ]
            }

        self.host.responses["find-data-folders"] = find_folders
        plan = self.controller.prepare_uninstall("gimp")
        self.assertEqual(payloads[0]["before"], before)
        self.assertEqual(plan.data_folders[0]["match"], "new")
        result = self.controller.uninstall_app("gimp", [new_path])
        self.assertEqual(result["status"], "uninstalled")
        self.assertGreaterEqual(len(payloads), 2)
        self.assertEqual(payloads[1]["before"], before)
        self.assertEqual(
            self.host.calls_for("delete-data-path"), [{"path": new_path}]
        )

    def test_uninstall_refuses_path_not_offered_with_before(self):
        before = ["/home/user/.config/existant"]
        apps = [self.gimp_app(data_folders_before=before)]
        self.startup_with(base_state(apps=apps, containers=[make_container()]))
        successful_uninstall_responses(self.host)
        self.host.responses["find-data-folders"] = {
            "folders": [
                {
                    "path": DATA_PATH,
                    "size_bytes": 10,
                    "mtime": 1,
                    "match": "new",
                }
            ]
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app(
                "gimp", ["/home/user/.config/non-propose"]
            )
        self.assertEqual(context.exception.code, "data_path_not_allowed")
        self.assertEqual(
            self.host.calls_for("find-data-folders")[0]["before"], before
        )
        self.assertNotIn("delete-data-path", self.host.commands())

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
        self.host.responses["uninstall-package"] = {
            "remove": {
                "returncode": 0,
                "stdout": "Package 'gimp' is not installed, so not removed\n",
                "stderr": "",
            },
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertNotIn("package-status", self.host.commands())
        self.assertEqual(
            self.host.calls_for("uninstall-package"),
            [{"container": PRIMARY_CONTAINER, "package": "gimp"}],
        )
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(removed, {DESKTOP_PATH, ICON_PATH})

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
        self.allow_data_folders(DATA_PATH)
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
        self.assertEqual(result["status"], "partial")
        self.assertEqual(len(result["errors"]), 1)
        attempted = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(
            attempted,
            {DESKTOP_PATH, SECOND_DESKTOP_PATH, ICON_PATH, SECOND_ICON_PATH},
        )
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(pending["managed_files"], [DESKTOP_PATH])
        self.host.responses.pop("remove-managed-file")
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertIn(
            {"path": DESKTOP_PATH},
            self.host.calls_for("remove-managed-file"),
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])

    def test_startup_resume_uninstall_retries_failed_managed_files(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UNINSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            data_paths_to_delete=[],
            managed_files=[DESKTOP_PATH, ICON_PATH],
        )
        self.store.save(state)
        successful_uninstall_responses(self.host)

        def remove_file(payload):
            if payload["path"] == ICON_PATH:
                raise HostBridgeError("invalid_path", "Suppression impossible.")
            return {"removed": True, "already_absent": False}

        self.host.responses["remove-managed-file"] = remove_file
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(pending["managed_files"], [ICON_PATH])
        self.host.responses.pop("remove-managed-file")
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertIn(
            {"path": ICON_PATH},
            self.host.calls_for("remove-managed-file"),
        )
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_startup_resume_uninstall_clears_pending_when_package_already_absent(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_UNINSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            data_paths_to_delete=[],
            managed_files=[DESKTOP_PATH, ICON_PATH],
        )
        self.store.save(state)
        self.host.responses["uninstall-package"] = {
            "remove": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Unable to locate package gimp\n",
            },
            "autoremove": None,
            "clean": None,
        }
        self.host.responses["package-status"] = {
            "returncode": 1,
            "installed": False,
            "status": "",
            "version": "",
            "architecture": "",
            "stderr": "dpkg-query: no packages found matching gimp\n",
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertIsNone(report.unresolved_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertIn(
            {"path": DESKTOP_PATH}, self.host.calls_for("remove-managed-file")
        )
        self.assertIn(
            {"path": ICON_PATH}, self.host.calls_for("remove-managed-file")
        )

    def test_uninstall_app_deletes_multiple_data_paths(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.allow_data_folders(DATA_PATH, SECOND_DATA_PATH)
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
        self.allow_data_folders(DATA_PATH, SECOND_DATA_PATH)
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

    def test_uninstall_app_refuses_data_path_not_proposed_by_host(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_simulation(self.host)
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 100, "mtime": 1}]
        }
        plan = self.controller.prepare_uninstall("gimp")
        self.assertEqual([item["path"] for item in plan.data_folders], [DATA_PATH])
        successful_uninstall_responses(self.host)
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 100, "mtime": 1}]
        }
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", [SECOND_DATA_PATH])
        self.assertEqual(context.exception.code, "data_path_not_allowed")
        self.assertEqual(self.host.calls_for("uninstall-package"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        self.assertEqual(self.host.calls_for("start-container"), [])
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 1)
        self.assertIsNone(saved["pending_operation"])

    def test_uninstall_app_refuses_when_app_changed_after_preparation(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_simulation(self.host)
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 100, "mtime": 1}]
        }
        self.controller.prepare_uninstall("gimp")
        self.controller.state["apps"][0]["version"] = "2.10.37-1"
        self.store.save(self.controller.state)
        successful_uninstall_responses(self.host)
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", [DATA_PATH])
        self.assertEqual(context.exception.code, "state_changed")
        self.assertEqual(self.host.calls_for("uninstall-package"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "2.10.37-1")
        self.assertIsNone(saved["pending_operation"])

    def test_uninstall_app_refuses_path_outside_xdg_without_deleting(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", ["/etc/passwd"])
        self.assertEqual(context.exception.code, "data_path_not_allowed")
        self.assertEqual(self.host.calls_for("uninstall-package"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 1)
        self.assertIsNone(saved["pending_operation"])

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

    def test_uninstall_app_keeps_secondary_container_with_active_reference(self):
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

        def check_running(payload):
            if payload.get("container") == "deblauncher-2" and not payload.get("app_id"):
                return {
                    "running": True,
                    "references": [
                        {
                            "pid": 99,
                            "container": "deblauncher-2",
                            "app_id": "leftover",
                        }
                    ],
                }
            return {"running": False, "references": []}

        self.host.responses["check-app-running"] = check_running
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "partial")
        self.assertTrue(
            any("deblauncher-2" in error for error in result["errors"])
        )
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        saved = self.store.load().state
        self.assertIn(
            "deblauncher-2", [item["name"] for item in saved["containers"]]
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])

    def test_startup_resume_uninstall_keeps_secondary_container_with_active_reference(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        state = base_state(containers=containers)
        state["pending_operation"] = pending_operation(
            OP_UNINSTALL,
            container_name="deblauncher-2",
            package_name="gimp",
            data_paths_to_delete=[],
            managed_files=[],
            containers_left=["deblauncher-2"],
        )
        self.store.save(state)
        successful_uninstall_responses(self.host)
        self.host.responses["destroy-container"] = successful_destroy
        self.host.responses["check-app-running"] = lambda payload: {
            "running": payload.get("container") == "deblauncher-2",
            "references": (
                [
                    {
                        "pid": 99,
                        "container": "deblauncher-2",
                        "app_id": "leftover",
                    }
                ]
                if payload.get("container") == "deblauncher-2"
                else []
            ),
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        saved = self.store.load().state
        self.assertIn(
            "deblauncher-2", [item["name"] for item in saved["containers"]]
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])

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
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        self.assertIn(
            "deblauncher-2", [item["name"] for item in saved["containers"]]
        )
        self.host.responses["destroy-container"] = successful_destroy
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(
            [item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER]
        )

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
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )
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

    def test_prepare_uninstall_arms_idle_timer_for_used_container(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_simulation(self.host)
        self.host.responses["find-data-folders"] = {"folders": []}
        plan = self.controller.prepare_uninstall("gimp")
        self.assertEqual(plan.container, PRIMARY_CONTAINER)
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )

    def test_uninstall_secondary_keeps_container_when_check_app_running_fails(self):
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

        def check_running(payload):
            if "app_id" in payload:
                return {"running": False, "references": []}
            raise HostBridgeError("host_error", "panne")

        self.host.responses["check-app-running"] = check_running
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        self.assertEqual(
            result["warnings"],
            [
                "The automatic stop of container deblauncher-2 could not be scheduled."
            ],
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        self.assertEqual(saved["apps"], [])

    def test_uninstall_app_secondary_destroyed_is_not_armed(self):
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
        self.assertEqual(self.host.calls_for("arm-idle-timer"), [])

    def test_uninstall_app_timer_error_goes_to_warnings_without_failing(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        successful_uninstall_responses(self.host)
        self.host.responses["arm-idle-timer"] = HostBridgeError(
            "timer_failed", "Impossible d'armer la minuterie."
        )
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(
            result["warnings"],
            [
                "The automatic stop of container deblauncher could not be scheduled."
            ],
        )
        self.assertEqual(result["errors"], [])

    def test_new_install_resumes_uninstall_before_starting(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.allow_data_folders(DATA_PATH)
        successful_uninstall_responses(self.host)
        attempts = {"delete": 0}

        def delete_path(payload):
            attempts["delete"] += 1
            if attempts["delete"] == 1:
                raise HostBridgeError(
                    "delete_failed", "Impossible de supprimer le dossier de données."
                )
            return {"deleted": True, "already_absent": False}

        self.host.responses["delete-data-path"] = delete_path
        result = self.controller.uninstall_app("gimp", [DATA_PATH])
        self.assertEqual(result["remaining_data_paths"], [DATA_PATH])
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(pending["step"], "cleanup")
        self.host.calls.clear()
        configure_install_responses(self.host)
        installed = self.controller.install_deb(
            self.make_source(), FakePrompts()
        )
        self.assertEqual(installed["status"], "installed")
        commands = self.host.commands()
        self.assertIn("delete-data-path", commands)
        self.assertIn("read-deb-metadata", commands)
        self.assertLess(
            commands.index("delete-data-path"),
            commands.index("read-deb-metadata"),
        )
        self.assertEqual(attempts["delete"], 2)
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_new_install_is_refused_when_uninstall_journal_cannot_be_cleared(self):
        self.startup_with(
            base_state(apps=[self.gimp_app()], containers=[make_container()])
        )
        self.allow_data_folders(DATA_PATH)
        successful_uninstall_responses(self.host)
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        self.controller.uninstall_app("gimp", [DATA_PATH])
        before = self.store.load().state["pending_operation"]
        self.assertIsNotNone(before)
        self.assertEqual(before["type"], OP_UNINSTALL)
        self.assertEqual(before["data_paths_to_delete"], [DATA_PATH])
        self.host.calls.clear()
        configure_install_responses(self.host)
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "operation_pending")
        self.assertIn("data folders", context.exception.detail)
        self.assertIn(DATA_PATH, context.exception.detail)
        self.assertIn("delete-data-path", self.host.commands())
        self.assertNotIn("read-deb-metadata", self.host.commands())
        after = self.store.load().state["pending_operation"]
        self.assertIsNotNone(after)
        self.assertEqual(after["type"], OP_UNINSTALL)
        self.assertEqual(after["step"], "cleanup")
        self.assertEqual(after["data_paths_to_delete"], [DATA_PATH])
        self.assertEqual(after["package_name"], before["package_name"])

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
        self.assertEqual(context.exception.code, "write_failed")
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


if __name__ == "__main__":
    unittest.main()
