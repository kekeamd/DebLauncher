# Fichier réalisé avec une assistance IA.
"""Tests du cycle de vie du contrôleur : réglages, lecture seule et verrou."""

import os
import sys
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from test_controller import (  # noqa: E402
    FakePrompts,
    base_state,
    configure_install_responses,
    make_app,
    make_container,
)
from test_controller_lifecycle import (  # noqa: E402
    DESKTOP_PATH,
    ORIGINAL_DESKTOP,
    ControllerLifecycleBase,
)
from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    PRIMARY_CONTAINER,
    REPAIR_LAUNCHER_PATH_CHANGED,
    STATUS_NEEDS_REPAIR,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402


class SettingsLockReadonlyTest(ControllerLifecycleBase):
    def test_set_idle_timeout_accepts_bounds_and_clamps_negative(self):
        self.startup_with(base_state())
        original_save = self.store.save

        def save_with_lock_probe(state):
            self.assertTrue(OperationLock(self.data_dir).is_locked_by_other())
            return original_save(state)

        with mock.patch.object(
            self.store, "save", side_effect=save_with_lock_probe
        ):
            self.assertEqual(self.controller.set_idle_timeout(30), 30)
        self.assert_lock_free()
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

    def test_set_idle_timeout_works_with_unremovable_pending_data_folder(self):
        data_path = "/home/user/.config/gimp"
        self.startup_with(
            base_state(
                apps=[make_app(desktop_paths=[DESKTOP_PATH])],
                containers=[make_container()],
            )
        )
        self.successful_uninstall_package()
        self.allow_data_folders(data_path)
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.uninstall_app("gimp", [data_path])
        self.assertEqual(result["remaining_data_paths"], [data_path])
        self.host.calls.clear()
        self.assertEqual(self.controller.set_idle_timeout(60), 60)
        saved = self.store.load().state
        self.assertEqual(saved["settings"]["container_idle_stop_seconds"], 60)
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["data_paths_to_delete"], [data_path])
        self.assertNotIn("delete-data-path", self.host.commands())

    def test_set_deb_association_false_without_prompt(self):
        self.startup_with(base_state())
        self.assertFalse(self.controller.set_deb_association(False))
        settings = self.store.load().state["settings"]
        self.assertTrue(settings["deb_association_prompted"])
        self.assertFalse(settings["deb_association_enabled"])
        self.assertEqual(
            self.host.calls_for("set-deb-association"), [{"enabled": False}]
        )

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
            ("set_idle_timeout", lambda: self.controller.set_idle_timeout(60)),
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
        self.probe_operation_lock("set-deb-association")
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
        self.probe_operation_lock("install-deb")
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
        self.probe_operation_lock("uninstall-package")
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
        self.probe_operation_lock("write-desktop-entry")
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        self.assert_lock_free()

    def test_remove_all_success_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        self.probe_operation_lock("destroy-container")
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "removed")
        self.assert_lock_free()

    def test_set_deb_association_failure_releases_lock(self):
        self.startup_with(base_state())
        self.host.responses["set-deb-association"] = HostBridgeError(
            "host_error", "Impossible de modifier l'association."
        )
        self.probe_operation_lock("set-deb-association")
        with self.assertRaises(ControllerError) as context:
            self.controller.set_deb_association(True)
        self.assertEqual(context.exception.code, "host_error")
        self.assert_lock_free()

    def test_install_cancel_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.probe_operation_lock("read-deb-metadata")
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assert_lock_free()

    def test_update_cancel_releases_lock(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.probe_operation_lock("read-deb-metadata")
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
        self.probe_operation_lock("check-app-running")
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
        self.probe_operation_lock("read-desktop-entry")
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


if __name__ == "__main__":
    unittest.main()
