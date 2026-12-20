# Fichier réalisé avec une assistance IA.
"""Tests complémentaires du contrôleur : plans complets, lecture seule, verrou."""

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
    base_state,
    configure_install_responses,
    make_app,
    make_container,
)

from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    PRIMARY_CONTAINER,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
)
from deblauncher.core.locks import OperationLock  # noqa: E402
from deblauncher.core.state import default_state  # noqa: E402


def rich_install_responses(host, package="gimp", version="2.10.36-2", has_scripts=True):
    configure_install_responses(
        host, package=package, version=version, has_scripts=has_scripts
    )
    host.responses["simulate-install"] = {
        "update": {"returncode": 0, "stdout": "Hit:1 http://deb.debian.org\n", "stderr": ""},
        "simulate": {
            "returncode": 0,
            "stdout": (
                "Need to get 1,600 kB of archives.\n"
                "After this operation, 3,456 kB of additional disk space will be used.\n"
                "Inst libdep (1.0 amd64 [2.0 MB])\n"
                "Inst gimp (2.10.36-2 amd64 [1.5 MB])\n"
                "Remv old-plugin [1.0]\n"
            ),
            "stderr": "",
        },
        "sizes": {
            "returncode": 0,
            "stdout": (
                "Need to get 1,600 kB of archives.\n"
                "After this operation, 3,456 kB of additional disk space will be used.\n"
            ),
            "stderr": "",
        },
    }


class ControllerExtraTest(ControllerTestBase):
    def test_install_plan_exposes_scripts_sizes_and_removals(self):
        self.startup_with(base_state(containers=[make_container()]))
        rich_install_responses(self.host, has_scripts=True)
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        plan = [event[1] for event in prompts.events if event[0] == "install_plan"][0]
        self.assertTrue(plan.has_install_scripts)
        self.assertTrue(plan.has_menu_entry)
        self.assertEqual(plan.apt_plan.download_size, "1,600 kB")
        self.assertEqual(plan.apt_plan.disk_space, "3,456 kB")
        self.assertEqual(
            [entry.name for entry in plan.apt_plan.removes], ["old-plugin"]
        )
        self.assertEqual(
            [entry.name for entry in plan.apt_plan.dependencies("gimp")], ["libdep"]
        )
        self.assertEqual(
            [entry.name for entry in plan.apt_plan.upgrades()], []
        )

    def test_install_plan_uses_sizes_output_when_simulation_has_none(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)

        def simulate(_payload):
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 0,
                    "stdout": "Inst gimp (2.10.36-2 amd64 [1.5 MB])\n",
                    "stderr": "",
                },
                "sizes": {
                    "returncode": 0,
                    "stdout": (
                        "Need to get 133 kB of archives.\n"
                        "After this operation, 752 kB of additional disk space will be used.\n"
                    ),
                    "stderr": "",
                },
            }

        self.host.responses["simulate-install"] = simulate
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        plan = [event[1] for event in prompts.events if event[0] == "install_plan"][0]
        self.assertEqual(plan.apt_plan.download_size, "133 kB")
        self.assertEqual(plan.apt_plan.disk_space, "752 kB")
        self.assertFalse(plan.apt_plan.disk_space_freed)

    def test_install_plan_copies_freed_flag_from_sizes_output(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {
                "returncode": 0,
                "stdout": "Inst gimp (2.10.36-2 amd64 [1.5 MB])\n",
                "stderr": "",
            },
            "sizes": {
                "returncode": 0,
                "stdout": (
                    "Need to get 133 kB of archives.\n"
                    "After this operation, 42 MB disk space will be freed.\n"
                ),
                "stderr": "",
            },
        }
        prompts = FakePrompts()
        self.controller.install_deb(self.make_source(), prompts)
        plan = [event[1] for event in prompts.events if event[0] == "install_plan"][0]
        self.assertEqual(plan.apt_plan.disk_space, "42 MB")
        self.assertTrue(plan.apt_plan.disk_space_freed)

    def test_install_plan_reports_absence_of_scripts(self):
        self.startup_with(base_state(containers=[make_container()]))
        rich_install_responses(self.host, has_scripts=False)
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        plan = [event[1] for event in prompts.events if event[0] == "install_plan"][0]
        self.assertFalse(plan.has_install_scripts)
        metadata = self.host.calls_for("read-deb-metadata")[0]
        self.assertEqual(metadata["container"], PRIMARY_CONTAINER)

    def test_update_plan_exposes_reinstall_scripts_and_apt_plan(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_UPDATE_INCOMPLETE,
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        rich_install_responses(
            self.host, package="gimp", version="1.0-1", has_scripts=True
        )
        prompts = FakePrompts()
        result = self.controller.update_app("gimp", self.make_source(), prompts)
        self.assertEqual(result["status"], "updated")
        plan = [event[1] for event in prompts.events if event[0] == "update_plan"][0]
        self.assertTrue(plan.reinstall)
        self.assertTrue(plan.has_install_scripts)
        self.assertEqual(plan.apt_plan.download_size, "1,600 kB")
        self.assertEqual(plan.apt_plan.disk_space, "3,456 kB")
        self.assertEqual(
            [entry.name for entry in plan.apt_plan.dependencies("gimp")], ["libdep"]
        )
        self.assertTrue(self.host.calls_for("install-deb")[0]["reinstall"])

    def test_readonly_state_blocks_all_mutations_without_host_calls(self):
        raw = default_state()
        raw["schema_version"] = 99
        with open(self.store.state_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        report = self.controller.startup()
        self.assertTrue(report.readonly)
        self.assertFalse(report.show_association_prompt)
        self.host.calls.clear()
        prompts = FakePrompts()
        source = self.make_source()
        calls = [
            lambda: self.controller.set_idle_timeout(60),
            lambda: self.controller.set_deb_association(True),
            lambda: self.controller.install_deb(source, prompts),
            lambda: self.controller.update_app("gimp", source, prompts),
            lambda: self.controller.uninstall_app("gimp", []),
            lambda: self.controller.repair_launcher("gimp"),
            lambda: self.controller.remove_all([], confirmed=True),
        ]
        for index, action in enumerate(calls):
            with self.subTest(call=index):
                with self.assertRaises(ControllerError) as context:
                    action()
                self.assertEqual(context.exception.code, "readonly_state")
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.work_entries(), [])

    def test_operation_lock_is_released_after_cancel_and_failure(self):
        self.startup_with(base_state(containers=[make_container()]))
        rich_install_responses(self.host)
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        lock = OperationLock(self.data_dir)
        self.assertFalse(lock.is_locked_by_other())
        self.host.responses["install-deb"] = {
            "install": {"returncode": 100, "stdout": "", "stderr": "dpkg: error\n"},
            "mark_manual": None,
        }
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "",
        }
        with self.assertRaises(ControllerError):
            self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertFalse(lock.is_locked_by_other())
        self.assertEqual(self.work_entries(), [])

    def test_restart_startup_does_not_repeat_association_or_actions(self):
        state = base_state()
        state["settings"]["deb_association_prompted"] = True
        self.startup_with(state)
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertFalse(report.show_association_prompt)
        commands = self.host.commands()
        for forbidden in (
            "start-container",
            "create-container",
            "destroy-container",
            "set-deb-association",
            "install-deb",
            "uninstall-package",
        ):
            self.assertNotIn(forbidden, commands)

    def test_install_prompt_exception_cleans_temp_file(self):
        self.startup_with(base_state(containers=[make_container()]))
        rich_install_responses(self.host)

        class FailingPrompts(FakePrompts):
            def confirm_install_plan(self, plan):
                raise RuntimeError("annulation de test")

        with self.assertRaises(RuntimeError) as context:
            self.controller.install_deb(self.make_source(), FailingPrompts())
        self.assertEqual(str(context.exception), "annulation de test")
        self.assertEqual(self.work_entries(), [])
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertIsNone(self.store.load().state["pending_operation"])
        self.assertNotIn("install-deb", self.host.commands())


if __name__ == "__main__":
    unittest.main()
