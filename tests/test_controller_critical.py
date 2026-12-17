# Fichier réalisé avec une assistance IA.
"""Tests critiques du contrôleur de DebLauncher.

Ces tests couvrent les cas des diagrammes : reprise après interruption,
verrou d'opération, conflits de conteneurs, annulation et retour arrière,
données et entrées de menu. Ils s'appuient sur le faux hôte de test, sans
dépendance à GTK.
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

from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    DEBIAN_IMAGE,
    OP_INSTALL,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock, add_reference  # noqa: E402
from deblauncher.core.state import default_state  # noqa: E402

DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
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
    pending = {"type": operation_type, "step": "test", "started_at": "2026-12-17T11:55:00+00:00"}
    pending.update(fields)
    return pending


class StartupCriticalTest(ControllerTestBase):
    def test_startup_does_not_prompt_association_twice(self):
        state = base_state()
        state["settings"]["deb_association_prompted"] = True
        self.startup_with(state)
        report = self.controller.startup()
        self.assertFalse(report.show_association_prompt)

    def test_startup_restores_valid_backup(self):
        backup = default_state()
        backup["settings"]["container_idle_stop_seconds"] = 60
        with open(self.store.backup_path, "w", encoding="utf-8") as handle:
            json.dump(backup, handle)
        report = self.controller.startup()
        self.assertEqual(report.state_status, "restored_backup")
        self.assertFalse(report.readonly)
        self.assertTrue(os.path.exists(self.store.state_path))
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"], 60
        )

    def test_startup_purges_stale_references_and_keeps_active(self):
        os.makedirs(self.data_dir, exist_ok=True)
        active_path = add_reference(self.data_dir, "deblauncher", "gimp")
        refs_dir = os.path.dirname(active_path)
        stale_path = os.path.join(refs_dir, "999999-1.json")
        with open(stale_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "pid": 999999,
                    "start_time": "1",
                    "container": "deblauncher",
                    "app_id": "absent",
                },
                handle,
            )
        self.controller.startup()
        self.assertTrue(os.path.exists(active_path))
        self.assertFalse(os.path.exists(stale_path))

    def test_startup_resumes_interrupted_install_with_installed_package(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[DESKTOP_PATH],
            created_containers=["deblauncher-2"],
        )
        self.store.save(state)
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": True,
            "status": "install ok installed",
            "version": "2.10.36-2",
            "architecture": "amd64",
            "stderr": "",
        }
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": {
                "returncode": 0,
                "installed": True,
                "status": "install ok installed",
                "version": "2.10.36-2",
                "architecture": "amd64",
                "stderr": "",
            },
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(report.state_status, "ok")
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])
        self.assertEqual([item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER])
        self.assertTrue(self.host.calls_for("repair-dpkg"))
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertEqual(
            self.host.calls_for("remove-managed-file"), [{"path": DESKTOP_PATH}]
        )
        self.assertIn(
            {"name": "deblauncher-2"}, self.host.calls_for("destroy-container")
        )

    def test_startup_resumes_interrupted_install_without_package(self):
        state = base_state(containers=[make_container()])
        state["pending_operation"] = pending_operation(
            OP_INSTALL,
            container_name=PRIMARY_CONTAINER,
            package_name="gimp",
            created_paths=[DESKTOP_PATH],
            created_containers=[],
        )
        self.store.save(state)
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "",
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(
            self.host.calls_for("remove-managed-file"), [{"path": DESKTOP_PATH}]
        )
        self.assertEqual(self.host.calls_for("uninstall-package"), [])
        self.assertNotIn("destroy-container", self.host.commands())

    def test_startup_resumes_interrupted_update_damaged(self):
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
            "status": {
                "returncode": 0,
                "installed": False,
                "status": "install ok half-installed",
                "version": "1.1-1",
                "architecture": "amd64",
                "stderr": "",
            },
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertTrue(self.host.calls_for("repair-dpkg"))

    def test_startup_resumes_interrupted_update_intact(self):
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
            "status": {
                "returncode": 0,
                "installed": True,
                "status": "install ok installed",
                "version": "1.0-1",
                "architecture": "amd64",
                "stderr": "",
            },
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")

    def test_startup_resumes_interrupted_uninstall(self):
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
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertEqual(
            self.host.calls_for("remove-managed-file"), [{"path": DESKTOP_PATH}]
        )
        self.assertEqual(
            self.host.calls_for("delete-data-path"),
            [{"path": "/home/user/.config/gimp"}],
        )

    def test_startup_resumes_interrupted_remove_all(self):
        state = default_state()
        state["pending_operation"] = pending_operation(
            OP_REMOVE_ALL,
            containers_left=["deblauncher-3"],
            data_paths_to_delete=["/home/user/.config/gimp"],
        )
        self.store.save(state)
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"], [])
        self.assertEqual(saved["containers"], [])
        self.assertIn(
            {"name": "deblauncher-3"}, self.host.calls_for("destroy-container")
        )
        self.assertEqual(
            self.host.calls_for("delete-data-path"),
            [{"path": "/home/user/.config/gimp"}],
        )

    def test_startup_resumes_interrupted_repair_launcher(self):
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
        self.host.responses["write-desktop-entry"] = {"path": DESKTOP_PATH}
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                {
                    "path": DESKTOP_PATH,
                    "container": PRIMARY_CONTAINER,
                    "package": "gimp",
                    "version": "2.10.36-2",
                    "name": "GIMP",
                    "try_exec": RUN_SCRIPT,
                    "exec": RUN_SCRIPT + " --container deblauncher --app-id gimp -- gimp %U",
                }
            ]
        }
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        written = self.host.calls_for("write-desktop-entry")
        self.assertEqual(len(written), 1)
        self.assertIn("TryExec=" + RUN_SCRIPT, written[0]["content"])


class SettingsCriticalTest(ControllerTestBase):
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


class InstallCriticalTest(ControllerTestBase):
    def test_install_refuses_when_operation_lock_held(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        lock = OperationLock(self.data_dir)
        lock.acquire()
        self.addCleanup(lock.release)
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "operation_busy")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertEqual(self.work_entries(), [])

    def test_install_rejects_incompatible_architecture(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, architecture="amd64")
        self.host.responses["container-architecture"] = {"architecture": "arm64"}
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "architecture_mismatch")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_container_creation_failure_cleans_partial(self):
        self.startup_with(base_state(containers=[]))
        created = {"attempted": False}

        def container_info(payload):
            if payload["name"] == PRIMARY_CONTAINER and created["attempted"]:
                return {
                    "exists": True,
                    "running": False,
                    "has_label": True,
                    "created": "2026-12-17T12:00:00Z",
                    "size": None,
                }
            return {"exists": False, "running": False, "has_label": False, "created": "", "size": None}

        def create_container(payload):
            created["attempted"] = True
            raise HostBridgeError("create_failed", "Impossible de créer le conteneur.")

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        configure_install_responses(self.host)
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "create_failed")
        self.assertIn(
            {"name": PRIMARY_CONTAINER}, self.host.calls_for("destroy-container")
        )
        state = self.store.load().state
        self.assertEqual(state["containers"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_conflict_creates_next_free_container_after_consent(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        created = {"done": False}
        seen_journal = {}

        def container_info(payload):
            if payload["name"] == "deblauncher-3":
                exists = created["done"]
                return {
                    "exists": exists,
                    "running": False,
                    "has_label": exists,
                    "created": "2026-12-17T12:00:00Z" if exists else "",
                    "size": None,
                }
            return {
                "exists": True,
                "running": True,
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        def create_container(payload):
            pending = self.store.load().state["pending_operation"] or {}
            seen_journal.update(pending)
            created["done"] = True
            return {"name": payload["name"], "image": payload["image"], "created": True}

        def simulate(payload):
            if payload["container"] in (PRIMARY_CONTAINER, "deblauncher-2"):
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies. Try 'apt --fix-broken install'.\n",
                    },
                }
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 0,
                    "stdout": "Inst gimp (2.10.36-2 amd64 [121.5 MB])\n",
                    "stderr": "",
                },
            }

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": "deblauncher-3",
            "running": True,
            "already_running": False,
        }
        self.host.responses["simulate-install"] = simulate
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["container_name"], "deblauncher-3")
        self.assertIn(("create_container", "deblauncher-3", DEBIAN_IMAGE), prompts.events)
        self.assertEqual(seen_journal.get("type"), OP_INSTALL)
        self.assertIn("deblauncher-3", seen_journal.get("created_containers", []))
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2", "deblauncher-3"],
        )
        self.assertFalse(saved["containers"][2]["primary"])
        self.assertEqual(self.work_entries(), [])

    def test_install_conflict_refuses_new_container(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Unmet dependencies.\n",
            },
        }
        prompts = FakePrompts(create_container=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertIn(("create_container", "deblauncher-3", DEBIAN_IMAGE), prompts.events)
        self.assertNotIn("create-container", self.host.commands())
        self.assertEqual(
            [item["name"] for item in self.store.load().state["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        self.assertEqual(self.work_entries(), [])

    def test_install_apt_failure_rolls_back(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"] = {
            "install": {"returncode": 100, "stdout": "", "stderr": "dpkg: error\n"},
            "mark_manual": None,
        }
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": True,
            "status": "install ok half-installed",
            "version": "2.10.36-2",
            "architecture": "amd64",
            "stderr": "",
        }
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": {
                "returncode": 0,
                "installed": True,
                "status": "install ok installed",
                "version": "2.10.36-2",
                "architecture": "amd64",
                "stderr": "",
            },
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "install_failed")
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertTrue(self.host.calls_for("repair-dpkg"))
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertNotIn("install-menu-entry", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_install_menu_failure_removes_package(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-menu-entry"] = HostBridgeError(
            "menu_failed", "Impossible de créer l'entrée du menu."
        )
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "menu_failed")
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertEqual(self.work_entries(), [])

    def test_install_no_menu_entry_accepted_when_confirmed(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, has_menu=False)
        prompts = FakePrompts(no_menu=True)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        app = result["app"]
        self.assertEqual(app["desktop_entry_paths"], [])
        self.assertEqual(app["icon_paths"], [])
        self.assertIn(("no_menu_entry", "gimp", "2.10.36-2"), prompts.events)
        self.assertEqual(self.store.load().state["apps"][0]["id"], "gimp")
        self.assertEqual(self.work_entries(), [])

    def test_install_rejects_missing_source_file(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        missing = os.path.join(self.temp.name, "absent.deb")
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(missing, FakePrompts())
        self.assertEqual(context.exception.code, "invalid_deb")
        self.assertNotIn("read-deb-metadata", self.host.commands())
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_existing_package_rejects_same_version(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.0-1")
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "version_rejected")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"][0]["version"], "1.0-1")
        self.assertEqual(self.work_entries(), [])


class UpdateCriticalTest(ControllerTestBase):
    def test_update_app_not_found(self):
        self.startup_with(base_state())
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "app_not_found")
        self.assertNotIn("read-deb-metadata", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_container_missing(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["container-info"] = {
            "exists": False,
            "running": False,
            "has_label": False,
            "created": "",
            "size": None,
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "container_missing")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"][0]["version"], "1.0-1")
        self.assertEqual(self.work_entries(), [])

    def test_update_rejects_incompatible_architecture(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(
            self.host, package="gimp", version="1.1-1", architecture="arm64"
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "architecture_mismatch")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_refuses_running_app(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [{"pid": 42, "container": PRIMARY_CONTAINER, "app_id": "gimp"}],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_cancelled_when_plan_refused(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts(update_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_simulation_failure_keeps_app(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {"returncode": 100, "stdout": "", "stderr": "E: Failed to fetch\n"},
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "simulation_failed")
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_menu_failure_marks_update_incomplete(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-menu-entry"] = HostBridgeError(
            "menu_failed", "Impossible de mettre à jour le lanceur."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "menu_failed")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_repair_app_with_newer_version_uses_update_mode(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_UPDATE_INCOMPLETE,
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.0-1")
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        self.assertFalse(self.host.calls_for("install-deb")[0]["reinstall"])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "2.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")


class UninstallCriticalTest(ControllerTestBase):
    def gimp_app(self, container=PRIMARY_CONTAINER):
        return make_app(
            app_id="gimp",
            package="gimp",
            container=container,
            desktop_paths=[DESKTOP_PATH],
            icon_paths=[ICON_PATH],
            hints=["gimp", "GIMP"],
        )

    def uninstall_responses(self):
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }

    def test_prepare_uninstall_unknown_app(self):
        self.startup_with(base_state())
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "app_not_found")
        self.assertNotIn("simulate-uninstall", self.host.commands())

    def test_prepare_uninstall_starts_stopped_container(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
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
        self.host.responses["simulate-uninstall"] = {
            "simulate": {
                "returncode": 0,
                "stdout": "Remv gimp [2.10.36-2]\n",
                "stderr": "",
            }
        }
        self.host.responses["find-data-folders"] = {"folders": []}
        plan = self.controller.prepare_uninstall("gimp")
        self.assertEqual(plan.app_id, "gimp")
        self.assertEqual(plan.data_folders, [])
        self.assertEqual(
            self.host.calls_for("start-container"), [{"name": PRIMARY_CONTAINER}]
        )

    def test_prepare_uninstall_simulation_failure(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.host.responses["simulate-uninstall"] = {
            "simulate": {"returncode": 100, "stdout": "", "stderr": "E: simulation failed\n"}
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "simulation_failed")
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 1)

    def test_uninstall_refuses_running_app(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [{"pid": 42, "container": PRIMARY_CONTAINER, "app_id": "gimp"}],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", [])
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 1)
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_uninstall_package_failure_keeps_journal(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.allow_data_folders("/home/user/.config/gimp")
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 100, "stdout": "", "stderr": "E: remove failed\n"},
            "autoremove": None,
            "clean": None,
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.uninstall_app("gimp", ["/home/user/.config/gimp"])
        self.assertEqual(context.exception.code, "uninstall_failed")
        saved = self.store.load().state
        self.assertEqual(len(saved["apps"]), 1)
        self.assertEqual(saved["apps"][0]["id"], "gimp")
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertNotIn("remove-managed-file", self.host.commands())
        self.assertNotIn("delete-data-path", self.host.commands())

    def test_uninstall_secondary_keeps_container_with_other_app(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        other = make_app(app_id="obsidian", package="obsidian", container="deblauncher-2")
        state = base_state(
            apps=[self.gimp_app(container="deblauncher-2"), other], containers=containers
        )
        self.startup_with(state)
        self.uninstall_responses()
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        self.assertEqual([item["id"] for item in saved["apps"]], ["obsidian"])
        self.assertNotIn("destroy-container", self.host.commands())

    def test_uninstall_primary_arms_timer_without_destroy(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.uninstall_responses()
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        self.assertNotIn("destroy-container", self.host.commands())
        armed = self.host.calls_for("arm-idle-timer")
        self.assertTrue(armed)
        self.assertEqual(armed[-1]["container"], PRIMARY_CONTAINER)


class RepairCriticalTest(ControllerTestBase):
    def repair_app(self, desktop_paths=None):
        return make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=desktop_paths or [DESKTOP_PATH],
        )

    def test_repair_launcher_unknown_app(self):
        self.startup_with(base_state())
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "app_not_found")
        self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_writes_journal_before_desktop(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        seen = {}

        def write_desktop(payload):
            seen.update(self.store.load().state["pending_operation"] or {})
            return {"path": payload["path"]}

        self.host.responses["write-desktop-entry"] = write_desktop
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(seen.get("type"), OP_REPAIR_LAUNCHER)
        self.assertEqual(seen.get("target_paths"), [DESKTOP_PATH])
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertIsNone(saved["pending_operation"])

    def test_repair_launcher_rewrites_multiple_desktops(self):
        second = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp-second.desktop"
        self.startup_with(
            base_state(
                apps=[self.repair_app(desktop_paths=[DESKTOP_PATH, second])],
                containers=[make_container()],
            )
        )
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = lambda payload: {"path": payload["path"]}
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        written = self.host.calls_for("write-desktop-entry")
        self.assertEqual({payload["path"] for payload in written}, {DESKTOP_PATH, second})
        self.assertTrue(
            all("TryExec=" + RUN_SCRIPT in payload["content"] for payload in written)
        )
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertIsNone(saved["pending_operation"])

    def test_repair_launcher_invalid_desktop_keeps_needs_repair(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = HostBridgeError(
            "invalid_path", "Le fichier .desktop est introuvable."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "invalid_path")
        self.assertNotIn("write-desktop-entry", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED)


class RemoveAllCriticalTest(ControllerTestBase):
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

    def test_prepare_remove_all_refuses_running_app(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["check-app-running"] = lambda payload: {
            "running": payload.get("container") == PRIMARY_CONTAINER,
            "references": (
                [{"pid": 42, "container": PRIMARY_CONTAINER, "app_id": "gimp"}]
                if payload.get("container") == PRIMARY_CONTAINER
                else []
            ),
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_remove_all()
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_remove_all_refuses_when_operation_lock_held(self):
        self.startup_with(self.apps_and_containers())
        lock = OperationLock(self.data_dir)
        lock.acquire()
        self.addCleanup(lock.release)
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=True)
        self.assertEqual(context.exception.code, "operation_busy")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_remove_all_continues_after_container_failure(self):
        self.startup_with(self.apps_and_containers())

        def destroy_container(payload):
            if payload["name"] == "deblauncher-2":
                raise HostBridgeError("destroy_failed", "Impossible de supprimer le conteneur.")
            return {"name": payload["name"], "removed": True, "already_absent": False}

        self.host.responses["destroy-container"] = destroy_container
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["containers_left"], ["deblauncher-2"])
        self.assertTrue(result["errors"])
        destroyed = {payload["name"] for payload in self.host.calls_for("destroy-container")}
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        self.assertIn("deblauncher-2", [item["name"] for item in saved["containers"]])

    def test_remove_all_removes_leftover_managed_desktops(self):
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
        removed = {payload["path"] for payload in self.host.calls_for("remove-managed-file")}
        self.assertIn(leftover, removed)
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])


if __name__ == "__main__":
    unittest.main()
