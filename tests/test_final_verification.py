# Fichier réalisé avec une assistance IA.
"""Tests de vérification finale : isolation, nettoyage, journaux et rechargement."""

import contextlib
import importlib.machinery
import importlib.util
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from test_controller import (  # noqa: E402
    FIXED_NOW,
    FakePrompts,
    RUN_SCRIPT,
    base_state,
    configure_install_responses,
    make_app,
    make_container,
)
from test_controller_lifecycle import (  # noqa: E402
    DESKTOP_PATH,
    ORIGINAL_DESKTOP,
    ControllerLifecycleBase,
    pending_operation,
    scan_entry,
)

from deblauncher.controller import (  # noqa: E402
    ControllerError,
    DebLauncherController,
)
from deblauncher.core.constants import (  # noqa: E402
    OP_INSTALL,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_UPDATE_INCOMPLETE,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.state import (  # noqa: E402
    StateStore,
    default_state,
    validate_state,
)


class CleanupIsolationTest(ControllerLifecycleBase):
    """Isole chaque contrôleur et vérifie le nettoyage des fichiers temporaires."""

    def test_two_controllers_with_distinct_data_dirs_are_independent(self):
        self.startup_with(base_state(containers=[make_container()]))
        other_temp = tempfile.TemporaryDirectory()
        self.addCleanup(other_temp.cleanup)
        other_dir = os.path.join(other_temp.name, "data")
        os.makedirs(other_dir)
        other_store = StateStore(other_dir)
        other_store.save(base_state(containers=[make_container()]))
        other_controller = DebLauncherController(
            store=other_store,
            host=self.host,
            data_dir=other_dir,
            clock=lambda: FIXED_NOW,
        )
        other_controller.startup()
        self.assertEqual(self.controller.set_idle_timeout(60), 60)
        self.assertEqual(
            other_store.load().state["settings"]["container_idle_stop_seconds"],
            120,
        )
        self.assertEqual(other_controller.set_idle_timeout(30), 30)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"],
            60,
        )
        self.assertEqual(
            other_store.load().state["settings"]["container_idle_stop_seconds"],
            30,
        )
        self.assert_lock_free()

    def test_install_cancel_cleans_work_dir_even_if_host_cleanup_fails(self):
        self.startup_with(base_state(containers=[make_container()]))
        source = self.make_source()
        with open(source, "rb") as handle:
            original = handle.read()
        configure_install_responses(self.host, package="gimp", version="2.10.36-2")
        self.host.responses["remove-temp-deb"] = HostBridgeError(
            "host_error", "Nettoyage de l'hôte impossible."
        )
        result = self.controller.install_deb(
            source, FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(self.work_entries(), [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assert_lock_free()
        cleanup_paths = [
            payload["path"]
            for payload in self.host.calls_for("remove-temp-deb")
        ]
        self.assertTrue(cleanup_paths)
        work_prefix = os.path.join(self.data_dir, "work") + os.sep
        self.assertTrue(cleanup_paths[0].startswith(work_prefix))
        with open(source, "rb") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(sorted(os.listdir(self.temp.name)), ["data", "sources"])

    def test_install_failure_cleans_work_dir_and_keeps_source_intact(self):
        self.startup_with(base_state(containers=[make_container()]))
        source = self.make_source()
        with open(source, "rb") as handle:
            original = handle.read()
        configure_install_responses(self.host, package="gimp", version="2.10.36-2")
        self.host.responses["install-deb"] = {
            "install": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Impossible d'installer le paquet.\n",
            },
            "mark_manual": {"returncode": 0, "stdout": "", "stderr": ""},
        }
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
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(source, FakePrompts())
        self.assertEqual(context.exception.code, "install_failed")
        self.assertEqual(self.work_entries(), [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        validate_state(self.store.load().state)
        self.assert_lock_free()
        with open(source, "rb") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(sorted(os.listdir(self.temp.name)), ["data", "sources"])


class JournalReloadTest(ControllerLifecycleBase):
    """Vérifie la cohérence des journaux et le rechargement depuis le disque."""

    def new_controller(self):
        store = StateStore(self.data_dir)
        self.host.calls.clear()
        self.host.state_provider = lambda: store.load().state
        controller = DebLauncherController(
            store=store,
            host=self.host,
            data_dir=self.data_dir,
            clock=lambda: FIXED_NOW,
        )
        return controller, store

    def assert_valid_state(self, store=None):
        saved = (store or self.store).load().state
        validate_state(saved)
        return saved

    def test_pending_journal_round_trips_for_all_operation_types(self):
        payloads = [
            pending_operation(
                OP_INSTALL,
                container_name=PRIMARY_CONTAINER,
                package_name="gimp",
                created_paths=[DESKTOP_PATH],
                created_containers=[],
            ),
            pending_operation(
                OP_UPDATE,
                container_name=PRIMARY_CONTAINER,
                package_name="gimp",
                previous_version="1.0-1",
            ),
            pending_operation(
                OP_UNINSTALL,
                container_name=PRIMARY_CONTAINER,
                package_name="gimp",
                data_paths_to_delete=["/home/user/.config/gimp"],
                containers_left=["deblauncher-2"],
            ),
            pending_operation(
                OP_REPAIR_LAUNCHER,
                target_paths=[DESKTOP_PATH],
            ),
            pending_operation(
                OP_REMOVE_ALL,
                containers_left=["deblauncher-2"],
                managed_files=[DESKTOP_PATH],
                data_paths_to_delete=["/home/user/.config/gimp"],
            ),
        ]
        self.assertEqual(
            [item["type"] for item in payloads],
            [OP_INSTALL, OP_UPDATE, OP_UNINSTALL, OP_REPAIR_LAUNCHER, OP_REMOVE_ALL],
        )
        for payload in payloads:
            with self.subTest(operation_type=payload["type"]):
                current = default_state()
                current["pending_operation"] = payload
                fresh_dir = tempfile.TemporaryDirectory()
                self.addCleanup(fresh_dir.cleanup)
                store = StateStore(fresh_dir.name)
                store.save(current)
                reloaded = StateStore(fresh_dir.name).load()
                validate_state(reloaded.state)
                self.assertEqual(reloaded.state["pending_operation"], payload)
                cleared = reloaded.state
                cleared["pending_operation"] = None
                store.save(cleared)
                final = StateStore(fresh_dir.name).load().state
                validate_state(final)
                self.assertIsNone(final["pending_operation"])

    def test_fresh_startup_resumes_partial_uninstall_and_cleans_journal(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            container="deblauncher-2",
            desktop_paths=[DESKTOP_PATH],
        )
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        self.startup_with(base_state(apps=[app], containers=containers))
        self.successful_uninstall_package()
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "partial")
        self.assertTrue(result["errors"])
        saved = self.assert_valid_state()
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(pending["containers_left"], ["deblauncher-2"])
        self.assertEqual(saved["apps"], [])
        self.assert_lock_free()

        self.host.responses["destroy-container"] = {
            "name": "deblauncher-2",
            "removed": True,
            "already_absent": False,
        }
        controller, store = self.new_controller()
        report = controller.startup()
        self.assertTrue(report.resumed_operation)
        fresh = self.assert_valid_state(store)
        self.assertIsNone(fresh["pending_operation"])
        self.assertEqual(fresh["apps"], [])
        self.assertEqual(
            [item["name"] for item in fresh["containers"]],
            [PRIMARY_CONTAINER],
        )
        self.assertIn(
            {"name": "deblauncher-2"},
            self.host.calls_for("destroy-container"),
        )
        self.assert_lock_free()
        self.host.calls.clear()
        self.assertFalse(controller.startup().resumed_operation)

    def test_fresh_startup_resumes_partial_remove_all_and_cleans_journal(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            desktop_paths=[DESKTOP_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["remove-managed-file"] = HostBridgeError(
            "remove_failed", "Impossible de supprimer le lanceur."
        )
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        saved = self.assert_valid_state()
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["managed_files"], [DESKTOP_PATH])
        self.assertEqual(pending["containers_left"], [])
        self.assertEqual(saved["apps"], [])
        self.assertEqual(saved["containers"], [])
        self.assert_lock_free()

        self.host.responses.pop("remove-managed-file")
        controller, store = self.new_controller()
        report = controller.startup()
        self.assertTrue(report.resumed_operation)
        fresh = self.assert_valid_state(store)
        self.assertIsNone(fresh["pending_operation"])
        self.assertEqual(fresh["apps"], [])
        self.assertEqual(fresh["containers"], [])
        self.assertIn(
            {"path": DESKTOP_PATH},
            self.host.calls_for("remove-managed-file"),
        )
        self.assertEqual(report.orphan_containers, [])
        self.assert_lock_free()
        self.host.calls.clear()
        self.assertFalse(controller.startup().resumed_operation)

    def test_fresh_startup_resumes_partial_repair_launcher(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_LAUNCHER_PATH_CHANGED,
            desktop_paths=[DESKTOP_PATH],
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = {"content": ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = HostBridgeError(
            "menu_failed", "Impossible d'écrire le fichier .desktop."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_failed")
        saved = self.assert_valid_state()
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
        self.assertEqual(pending["target_paths"], [DESKTOP_PATH])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assert_lock_free()

        self.host.responses["write-desktop-entry"] = {"path": DESKTOP_PATH}
        controller, store = self.new_controller()
        report = controller.startup()
        self.assertTrue(report.resumed_operation)
        fresh = self.assert_valid_state(store)
        self.assertIsNone(fresh["pending_operation"])
        self.assertEqual(fresh["apps"][0]["status"], STATUS_OK)
        self.assertEqual(fresh["apps"][0]["repair_reason"], "")
        writes = self.host.calls_for("write-desktop-entry")
        self.assertEqual(len(writes), 1)
        self.assertIn("Exec=" + RUN_SCRIPT, writes[0]["content"])
        self.assert_lock_free()

    def test_fresh_startup_keeps_update_incomplete_without_journal(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = {
            "install": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Échec de la mise à jour.\n",
            },
            "mark_manual": {"returncode": 0, "stdout": "", "stderr": ""},
        }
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
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app(
                "gimp", self.make_source(), FakePrompts()
            )
        self.assertEqual(context.exception.code, "install_failed")
        saved = self.assert_valid_state()
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )
        self.assertEqual(self.work_entries(), [])
        self.assert_lock_free()

        controller, store = self.new_controller()
        report = controller.startup()
        self.assertFalse(report.resumed_operation)
        fresh = self.assert_valid_state(store)
        self.assertIsNone(fresh["pending_operation"])
        self.assertEqual(fresh["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(
            fresh["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE
        )

    def test_fresh_startup_reloads_installed_app_and_clears_journal(self):
        self.startup_with(base_state())
        self.host.responses["create-container"] = {
            "name": PRIMARY_CONTAINER,
            "created": True,
        }
        self.host.responses["start-container"] = {
            "name": PRIMARY_CONTAINER,
            "started": True,
        }
        configure_install_responses(self.host, package="gimp", version="2.10.36-2")
        result = self.controller.install_deb(
            self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "installed")
        app = result["app"]
        self.assertTrue(app["desktop_entry_paths"])
        self.assertEqual(self.work_entries(), [])
        saved = self.assert_valid_state()
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(len(saved["apps"]), 1)
        self.assertEqual(saved["containers"][0]["name"], PRIMARY_CONTAINER)
        self.assert_lock_free()

        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(
                    path=app["desktop_entry_paths"][0],
                    container=app["container_name"],
                    package=app["package_name"],
                    version=app["version"],
                    name=app["display_name"],
                    app_id=app["id"],
                )
            ]
        }
        controller, store = self.new_controller()
        report = controller.startup()
        self.assertFalse(report.resumed_operation)
        fresh = self.assert_valid_state(store)
        self.assertIsNone(fresh["pending_operation"])
        self.assertEqual(len(fresh["apps"]), 1)
        self.assertEqual(fresh["apps"][0]["id"], "gimp")
        self.assertEqual(fresh["apps"][0]["status"], STATUS_OK)
        self.assertEqual(fresh["apps"][0]["repair_reason"], "")
        self.assertEqual([item["id"] for item in report.apps], ["gimp"])
        self.assert_lock_free()


class RunnerGateTest(unittest.TestCase):
    """Vérifie les garde-fous de run_tests.py et la syntaxe des sources."""

    def load_run_tests(self):
        path = os.path.join(TESTS_DIR, "run_tests.py")
        loader = importlib.machinery.SourceFileLoader(
            "deblauncher_run_tests_gate", path
        )
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module

    def run_main_with_suite(self, module, suite):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(
            module.unittest.defaultTestLoader,
            "discover",
            return_value=suite,
        ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = module.main()
        return code, stdout.getvalue()

    def test_run_tests_refuses_zero_discovered_tests(self):
        module = self.load_run_tests()
        code, output = self.run_main_with_suite(
            module, unittest.TestSuite()
        )
        self.assertEqual(code, 1)
        self.assertIn("Aucun test découvert.", output)

    def test_run_tests_refuses_skipped_and_expected_failures(self):
        module = self.load_run_tests()

        class SkippedCase(unittest.TestCase):
            @unittest.skip("raison de test")
            def test_skipped(self):
                pass

        class ExpectedFailureCase(unittest.TestCase):
            @unittest.expectedFailure
            def test_expected_failure(self):
                self.fail("échec attendu")

        class PassingCase(unittest.TestCase):
            def test_passes(self):
                self.assertTrue(True)

        loader = unittest.TestLoader()
        for case, marker in (
            (SkippedCase, "Tests sautés refusés :"),
            (ExpectedFailureCase, "Échecs attendus refusés :"),
        ):
            with self.subTest(case=case.__name__):
                suite = loader.loadTestsFromTestCase(case)
                code, output = self.run_main_with_suite(module, suite)
                self.assertEqual(code, 1)
                self.assertIn(marker, output)
        passing = loader.loadTestsFromTestCase(PassingCase)
        code, output = self.run_main_with_suite(module, passing)
        self.assertEqual(code, 0)
        self.assertEqual(output, "")

    def test_all_python_sources_compile(self):
        paths = []
        for base in (os.path.join(ROOT, "src"), TESTS_DIR):
            for directory, names, files in os.walk(base):
                names[:] = [name for name in names if name != "__pycache__"]
                for name in files:
                    path = os.path.join(directory, name)
                    if name.endswith(".py") or directory.endswith(
                        os.path.join("src", "bin")
                    ):
                        if os.path.isfile(path):
                            paths.append(path)
        self.assertGreater(len(paths), 20)
        self.assertIn(os.path.join(TESTS_DIR, "run_tests.py"), paths)
        for path in sorted(paths):
            with self.subTest(path=os.path.relpath(path, ROOT)):
                with open(path, encoding="utf-8") as handle:
                    source = handle.read()
                compile(source, path, "exec")

    def test_constants_schema_version_and_script_headers(self):
        self.assertEqual(STATE_SCHEMA_VERSION, 1)
        self.assertEqual(PRIMARY_CONTAINER, "deblauncher")
        host_script = os.path.join(ROOT, "src", "bin", "deblauncher-host")
        run_script = os.path.join(ROOT, "src", "bin", "deblauncher-run")
        for path in (host_script, run_script):
            with self.subTest(script=os.path.basename(path)):
                self.assertTrue(os.path.isfile(path))
                with open(path, encoding="utf-8") as handle:
                    self.assertTrue(handle.readline().startswith("#!"))


if __name__ == "__main__":
    unittest.main()
