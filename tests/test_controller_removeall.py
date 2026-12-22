# Fichier réalisé avec une assistance IA.
"""Tests du contrôleur pour la suppression totale des applications.

Couvre la section P du cahier des charges, avec le faux hôte de test et
sans dépendance à GTK.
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
    base_state,
    make_app,
    make_container,
)
from test_controller_uninstall_repair_removeall import (  # noqa: E402
    DATA_PATH,
    DESKTOP_PATH,
    ICON_PATH,
    SECOND_DATA_PATH,
    SECOND_DESKTOP_PATH,
    SECOND_ICON_PATH,
    successful_destroy,
)

from deblauncher.controller import (  # noqa: E402
    ControllerError,
    RemoveAllPlan,
)
from deblauncher.core.constants import (  # noqa: E402
    OP_REMOVE_ALL,
    PRIMARY_CONTAINER,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402
from deblauncher.core.state import default_state  # noqa: E402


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
            "running": payload.get("container") == "deblauncher-2",
            "references": (
                [
                    {
                        "pid": 43,
                        "container": "deblauncher-2",
                        "app_id": "obsidian",
                    }
                ]
                if payload.get("container") == "deblauncher-2"
                else []
            ),
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertIn("obsidian", str(context.exception))
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_prepare_remove_all_reports_first_running_app_in_order(self):
        self.startup_with(self.apps_and_containers())
        checked = []

        def check_running(payload):
            checked.append(payload.get("container"))
            return {
                "running": True,
                "references": [
                    {
                        "pid": 42,
                        "container": payload.get("container"),
                        "app_id": "gimp",
                    }
                ],
            }

        self.host.responses["check-app-running"] = check_running
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertEqual(checked, [PRIMARY_CONTAINER])
        self.assertIn("gimp", context.exception.detail)

    def test_prepare_remove_all_refuses_running_app_in_untracked_container(self):
        state = self.apps_and_containers()
        self.startup_with(state)
        self.host.responses["list-labeled-containers"] = {
            "containers": [self.orphan_container()]
        }

        def check_running(payload):
            if payload.get("container") == "deblauncher-3":
                return {
                    "running": True,
                    "references": [
                        {
                            "pid": 77,
                            "container": "deblauncher-3",
                            "app_id": "oldapp",
                        }
                    ],
                }
            return {"running": False, "references": []}

        self.host.responses["check-app-running"] = check_running
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertIn("oldapp", str(context.exception))
        self.assertIn("oldapp", context.exception.detail)
        self.assertNotIn("destroy-container", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"], state["apps"])
        self.assertEqual(saved["containers"], state["containers"])
        self.assertIsNone(saved["pending_operation"])

    def test_remove_all_refuses_when_app_starts_after_preparation(self):
        state = self.apps_and_containers()
        self.startup_with(state)
        self.host.responses["find-data-folders"] = {"folders": []}
        self.controller.prepare_remove_all()
        self.host.responses["check-app-running"] = lambda payload: {
            "running": payload.get("container") == PRIMARY_CONTAINER,
            "references": (
                [
                    {
                        "pid": 88,
                        "container": PRIMARY_CONTAINER,
                        "app_id": "gimp",
                    }
                ]
                if payload.get("container") == PRIMARY_CONTAINER
                else []
            ),
        }
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "app_running")
        self.assertIn("gimp", str(context.exception))
        self.assertIn("gimp", context.exception.detail)
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("delete-data-path", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"], state["apps"])
        self.assertEqual(saved["containers"], state["containers"])
        self.assertIsNone(saved["pending_operation"])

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

    def test_remove_all_refuses_data_path_not_proposed_by_host(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 10, "mtime": 1}]
        }
        self.controller.prepare_remove_all()
        self.host.responses["find-data-folders"] = {
            "folders": [{"path": DATA_PATH, "size_bytes": 10, "mtime": 1}]
        }
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([SECOND_DATA_PATH], confirmed=True)
        self.assertEqual(context.exception.code, "data_path_not_allowed")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 2)
        self.assertEqual(len(saved["containers"]), 2)
        self.assertIsNone(saved["pending_operation"])

    def test_remove_all_refuses_when_apps_changed_after_preparation(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = {"folders": []}
        self.controller.prepare_remove_all()
        self.controller.state["apps"][0]["version"] = "2.10.37-1"
        self.store.save(self.controller.state)
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "state_changed")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "2.10.37-1")
        self.assertIsNone(saved["pending_operation"])

    def test_remove_all_refuses_when_containers_changed_after_preparation(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = {"folders": []}
        self.controller.prepare_remove_all()
        self.controller.state["containers"].append(
            make_container("deblauncher-4", False, 3)
        )
        self.store.save(self.controller.state)
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "state_changed")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        saved = self.store.load().state
        self.assertEqual(len(saved["containers"]), 3)
        self.assertIsNone(saved["pending_operation"])

    def test_remove_all_refuses_when_untracked_container_changes_after_preparation(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["find-data-folders"] = {"folders": []}
        self.controller.prepare_remove_all()
        self.host.responses["list-labeled-containers"] = {
            "containers": [self.orphan_container()]
        }
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "state_changed")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        self.assertEqual(self.host.calls_for("remove-managed-file"), [])
        self.assertEqual(self.host.calls_for("delete-data-path"), [])
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 2)
        self.assertEqual(len(saved["containers"]), 2)
        self.assertIsNone(saved["pending_operation"])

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

    def test_remove_all_reports_message_when_destroy_returns_not_removed_after_error(self):
        self.startup_with(self.apps_and_containers())

        def destroy_container(payload):
            if payload["name"] == PRIMARY_CONTAINER:
                raise HostBridgeError("destroy_failed", "Erreur sur le premier.")
            return {
                "name": payload["name"],
                "removed": False,
                "already_absent": False,
            }

        self.host.responses["destroy-container"] = destroy_container
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            result["containers_left"], [PRIMARY_CONTAINER, "deblauncher-2"]
        )
        self.assertEqual(
            result["errors"],
            [
                "deblauncher: The container could not be removed.",
                "The container deblauncher-2 was not removed.",
            ],
        )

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
        self.assertEqual(result["managed_files_left"], [DESKTOP_PATH])
        self.assertEqual(result["containers_left"], [])
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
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
        self.assertEqual(saved["containers"], [])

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
        self.assertEqual(result["managed_files_left"], [ICON_PATH])
        self.assertEqual(result["containers_left"], [])
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["managed_files"], [ICON_PATH])
        self.host.responses.pop("remove-managed-file")
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertIn(
            {"path": ICON_PATH},
            self.host.calls_for("remove-managed-file"),
        )
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])
        self.assertEqual(saved["containers"], [])

    def test_remove_all_lists_all_remaining_data_paths_on_cleanup_failure(self):
        self.startup_with(self.apps_and_containers())
        self.allow_data_folders(DATA_PATH, SECOND_DATA_PATH)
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

    def test_remove_all_passes_none_before(self):
        state = self.apps_and_containers()
        state["apps"][0]["data_folders_before"] = ["/home/user/.config/avant"]
        self.startup_with(state)
        self.host.responses["find-data-folders"] = {"folders": []}
        self.host.responses["destroy-container"] = successful_destroy
        self.controller.prepare_remove_all()
        payloads = self.host.calls_for("find-data-folders")
        self.assertTrue(payloads)
        self.assertTrue(all(payload.get("before") is None for payload in payloads))
        self.controller.remove_all([], confirmed=True)
        payloads = self.host.calls_for("find-data-folders")
        self.assertTrue(all(payload.get("before") is None for payload in payloads))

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
        self.allow_data_folders(DATA_PATH)
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([DATA_PATH], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertEqual(result["containers_left"], [])
        self.assertEqual(result["managed_files_left"], [])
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
        self.allow_data_folders(DATA_PATH)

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

    def test_remove_all_arms_timer_only_for_remaining_container(self):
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
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )

    def test_remove_all_success_does_not_arm_timer(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["destroy-container"] = successful_destroy
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertEqual(result["warnings"], [])
        self.assertEqual(self.host.calls_for("arm-idle-timer"), [])

    def test_remove_all_timer_error_goes_to_warnings_without_changing_errors(self):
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
        self.host.responses["arm-idle-timer"] = HostBridgeError(
            "timer_failed", "Impossible d'armer la minuterie."
        )
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(
            result["errors"],
            ["deblauncher-2: The container could not be removed."],
        )
        self.assertEqual(
            result["warnings"],
            [
                "The automatic stop of container deblauncher-2 could not be scheduled."
            ],
        )

    def test_remove_all_resumes_data_paths_and_managed_files_from_partial_uninstall(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            desktop_paths=[DESKTOP_PATH],
            icon_paths=[ICON_PATH],
        )
        self.startup_with(
            base_state(apps=[app], containers=[make_container()])
        )
        self.allow_data_folders(DATA_PATH)
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.host.responses["remove-managed-file"] = HostBridgeError(
            "remove_failed", "Impossible de supprimer le lanceur."
        )
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.uninstall_app("gimp", [DATA_PATH])
        self.assertEqual(result["remaining_data_paths"], [DATA_PATH])
        pending = self.store.load().state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["data_paths_to_delete"], [DATA_PATH])
        self.assertEqual(pending["managed_files"], [DESKTOP_PATH, ICON_PATH])
        self.host.calls.clear()
        self.host.responses.pop("remove-managed-file")
        self.host.responses.pop("delete-data-path")
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(
            self.host.calls_for("delete-data-path"), [{"path": DATA_PATH}]
        )
        removed = [
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        ]
        self.assertEqual(removed, [DESKTOP_PATH, ICON_PATH])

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
