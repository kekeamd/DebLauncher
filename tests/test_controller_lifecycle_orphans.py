# Fichier réalisé avec une assistance IA.
"""Tests du cycle de vie du contrôleur : conteneurs orphelins et adoption."""

import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from test_controller import (  # noqa: E402
    TIMESTAMP_PREFIX,
    base_state,
    make_container,
)
from test_controller_lifecycle import (  # noqa: E402
    DESKTOP_PATH,
    OBSIDIAN_DESKTOP_PATH,
    RUN_SCRIPT,
    ControllerLifecycleBase,
    scan_entry,
)
from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    PRIMARY_CONTAINER,
    REPAIR_RECOVERED,
    STATUS_NEEDS_REPAIR,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402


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

    def test_adopt_primary_container_sets_primary_flag(self):
        self.list_labeled(PRIMARY_CONTAINER)
        self.set_container_info(PRIMARY_CONTAINER)
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container=PRIMARY_CONTAINER,
                package="gimp",
                version="2.10.36-2",
                name="GIMP",
                app_id="gimp",
            )
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state())
        result = self.controller.adopt_container(PRIMARY_CONTAINER)
        self.assertEqual(result["container"], PRIMARY_CONTAINER)
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER]
        )
        self.assertTrue(saved["containers"][0]["primary"])
        self.assertEqual(saved["apps"][0]["package_name"], "gimp")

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

    def test_adopt_container_recovers_managed_icons(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        icon = os.path.join(self.data_dir, "icons", "gimp--gimp.png")
        entries = [
            scan_entry(
                path=DESKTOP_PATH,
                container="deblauncher-2",
                package="gimp",
                version="2.10.36-2",
                name="GIMP",
                app_id="gimp",
                icon=icon,
            ),
            scan_entry(
                path=OBSIDIAN_DESKTOP_PATH,
                container="deblauncher-2",
                package="obsidian",
                version="1.5.0-1",
                name="Obsidian",
                app_id="obsidian",
                icon="/home/user/icone-externe.png",
            ),
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        self.controller.adopt_container("deblauncher-2")
        saved = self.store.load().state
        packages = {app["package_name"]: app for app in saved["apps"]}
        self.assertEqual(packages["gimp"]["icon_paths"], [os.path.normpath(icon)])
        self.assertEqual(packages["obsidian"]["icon_paths"], [])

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

    def adopt_xterm(self, exec_value, path):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=path,
                container="deblauncher-2",
                package="xterm",
                version="398-1",
                name="XTerm",
                exec_value=exec_value,
            )
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        self.controller.adopt_container("deblauncher-2")
        return self.store.load().state["apps"]

    def test_adopt_container_reads_app_id_from_exec_for_multiple_entries(self):
        first = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        second = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-uxterm.desktop"
        )
        command = (
            RUN_SCRIPT
            + " --container deblauncher-2 --app-id xterm -- xterm %U"
        )
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=path,
                container="deblauncher-2",
                package="xterm",
                version="398-1",
                name="UXTerm" if path == second else "XTerm",
                exec_value=command,
            )
            for path in (first, second)
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        self.controller.adopt_container("deblauncher-2")
        apps = self.store.load().state["apps"]
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "xterm")
        self.assertEqual(apps[0]["package_name"], "xterm")
        self.assertEqual(apps[0]["desktop_entry_paths"], [first, second])

    def test_adopt_container_falls_back_to_package_without_app_id(self):
        path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        command = RUN_SCRIPT + " --container deblauncher-2 -- xterm %U"
        apps = self.adopt_xterm(command, path)
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "xterm")
        self.assertEqual(apps[0]["package_name"], "xterm")

    def test_adopt_container_reads_app_id_with_quoted_run_path(self):
        path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        command = (
            '"/home/user/My Apps/deblauncher-run"'
            " --container deblauncher-2 --app-id xterm -- xterm --app-id faux"
        )
        apps = self.adopt_xterm(command, path)
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "xterm")
        self.assertEqual(apps[0]["package_name"], "xterm")

    def test_adopt_container_rejects_relative_desktop_path(self):
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path="relatif.desktop",
                container="deblauncher-2",
                package="xterm",
                version="398-1",
                name="XTerm",
                app_id="xterm",
            )
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        before = self.store.load().state
        with self.assertRaises(ControllerError) as context:
            self.controller.adopt_container("deblauncher-2")
        self.assertEqual(context.exception.code, "invalid_desktop_entry")
        self.assertEqual(self.store.load().state, before)

    def test_adopt_container_falls_back_to_package_with_unbalanced_exec_quotes(self):
        path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        command = (
            RUN_SCRIPT
            + ' --container deblauncher-2 --app-id xterm -- "xterm'
        )
        apps = self.adopt_xterm(command, path)
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "xterm")
        self.assertEqual(apps[0]["package_name"], "xterm")

    def test_adopt_container_falls_back_to_package_with_invalid_app_id(self):
        path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        command = (
            RUN_SCRIPT
            + ' --container deblauncher-2 --app-id "X Term" -- xterm %U'
        )
        apps = self.adopt_xterm(command, path)
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["id"], "xterm")
        self.assertEqual(apps[0]["package_name"], "xterm")

    def test_adopt_container_deduplicates_app_ids(self):
        first_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm--debian-xterm.desktop"
        )
        second_path = (
            "/home/user/.local/share/applications/"
            "io.github.kekeamd.DebLauncher.xterm-utils--debian-xterm-utils.desktop"
        )
        command = (
            RUN_SCRIPT
            + " --container deblauncher-2 --app-id xterm -- xterm %U"
        )
        self.list_labeled("deblauncher-2")
        self.set_container_info("deblauncher-2")
        entries = [
            scan_entry(
                path=first_path,
                container="deblauncher-2",
                package="xterm",
                version="398-1",
                name="XTerm",
                exec_value=command,
            ),
            scan_entry(
                path=second_path,
                container="deblauncher-2",
                package="xterm-utils",
                version="398-1",
                name="XTerm Utils",
                exec_value=command,
            ),
        ]
        self.host.responses["scan-desktop-entries"] = {"entries": entries}
        self.startup_with(base_state(containers=[make_container()]))
        result = self.controller.adopt_container("deblauncher-2")
        self.assertEqual(
            [app["id"] for app in result["apps"]], ["xterm", "xterm-2"]
        )
        saved = self.store.load().state
        self.assertEqual(
            [app["id"] for app in saved["apps"]], ["xterm", "xterm-2"]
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
        self.assertFalse(result["removed"])
        self.assertTrue(result["already_absent"])
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.store.load().state, before)

    def test_orphan_adoptable_depends_on_menu_entries(self):
        self.store.save(base_state())
        self.list_labeled("deblauncher-2", "deblauncher-3")
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                scan_entry(container="deblauncher-2", package="gimp")
            ]
        }
        report = self.controller.startup()
        adoptable = {
            item["name"]: item["adoptable"]
            for item in report.orphan_containers
        }
        self.assertEqual(
            adoptable, {"deblauncher-2": True, "deblauncher-3": False}
        )

    def test_orphan_adoptable_is_true_when_scan_fails(self):
        self.store.save(base_state())
        self.list_labeled("deblauncher-2")
        self.host.responses["scan-desktop-entries"] = HostBridgeError(
            "host_error", "scan failed"
        )
        report = self.controller.startup()
        self.assertEqual(
            [item["adoptable"] for item in report.orphan_containers], [True]
        )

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
