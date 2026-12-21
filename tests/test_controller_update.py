# Fichier réalisé avec une assistance IA.
"""Tests complémentaires du contrôleur : mise à jour des applications.

Ces tests couvrent la section M du cahier des charges. Ils utilisent
uniquement le faux hôte de test et des dossiers temporaires.
"""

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
from test_controller_install_update import (  # noqa: E402
    DESKTOP_PATH,
    FIXED_TIMESTAMP,
    ICON_PATH,
    NEW_ICON_PATH,
    OLD_TIME,
    InstallUpdateBase,
    install_error_payload,
    stop_and_start_responses,
)

from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_MENU_MISSING,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402


class UpdateSectionMTest(InstallUpdateBase):
    def test_update_unknown_app_with_missing_source_reports_app_not_found(self):
        self.startup_with(base_state())
        missing = os.path.join(self.temp.name, "absent.deb")
        self.assert_controller_error(
            "app_not_found",
            lambda: self.controller.update_app("gimp", missing, FakePrompts()),
        )
        self.assertNotIn("read-deb-metadata", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_missing_source_file_is_rejected(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        missing = os.path.join(self.temp.name, "absent.deb")
        self.assert_controller_error(
            "invalid_deb",
            lambda: self.controller.update_app("gimp", missing, FakePrompts()),
        )
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["version"], "1.0-1")
        self.assertEqual(saved["status"], STATUS_OK)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_invalid_app_id_is_rejected(self):
        self.startup_with(base_state())
        self.assert_controller_error(
            "invalid_argument",
            lambda: self.controller.update_app(
                "Bad/Id", self.make_source(), FakePrompts()
            ),
        )
        self.assertNotIn("read-deb-metadata", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_starts_stopped_container_before_metadata(self):
        app = self.gimp_app()
        started = stop_and_start_responses(self.host)
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        started["done"] = False
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        commands = self.host.commands()
        self.assertIn("start-container", commands)
        self.assertIn("read-deb-metadata", commands)
        self.assertLess(
            commands.index("start-container"), commands.index("read-deb-metadata")
        )

    def test_update_rejects_older_version(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.9-1")
        self.assert_controller_error(
            "version_rejected",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"][0]["version"], "2.0-1")
        self.assertEqual(self.work_entries(), [])

    def test_update_rejects_unowned_container(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["container-info"] = {
            "exists": True,
            "running": True,
            "has_label": False,
            "created": "2026-12-17T10:00:00Z",
            "size": None,
        }
        self.assert_controller_error(
            "container_not_owned",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        self.assertNotIn("install-deb", self.host.commands())
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_simulation_update_failure_keeps_app(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["simulate-install"] = {
            "update": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Failed to fetch http://deb.debian.org\n",
            },
            "simulate": None,
        }
        self.assert_controller_error(
            "simulation_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["version"], "1.0-1")
        self.assertEqual(saved["status"], STATUS_OK)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_update_plan_has_complete_information(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(
            self.host, package="gimp", version="1.1-1", has_scripts=True
        )
        prompts = FakePrompts()
        result = self.controller.update_app("gimp", self.make_source(), prompts)
        self.assertEqual(result["status"], "updated")
        plans = [event[1] for event in prompts.events if event[0] == "update_plan"]
        self.assertEqual(len(plans), 1)
        plan = plans[0]
        self.assertEqual(plan.app_id, "gimp")
        self.assertEqual(plan.package, "gimp")
        self.assertEqual(plan.current_version, "1.0-1")
        self.assertEqual(plan.new_version, "1.1-1")
        self.assertFalse(plan.reinstall)
        self.assertTrue(plan.has_install_scripts)
        self.assertEqual(plan.apt_plan.download_size, "123 MB")
        self.assertEqual(plan.apt_plan.disk_space, "300 MB")
        self.assertIn(
            "libdep",
            [entry.name for entry in plan.apt_plan.dependencies("gimp")],
        )

    def test_update_warns_when_base_libraries_fail(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"]["base_libraries"] = {
            "installed": ["libpulse0"],
            "result": {
                "returncode": 1,
                "stdout": "",
                "stderr": "ERREUR-AUDIO\n",
            },
        }
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "updated")
        self.assertIn(
            "The basic audio libraries could not be installed in the "
            "container. Some applications may not start or have no sound.\n"
            "Technical details:\nERREUR-AUDIO",
            result["warnings"],
        )

    def test_update_journal_written_before_install_deb(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        response = self.host.responses["install-deb"]
        seen = {}

        def install_deb(payload):
            seen.update(self.store.load().state["pending_operation"] or {})
            return response

        self.host.responses["install-deb"] = install_deb
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        self.assertEqual(seen.get("type"), OP_UPDATE)
        self.assertEqual(seen.get("container_name"), PRIMARY_CONTAINER)
        self.assertEqual(seen.get("package_name"), "gimp")
        self.assertEqual(seen.get("previous_version"), "1.0-1")

    def test_update_package_absent_after_failure_marks_update_incomplete(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = install_error_payload()
        absent = {
            "returncode": 0,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "",
        }
        self.host.responses["package-status"] = absent
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": absent,
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_repair_dpkg_failure_still_marks_update_incomplete(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 1, "stdout": "", "stderr": "configure failed"},
            "fix": {"returncode": 1, "stdout": "", "stderr": "fix failed"},
            "status": {
                "returncode": 1,
                "installed": False,
                "status": "",
                "version": "",
                "architecture": "",
                "stderr": "dpkg-query failed",
            },
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_unreadable_package_status_marks_update_incomplete(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": {
                "returncode": 1,
                "installed": False,
                "status": "",
                "version": "",
                "architecture": "",
                "stderr": "sortie illisible",
            },
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_update_menu_failure_with_intact_package_marks_update_incomplete(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": True,
            "status": "install ok installed",
            "version": "1.1-1",
            "architecture": "amd64",
            "stderr": "",
        }
        self.host.responses["install-menu-entry"] = HostBridgeError(
            "menu_failed", "Impossible de mettre à jour le lanceur."
        )
        self.assert_controller_error(
            "menu_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_failure_keeps_menu_missing_when_old_version_intact(self):
        app = self.gimp_app(
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_MENU_MISSING,
            version="1.0-1",
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.0-1")
        self.host.responses["install-deb"] = install_error_payload()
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
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["version"], "1.0-1")
        self.assertEqual(saved["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["repair_reason"], REPAIR_MENU_MISSING)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_success_updates_timestamps_and_cleans_up(self):
        app = self.gimp_app()
        app["installed_at"] = OLD_TIME
        app["updated_at"] = OLD_TIME
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        state = self.store.load().state
        saved = state["apps"][0]
        self.assertEqual(saved["version"], "1.1-1")
        self.assertEqual(saved["status"], STATUS_OK)
        self.assertEqual(saved["repair_reason"], "")
        self.assertEqual(saved["installed_at"], OLD_TIME)
        self.assertEqual(saved["updated_at"], FIXED_TIMESTAMP)
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertTrue(self.host.calls_for("apt-clean"))

    def test_update_apt_clean_failure_keeps_update(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["apt-clean"] = HostBridgeError(
            "host_error", "Nettoyage APT impossible."
        )
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["version"], "1.1-1")
        self.assertEqual(saved["status"], STATUS_OK)
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_update_no_visible_menu_entry_succeeds_with_warning(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-menu-entry"] = {
            "has_menu_entry": False,
            "desktop_paths": [],
            "icon_paths": [],
            "display_name": "gimp",
            "hints": ["gimp"],
        }
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        self.assertEqual(
            result["warnings"],
            [
                "This package has no visible menu entry: it cannot be started from the menu."
            ],
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["desktop_entry_paths"], [])
        self.assertEqual(saved["icon_paths"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_update_replaces_paths_and_removes_old_files(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-menu-entry"] = {
            "has_menu_entry": True,
            "desktop_paths": [DESKTOP_PATH],
            "icon_paths": [NEW_ICON_PATH],
            "display_name": "GIMP",
            "hints": ["gimp", "GIMP"],
        }
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["desktop_entry_paths"], [DESKTOP_PATH])
        self.assertEqual(saved["icon_paths"], [NEW_ICON_PATH])
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertNotIn(DESKTOP_PATH, removed)
        self.assertIn(ICON_PATH, removed)
        self.assertNotIn(NEW_ICON_PATH, removed)

    def test_update_releases_lock_after_failure(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": True,
            "status": "install ok installed",
            "version": "1.0-1",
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
                "version": "1.0-1",
                "architecture": "amd64",
                "stderr": "",
            },
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["status"], STATUS_OK)
        self.assertEqual(saved["version"], "1.0-1")
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertEqual(self.work_entries(), [])

    def test_update_timer_error_goes_to_warnings_without_changing_status(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["arm-idle-timer"] = HostBridgeError(
            "timer_failed", "Impossible d'armer la minuterie."
        )
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "updated")
        self.assertEqual(
            result["warnings"],
            [
                "The automatic stop of container deblauncher could not be scheduled."
            ],
        )

    def test_update_rejects_invalid_metadata_fields(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        before = self.store.load().state
        valid = {
            "package": "gimp",
            "version": "1.1-1",
            "architecture": "amd64",
            "has_install_scripts": False,
            "has_menu_entry": True,
        }
        cases = (
            {"package": "Gimp"},
            {"version": "1.0 beta"},
            {"architecture": "AMD 64"},
        )
        for override in cases:
            with self.subTest(override=override):
                metadata = dict(valid)
                metadata.update(override)
                self.host.responses["read-deb-metadata"] = metadata
                self.host.calls.clear()
                error = self.assert_controller_error(
                    "invalid_deb",
                    lambda: self.controller.update_app(
                        "gimp", self.make_source(), FakePrompts()
                    ),
                )
                self.assertEqual(error.code, "invalid_deb")
                self.assertTrue(error.detail)
                self.assertNotIn("install-deb", self.host.commands())
                self.assertEqual(self.work_entries(), [])
                self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
                saved = self.store.load().state
                self.assertEqual(saved["apps"], before["apps"])
                self.assertEqual(saved["containers"], before["containers"])
                self.assertIsNone(saved["pending_operation"])

    def test_update_rejects_invalid_container_architecture(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["container-architecture"] = {
            "architecture": "AMD 64"
        }
        error = self.assert_controller_error(
            "architecture_mismatch",
            lambda: self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            ),
        )
        self.assertTrue(error.detail)
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())


if __name__ == "__main__":
    unittest.main()
