# Fichier réalisé avec une assistance IA.
"""Tests du contrôleur de DebLauncher.

Ces tests décrivent le comportement attendu du contrôleur et s'appuient sur
le faux hôte de test, sans dépendance à GTK.
"""

import copy
from datetime import datetime, timezone
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.controller import (  # noqa: E402
    ControllerError,
    DebLauncherController,
    InstallPlan,
    RemoveAllPlan,
    StartupReport,
    UninstallPlan,
    UpdatePlan,
)
from deblauncher.core.constants import (  # noqa: E402
    DEBIAN_IMAGE,
    OP_INSTALL,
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
from deblauncher.core.state import StateStore, default_state  # noqa: E402

FIXED_NOW = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
TIMESTAMP_PREFIX = "2026-12-17T12:00:00"
RUN_SCRIPT = "/opt/deblauncher/active/files/bin/deblauncher-run"


class FakeHost:
    """Assistant hôte simulé, avec réponses fixes ou calculées."""

    def __init__(self):
        self.calls = []
        self.responses = {}
        self.run_script = RUN_SCRIPT
        self.host_script = "/opt/deblauncher/active/files/bin/deblauncher-host"
        self.defaults = {
            "list-labeled-containers": {"containers": []},
            "scan-desktop-entries": {"entries": []},
            "container-info": {
                "exists": True,
                "running": True,
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            },
            "container-architecture": {"architecture": "amd64"},
            "check-app-running": {"running": False, "references": []},
            "list-data-folders": {"paths": []},
            "find-data-folders": {"folders": []},
            "check-disk-space": {
                "path": "/var/lib/containers/storage",
                "free_bytes": 10 * 1024 * 1024 * 1024,
                "total_bytes": 20 * 1024 * 1024 * 1024,
            },
            "arm-idle-timer": {"armed": True, "unit": "deblauncher-idle-deblauncher--123456-1", "seconds": 120},
            "cancel-idle-timer": {"cancelled": True, "returncode": 0},
            "remove-temp-deb": {"removed": True, "already_absent": False},
            "apt-clean": {"clean": {"returncode": 0, "stdout": "", "stderr": ""}},
            "write-desktop-entry": {"path": "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"},
            "remove-managed-file": {"removed": True, "already_absent": False},
            "delete-data-path": {"deleted": True, "already_absent": False},
            "destroy-container": {"removed": True, "already_absent": False},
            "set-deb-association": lambda payload: {"enabled": payload["enabled"]},
        }

    def call(self, command, payload=None, timeout=600):
        data = dict(payload or {})
        self.calls.append((command, data))
        source = self.responses.get(command, self.defaults.get(command))
        if source is None:
            raise AssertionError("commande hôte inattendue : %s" % command)
        if callable(source):
            return source(data)
        if isinstance(source, Exception):
            raise source
        return copy.deepcopy(source)

    def commands(self):
        return [command for command, _payload in self.calls]

    def calls_for(self, command):
        return [payload for called, payload in self.calls if called == command]


class FakePrompts:
    """Réponses simulées aux confirmations demandées par le contrôleur."""

    def __init__(self, create_container=True, install_plan=True, no_menu=True, update_plan=True):
        self.create_container = create_container
        self.install_plan = install_plan
        self.no_menu = no_menu
        self.update_plan = update_plan
        self.events = []

    def confirm_create_container(self, container_name, image):
        self.events.append(("create_container", container_name, image))
        return self.create_container

    def confirm_install_plan(self, plan):
        self.events.append(("install_plan", plan))
        return self.install_plan

    def confirm_no_menu_entry(self, package, version):
        self.events.append(("no_menu_entry", package, version))
        return self.no_menu

    def confirm_update_plan(self, plan):
        self.events.append(("update_plan", plan))
        return self.update_plan


def make_container(name=PRIMARY_CONTAINER, primary=True, order=0):
    return {"name": name, "primary": primary, "image": DEBIAN_IMAGE, "order": order}


def make_app(
    app_id="gimp",
    package="gimp",
    version="2.10.36-2",
    container=PRIMARY_CONTAINER,
    status=STATUS_OK,
    reason="",
    desktop_paths=None,
    icon_paths=None,
    hints=None,
    display_name=None,
    data_folders_before=None,
):
    app = {
        "id": app_id,
        "display_name": display_name or app_id.capitalize(),
        "package_name": package,
        "version": version,
        "architecture": "amd64",
        "container_name": container,
        "status": status,
        "repair_reason": reason,
        "desktop_entry_paths": list(desktop_paths or []),
        "icon_paths": list(icon_paths or []),
        "data_name_hints": list(hints if hints is not None else [package]),
        "installed_at": TIMESTAMP_PREFIX + "+00:00",
        "updated_at": TIMESTAMP_PREFIX + "+00:00",
    }
    if data_folders_before is not None:
        app["data_folders_before"] = list(data_folders_before)
    return app


def base_state(apps=None, containers=None):
    state = default_state()
    if containers is not None:
        state["containers"] = copy.deepcopy(containers)
    elif apps:
        state["containers"] = [make_container()]
    state["apps"] = copy.deepcopy(list(apps or []))
    return state


def configure_install_responses(
    host, package="gimp", version="2.10.36-2", architecture="amd64", has_menu=True, has_scripts=True
):
    host.responses["read-deb-metadata"] = {
        "package": package,
        "version": version,
        "architecture": architecture,
        "has_install_scripts": has_scripts,
        "has_menu_entry": has_menu,
    }
    host.responses["container-architecture"] = {"architecture": architecture}
    host.responses["simulate-install"] = {
        "update": {"returncode": 0, "stdout": "Hit:1 http://deb.debian.org\n", "stderr": ""},
        "simulate": {
            "returncode": 0,
            "stdout": (
                "Inst %s (%s %s [121.5 MB])\n"
                "Inst libdep (1.0 %s [2.0 MB])\n"
                "Need to get 123 MB of archives.\n"
                "After this operation, 300 MB of additional disk space will be used.\n"
                % (package, version, architecture, architecture)
            ),
            "stderr": "",
        },
        "sizes": {
            "returncode": 0,
            "stdout": (
                "Need to get 123 MB of archives.\n"
                "After this operation, 300 MB of additional disk space will be used.\n"
            ),
            "stderr": "",
        },
    }
    host.responses["install-deb"] = {
        "install": {"returncode": 0, "stdout": "Setting up %s\n" % package, "stderr": ""},
        "mark_manual": {"returncode": 0, "stdout": "", "stderr": ""},
    }
    if has_menu:
        host.responses["install-menu-entry"] = {
            "has_menu_entry": True,
            "desktop_paths": ["/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.%s.desktop" % package],
            "icon_paths": ["/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/%s.png" % package],
            "display_name": package.capitalize(),
            "hints": [package, package.capitalize()],
        }
    else:
        host.responses["install-menu-entry"] = {
            "has_menu_entry": False,
            "desktop_paths": [],
            "icon_paths": [],
            "display_name": package,
            "hints": [package],
        }
    host.responses["package-status"] = {
        "returncode": 0,
        "installed": True,
        "status": "install ok installed",
        "version": version,
        "architecture": architecture,
        "stderr": "",
    }


class ControllerTestBase(unittest.TestCase):
    def setUp(self):
        from test_controller_fakehost import StrictFakeHost

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data_dir = os.path.join(self.temp.name, "data")
        self.work_dir = os.path.join(self.data_dir, "work")
        os.makedirs(self.work_dir)
        self.store = StateStore(self.data_dir)
        self.host = StrictFakeHost()
        self.host.state_provider = lambda: self.store.load().state
        self.controller = DebLauncherController(
            store=self.store,
            host=self.host,
            data_dir=self.data_dir,
            clock=lambda: FIXED_NOW,
        )

    def allow_data_folders(self, *paths):
        """Fait proposer par le faux hôte les dossiers de données indiqués."""
        self.host.responses["find-data-folders"] = {
            "folders": [
                {"path": path, "size_bytes": 1, "mtime": 1} for path in paths
            ]
        }

    def startup_with(self, state):
        """Enregistre un état, lance startup(), puis efface les appels de startup."""
        self.store.save(state)
        if "scan-desktop-entries" not in self.host.responses:
            entries = []
            for app in state["apps"]:
                for path in app["desktop_entry_paths"]:
                    entries.append(
                        {
                            "path": path,
                            "container": app["container_name"],
                            "package": app["package_name"],
                            "version": app["version"],
                            "name": app["display_name"],
                            "try_exec": self.host.run_script,
                            "exec": self.host.run_script
                            + " --container "
                            + app["container_name"]
                            + " --app-id "
                            + app["id"]
                            + " -- app",
                        }
                    )
            if entries:
                self.host.responses["scan-desktop-entries"] = {"entries": entries}
        report = self.controller.startup()
        self.host.calls.clear()
        return report

    def make_source(self, name="gimp.deb"):
        sources = os.path.join(self.temp.name, "sources")
        os.makedirs(sources, exist_ok=True)
        path = os.path.join(sources, name)
        with open(path, "wb") as handle:
            handle.write(b"deb")
        return path

    def work_entries(self):
        return os.listdir(self.work_dir) if os.path.isdir(self.work_dir) else []


class StartupTest(ControllerTestBase):
    def test_check_prerequisites_returns_host_result(self):
        expected = {"checks": {"distrobox": True, "podman": True}, "all_ok": True}
        self.host.responses["check-prerequisites"] = expected
        self.assertEqual(self.controller.check_prerequisites(), expected)
        self.assertEqual(self.host.calls, [("check-prerequisites", {})])

    def test_list_apps_returns_tracked_apps(self):
        app = make_app(app_id="gimp", package="gimp")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        apps = self.controller.list_apps()
        self.assertEqual([item["id"] for item in apps], ["gimp"])
        self.assertEqual(apps[0]["package_name"], "gimp")

    def test_startup_empty_state(self):
        report = self.controller.startup()
        self.assertIsInstance(report, StartupReport)
        self.assertEqual(report.state_status, "empty_new")
        self.assertFalse(report.readonly)
        self.assertEqual(report.apps, [])
        self.assertEqual(report.orphan_containers, [])
        self.assertFalse(report.resumed_operation)
        self.assertTrue(report.show_association_prompt)
        self.assertNotIn("start-container", self.host.commands())
        self.assertNotIn("create-container", self.host.commands())

    def test_startup_marks_missing_container_needs_repair(self):
        state = base_state(apps=[make_app(container=PRIMARY_CONTAINER)], containers=[make_container()])
        self.host.responses["container-info"] = {
            "exists": False,
            "running": False,
            "has_label": False,
            "created": "",
            "size": None,
        }
        self.startup_with(state)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_CONTAINER_MISSING)
        self.assertNotIn("start-container", self.host.commands())

    def test_startup_detects_menu_missing_and_launcher_path_changed(self):
        gimp_path = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
        missing_path = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.obsidian.desktop"
        state = base_state(
            apps=[
                make_app(
                    app_id="gimp",
                    package="gimp",
                    desktop_paths=[gimp_path],
                ),
                make_app(
                    app_id="obsidian",
                    package="obsidian",
                    display_name="Obsidian",
                    desktop_paths=[missing_path],
                ),
            ],
            containers=[make_container()],
        )
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                {
                    "path": gimp_path,
                    "container": PRIMARY_CONTAINER,
                    "package": "gimp",
                    "version": "2.10.36-2",
                    "name": "GIMP",
                    "try_exec": "/old/bin/deblauncher-run",
                    "exec": "/old/bin/deblauncher-run --container deblauncher --app-id gimp -- gimp %U",
                }
            ]
        }
        self.startup_with(state)
        saved = self.store.load().state
        apps = {app["id"]: app for app in saved["apps"]}
        self.assertEqual(apps["gimp"]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(apps["gimp"]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED)
        self.assertEqual(apps["obsidian"]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(apps["obsidian"]["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_marks_missing_icon_under_icons_dir(self):
        icons_dir = os.path.join(self.data_dir, "icons")
        os.makedirs(icons_dir, exist_ok=True)
        present = os.path.join(icons_dir, "gimp.png")
        with open(present, "wb") as handle:
            handle.write(b"png")
        missing = os.path.join(icons_dir, "gimp-2.png")
        outside = os.path.join(self.data_dir, "hors-icones.png")
        state = base_state(
            apps=[
                make_app(
                    app_id="gimp",
                    package="gimp",
                    icon_paths=[present, missing, outside],
                )
            ],
            containers=[make_container()],
        )
        self.startup_with(state)
        saved = self.store.load().state
        app = saved["apps"][0]
        self.assertEqual(app["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(app["repair_reason"], REPAIR_MENU_MISSING)

    def test_startup_reports_orphans_and_ignore_hides_them(self):
        self.host.responses["list-labeled-containers"] = {
            "containers": [
                {
                    "name": "deblauncher-2",
                    "running": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": "1.2 GB",
                }
            ]
        }
        report = self.controller.startup()
        self.assertEqual([item["name"] for item in report.orphan_containers], ["deblauncher-2"])
        self.assertEqual(
            [item["name"] for item in self.controller.list_orphan_containers()],
            ["deblauncher-2"],
        )
        self.controller.ignore_container("deblauncher-2")
        self.assertEqual(self.controller.list_orphan_containers(), [])
        self.assertEqual(self.store.load().state["containers"], [])

    def test_startup_readonly_newer_schema(self):
        raw = default_state()
        raw["schema_version"] = 99
        with open(self.store.state_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        report = self.controller.startup()
        self.assertTrue(report.readonly)
        self.assertEqual(report.state_status, "readonly_newer")
        self.assertNotIn("list-labeled-containers", self.host.commands())


class SettingsTest(ControllerTestBase):
    def test_set_idle_timeout_clamps_and_saves(self):
        self.startup_with(base_state())
        self.assertEqual(self.controller.set_idle_timeout(5), 30)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"], 30
        )
        self.assertEqual(self.controller.set_idle_timeout(9999), 3600)
        self.assertEqual(
            self.store.load().state["settings"]["container_idle_stop_seconds"], 3600
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.set_idle_timeout("120")
        self.assertEqual(context.exception.code, "invalid_argument")

    def test_set_deb_association_saves_and_calls_host(self):
        self.startup_with(base_state())
        self.assertTrue(self.controller.set_deb_association(True))
        settings = self.store.load().state["settings"]
        self.assertTrue(settings["deb_association_prompted"])
        self.assertTrue(settings["deb_association_enabled"])
        self.assertEqual(
            self.host.calls_for("set-deb-association"), [{"enabled": True}]
        )
        self.assertFalse(self.controller.set_deb_association(False))
        self.assertFalse(
            self.store.load().state["settings"]["deb_association_enabled"]
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.set_deb_association("oui")
        self.assertEqual(context.exception.code, "invalid_argument")

    def test_readonly_state_refuses_changes(self):
        raw = default_state()
        raw["schema_version"] = 99
        with open(self.store.state_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        self.controller.startup()
        with self.assertRaises(ControllerError) as context:
            self.controller.set_idle_timeout(60)
        self.assertEqual(context.exception.code, "readonly_state")


class OrphanTest(ControllerTestBase):
    def test_adopt_container_rebuilds_apps_as_recovered(self):
        desktop_path = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
        self.host.responses["list-labeled-containers"] = {
            "containers": [
                {
                    "name": "deblauncher-2",
                    "running": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": "1.2 GB",
                }
            ]
        }
        self.host.responses["scan-desktop-entries"] = {
            "entries": [
                {
                    "path": desktop_path,
                    "container": "deblauncher-2",
                    "package": "gimp",
                    "version": "2.10.36-2",
                    "name": "GIMP",
                    "try_exec": RUN_SCRIPT,
                    "exec": RUN_SCRIPT + " --container deblauncher-2 --app-id gimp -- gimp %U",
                }
            ]
        }
        self.controller.startup()
        self.host.calls.clear()
        self.host.responses["container-info"] = {
            "exists": True,
            "running": False,
            "has_label": True,
            "created": "2026-12-17T10:00:00Z",
            "size": "1.2 GB",
        }
        result = self.controller.adopt_container("deblauncher-2")
        self.assertEqual(result["container"], "deblauncher-2")
        state = self.store.load().state
        self.assertEqual([item["name"] for item in state["containers"]], ["deblauncher-2"])
        self.assertFalse(state["containers"][0]["primary"])
        self.assertEqual(len(state["apps"]), 1)
        app = state["apps"][0]
        self.assertEqual(app["id"], "gimp")
        self.assertEqual(app["package_name"], "gimp")
        self.assertEqual(app["version"], "2.10.36-2")
        self.assertEqual(app["container_name"], "deblauncher-2")
        self.assertEqual(app["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(app["repair_reason"], REPAIR_RECOVERED)
        self.assertEqual(app["display_name"], "GIMP")
        self.assertEqual(app["architecture"], "unknown")
        self.assertEqual(app["desktop_entry_paths"], [desktop_path])
        self.assertEqual(app["icon_paths"], [])
        self.assertIn("gimp", app["data_name_hints"])
        self.assertIn("GIMP", app["data_name_hints"])
        self.assertTrue(app["installed_at"].startswith(TIMESTAMP_PREFIX))
        self.assertEqual(result["apps"][0]["id"], "gimp")

    def test_delete_orphan_container_requires_confirmation(self):
        self.host.responses["list-labeled-containers"] = {
            "containers": [
                {
                    "name": "deblauncher-2",
                    "running": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": "1.2 GB",
                }
            ]
        }
        self.controller.startup()
        self.host.calls.clear()
        with self.assertRaises(ControllerError) as context:
            self.controller.delete_orphan_container("deblauncher-2")
        self.assertEqual(context.exception.code, "confirmation_required")
        self.assertEqual(self.host.calls_for("destroy-container"), [])
        result = self.controller.delete_orphan_container(
            "deblauncher-2", confirmed=True
        )
        self.assertTrue(result["removed"])
        self.assertEqual(
            self.host.calls_for("destroy-container"), [{"name": "deblauncher-2"}]
        )


class InstallTest(ControllerTestBase):
    def test_install_success_new_package(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        prompts = FakePrompts()
        source = self.make_source()
        result = self.controller.install_deb(source, prompts)
        self.assertEqual(result["status"], "installed")
        app = result["app"]
        self.assertEqual(app["id"], "gimp")
        self.assertEqual(app["package_name"], "gimp")
        self.assertEqual(app["version"], "2.10.36-2")
        self.assertEqual(app["architecture"], "amd64")
        self.assertEqual(app["container_name"], PRIMARY_CONTAINER)
        self.assertEqual(app["status"], STATUS_OK)
        self.assertEqual(app["repair_reason"], "")
        self.assertEqual(
            app["desktop_entry_paths"],
            ["/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"],
        )
        self.assertEqual(
            app["icon_paths"],
            ["/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"],
        )
        self.assertTrue(app["installed_at"].startswith(TIMESTAMP_PREFIX))
        self.assertTrue(app["updated_at"].startswith(TIMESTAMP_PREFIX))
        state = self.store.load().state
        self.assertEqual(len(state["apps"]), 1)
        self.assertIsNone(state["pending_operation"])
        self.assertTrue(os.path.exists(source))
        self.assertEqual(self.work_entries(), [])

        plans = [event[1] for event in prompts.events if event[0] == "install_plan"]
        self.assertEqual(len(plans), 1)
        self.assertIsInstance(plans[0], InstallPlan)
        self.assertEqual(plans[0].package, "gimp")
        self.assertEqual(plans[0].version, "2.10.36-2")
        self.assertEqual(plans[0].container, PRIMARY_CONTAINER)
        self.assertTrue(plans[0].has_menu_entry)
        self.assertEqual(
            [entry.name for entry in plans[0].apt_plan.dependencies("gimp")],
            ["libdep"],
        )
        metadata_calls = self.host.calls_for("read-deb-metadata")
        self.assertEqual(metadata_calls[0]["container"], PRIMARY_CONTAINER)
        self.assertTrue(metadata_calls[0]["path"].startswith(self.work_dir))
        install_calls = self.host.calls_for("install-deb")
        self.assertEqual(install_calls[0]["container"], PRIMARY_CONTAINER)
        self.assertEqual(install_calls[0]["package"], "gimp")
        self.assertFalse(install_calls[0]["reinstall"])
        menu_calls = self.host.calls_for("install-menu-entry")
        self.assertEqual(menu_calls[0]["stable_run_path"], RUN_SCRIPT)
        self.assertTrue(self.host.calls_for("remove-temp-deb"))
        self.assertNotIn("create-container", self.host.commands())

    def test_install_cancelled_when_plan_refused(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        prompts = FakePrompts(install_plan=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("install-deb", self.host.commands())
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_cancelled_when_no_menu_entry_refused(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, has_menu=False)
        prompts = FakePrompts(no_menu=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertNotIn("install-menu-entry", self.host.commands())
        self.assertIn(("no_menu_entry", "gimp", "2.10.36-2"), prompts.events)
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertEqual(self.work_entries(), [])

    def test_install_refuses_container_creation(self):
        self.startup_with(base_state(containers=[]))
        self.host.responses["container-info"] = {
            "exists": False,
            "running": False,
            "has_label": False,
            "created": "",
            "size": None,
        }
        prompts = FakePrompts(create_container=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertIn(("create_container", PRIMARY_CONTAINER, DEBIAN_IMAGE), prompts.events)
        self.assertNotIn("create-container", self.host.commands())
        self.assertEqual(self.store.load().state["containers"], [])
        self.assertEqual(self.work_entries(), [])

    def test_install_creates_primary_container_with_journal_first(self):
        self.startup_with(base_state(containers=[]))
        created = {"done": False}
        seen_journal = {}

        def container_info(payload):
            if created["done"]:
                return {
                    "exists": True,
                    "running": False,
                    "has_label": True,
                    "created": "2026-12-17T12:00:00Z",
                    "size": None,
                }
            return {"exists": False, "running": False, "has_label": False, "created": "", "size": None}

        def create_container(payload):
            current = self.store.load().state["pending_operation"] or {}
            seen_journal.update(current)
            created["done"] = True
            return {"name": payload["name"], "image": payload["image"], "created": True}

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": PRIMARY_CONTAINER,
            "running": True,
            "already_running": False,
        }
        configure_install_responses(self.host)
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        self.assertIn(("create_container", PRIMARY_CONTAINER, DEBIAN_IMAGE), prompts.events)
        self.assertEqual(seen_journal.get("type"), OP_INSTALL)
        self.assertIn(PRIMARY_CONTAINER, seen_journal.get("created_containers", []))
        state = self.store.load().state
        self.assertEqual([item["name"] for item in state["containers"]], [PRIMARY_CONTAINER])
        self.assertTrue(state["containers"][0]["primary"])
        self.assertEqual(state["apps"][0]["container_name"], PRIMARY_CONTAINER)
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_conflict_falls_back_to_secondary_container(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        tried = []

        def simulate(payload):
            tried.append(payload["container"])
            if payload["container"] == PRIMARY_CONTAINER:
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

        self.host.responses["simulate-install"] = simulate
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["container_name"], "deblauncher-2")
        self.assertEqual(tried, [PRIMARY_CONTAINER, "deblauncher-2"])
        self.assertEqual(
            [item["name"] for item in self.store.load().state["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )

    def test_install_routes_existing_package_to_update(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "updated")
        state = self.store.load().state
        self.assertEqual(len(state["apps"]), 1)
        self.assertEqual(state["apps"][0]["version"], "1.1-1")
        self.assertNotIn("install_plan", [event[0] for event in prompts.events])
        self.assertIn("update_plan", [event[0] for event in prompts.events])
        self.assertFalse(self.host.calls_for("install-deb")[0]["reinstall"])

    def test_install_invalid_deb_cleans_up(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["read-deb-metadata"] = HostBridgeError(
            "invalid_deb", "Ce fichier n'est pas un paquet .deb valide."
        )
        prompts = FakePrompts()
        with self.assertRaises(ControllerError) as context:
            self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(context.exception.code, "invalid_deb")
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])
        self.assertNotIn("install-deb", self.host.commands())


class UpdateTest(ControllerTestBase):
    def test_update_rejects_unrelated_package(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="inkscape", version="1.2-1")
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "package_mismatch")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"][0]["version"], "1.0-1")
        self.assertEqual(self.work_entries(), [])

    def test_update_newer_version_updates_state(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        prompts = FakePrompts()
        result = self.controller.update_app("gimp", self.make_source(), prompts)
        self.assertEqual(result["status"], "updated")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.1-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertTrue(saved["apps"][0]["updated_at"].startswith(TIMESTAMP_PREFIX))
        self.assertIsNone(saved["pending_operation"])
        self.assertFalse(self.host.calls_for("install-deb")[0]["reinstall"])
        plans = [event[1] for event in prompts.events if event[0] == "update_plan"]
        self.assertEqual(len(plans), 1)
        self.assertIsInstance(plans[0], UpdatePlan)
        self.assertEqual(plans[0].current_version, "1.0-1")
        self.assertEqual(plans[0].new_version, "1.1-1")
        self.assertEqual(self.work_entries(), [])

    def test_update_reinstall_same_version_for_repair(self):
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_UPDATE_INCOMPLETE,
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.0-1")
        prompts = FakePrompts()
        result = self.controller.update_app("gimp", self.make_source(), prompts)
        self.assertEqual(result["status"], "updated")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertTrue(self.host.calls_for("install-deb")[0]["reinstall"])

    def test_update_rejects_same_version_for_ok_app(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.0-1")
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "version_rejected")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_update_failure_marks_update_incomplete_if_damaged(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = {
            "install": {"returncode": 100, "stdout": "", "stderr": "dpkg: error\n"},
            "mark_manual": None,
        }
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
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "install_failed")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_UPDATE_INCOMPLETE)
        self.assertIsNone(saved["pending_operation"])
        self.assertTrue(self.host.calls_for("repair-dpkg"))
        self.assertTrue(self.host.calls_for("package-status"))
        self.assertEqual(self.work_entries(), [])

    def test_update_failure_keeps_previous_version_if_intact(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-deb"] = {
            "install": {"returncode": 100, "stdout": "", "stderr": "dpkg: error\n"},
            "mark_manual": None,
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
        with self.assertRaises(ControllerError) as context:
            self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(context.exception.code, "install_failed")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["version"], "1.0-1")
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])


class UninstallTest(ControllerTestBase):
    def gimp_app(self, container=PRIMARY_CONTAINER):
        return make_app(
            app_id="gimp",
            package="gimp",
            version="2.10.36-2",
            container=container,
            desktop_paths=[
                "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
            ],
            icon_paths=[
                "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
            ],
            hints=["gimp", "GIMP"],
        )

    def test_prepare_uninstall_returns_plan_and_folders(self):
        apps = [
            self.gimp_app(),
            make_app(
                app_id="obsidian",
                package="obsidian",
                display_name="Obsidian",
                hints=["obsidian"],
            ),
        ]
        self.startup_with(base_state(apps=apps, containers=[make_container()]))
        self.host.responses["simulate-uninstall"] = {
            "simulate": {
                "returncode": 0,
                "stdout": "Remv gimp [2.10.36-2]\nRemv gimp-data [2.10.36-2]\n",
                "stderr": "",
            }
        }
        payloads = []

        def find_folders(payload):
            payloads.append(payload)
            return {
                "folders": [
                    {
                        "path": "/home/user/.config/gimp",
                        "size_bytes": 100,
                        "mtime": 1,
                    }
                ]
            }

        self.host.responses["find-data-folders"] = find_folders
        plan = self.controller.prepare_uninstall("gimp")
        self.assertIsInstance(plan, UninstallPlan)
        self.assertEqual(plan.app_id, "gimp")
        self.assertEqual(plan.package, "gimp")
        self.assertEqual(plan.container, PRIMARY_CONTAINER)
        self.assertEqual(
            [entry.name for entry in plan.apt_plan.removes], ["gimp", "gimp-data"]
        )
        self.assertEqual(
            plan.data_folders,
            [{"path": "/home/user/.config/gimp", "size_bytes": 100, "mtime": 1}],
        )
        self.assertIn("gimp", payloads[0]["hints"])
        self.assertIn("GIMP", payloads[0]["hints"])
        self.assertIn("obsidian", payloads[0]["reserved"])
        self.assertEqual(len(self.store.load().state["apps"]), 2)
        self.assertNotIn("uninstall-package", self.host.commands())

    def test_prepare_uninstall_refuses_running_app(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [{"pid": 123, "container": PRIMARY_CONTAINER, "app_id": "gimp"}],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.prepare_uninstall("gimp")
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("simulate-uninstall", self.host.commands())

    def test_uninstall_app_deletes_selected_data_and_files(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.allow_data_folders("/home/user/.config/gimp")
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        result = self.controller.uninstall_app(
            "gimp", ["/home/user/.config/gimp"]
        )
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["remaining_data_paths"], [])
        self.assertEqual(result["errors"], [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertEqual([item["name"] for item in state["containers"]], [PRIMARY_CONTAINER])
        self.assertIsNone(state["pending_operation"])
        removed = self.host.calls_for("remove-managed-file")
        removed_paths = {payload["path"] for payload in removed}
        self.assertIn(
            "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop",
            removed_paths,
        )
        self.assertIn(
            "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png",
            removed_paths,
        )
        self.assertEqual(
            self.host.calls_for("delete-data-path"),
            [{"path": "/home/user/.config/gimp"}],
        )
        self.assertNotIn("destroy-container", self.host.commands())

    def test_uninstall_app_keeps_failed_path_in_journal(self):
        self.startup_with(base_state(apps=[self.gimp_app()], containers=[make_container()]))
        self.allow_data_folders("/home/user/.config/gimp")
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.uninstall_app(
            "gimp", ["/home/user/.config/gimp"]
        )
        self.assertEqual(result["status"], "uninstalled")
        self.assertEqual(result["remaining_data_paths"], ["/home/user/.config/gimp"])
        self.assertTrue(result["errors"])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        pending = state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_UNINSTALL)
        self.assertEqual(pending["data_paths_to_delete"], ["/home/user/.config/gimp"])

    def test_uninstall_destroys_empty_secondary_container(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        state = base_state(
            apps=[self.gimp_app(container="deblauncher-2")], containers=containers
        )
        self.startup_with(state)
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.host.responses["destroy-container"] = {
            "name": "deblauncher-2",
            "removed": True,
            "already_absent": False,
        }
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "uninstalled")
        state = self.store.load().state
        self.assertEqual([item["name"] for item in state["containers"]], [PRIMARY_CONTAINER])
        self.assertEqual(state["apps"], [])
        self.assertEqual(
            self.host.calls_for("destroy-container"), [{"name": "deblauncher-2"}]
        )


class RepairLauncherTest(ControllerTestBase):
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

    def repair_app(self, reason=REPAIR_LAUNCHER_PATH_CHANGED):
        return make_app(
            app_id="gimp",
            package="gimp",
            version="2.10.36-2",
            status=STATUS_NEEDS_REPAIR,
            reason=reason,
            desktop_paths=[
                "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
            ],
        )

    def test_repair_launcher_rewrites_desktop(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = {"content": self.ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = {
            "path": "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
        }
        result = self.controller.repair_launcher("gimp")
        self.assertEqual(result["status"], "repaired")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_OK)
        self.assertEqual(saved["apps"][0]["repair_reason"], "")
        self.assertIsNone(saved["pending_operation"])
        read_calls = self.host.calls_for("read-desktop-entry")
        self.assertEqual(
            read_calls[0]["path"],
            "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop",
        )
        written = self.host.calls_for("write-desktop-entry")[0]
        self.assertIn("TryExec=" + RUN_SCRIPT, written["content"])
        self.assertIn(RUN_SCRIPT + " --container deblauncher --app-id gimp -- gimp %U", written["content"])
        self.assertNotIn("/old/run", written["content"])
        self.assertIn("Icon=/home/user/icon.png", written["content"])

    def test_repair_launcher_rejects_other_reason(self):
        self.startup_with(
            base_state(
                apps=[self.repair_app(reason=REPAIR_MENU_MISSING)],
                containers=[make_container()],
            )
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "repair_not_supported")
        self.assertNotIn("read-desktop-entry", self.host.commands())

    def test_repair_launcher_refuses_running_app(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [{"pid": 123, "container": PRIMARY_CONTAINER, "app_id": "gimp"}],
        }
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "app_running")
        self.assertNotIn("read-desktop-entry", self.host.commands())
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_repair_launcher_failure_keeps_journal(self):
        self.startup_with(base_state(apps=[self.repair_app()], containers=[make_container()]))
        self.host.responses["read-desktop-entry"] = {"content": self.ORIGINAL_DESKTOP}
        self.host.responses["write-desktop-entry"] = HostBridgeError(
            "write_failed", "Impossible d'écrire le fichier .desktop."
        )
        with self.assertRaises(ControllerError) as context:
            self.controller.repair_launcher("gimp")
        self.assertEqual(context.exception.code, "write_failed")
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["status"], STATUS_NEEDS_REPAIR)
        self.assertEqual(saved["apps"][0]["repair_reason"], REPAIR_LAUNCHER_PATH_CHANGED)
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REPAIR_LAUNCHER)
        self.assertEqual(
            pending["target_paths"],
            ["/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"],
        )


class RemoveAllTest(ControllerTestBase):
    def apps_and_containers(self):
        apps = [
            make_app(
                app_id="gimp",
                package="gimp",
                desktop_paths=[
                    "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
                ],
                icon_paths=[
                    "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
                ],
                hints=["gimp"],
            ),
            make_app(
                app_id="obsidian",
                package="obsidian",
                display_name="Obsidian",
                hints=["obsidian"],
            ),
        ]
        return base_state(apps=apps, containers=[make_container()])

    def test_prepare_remove_all_summarizes(self):
        self.startup_with(self.apps_and_containers())
        self.host.responses["list-labeled-containers"] = {
            "containers": [
                {
                    "name": "deblauncher-3",
                    "running": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": "480 MB",
                }
            ]
        }
        self.host.responses["find-data-folders"] = {
            "folders": [
                {"path": "/home/user/.config/gimp", "size_bytes": 10, "mtime": 1},
                {"path": "/home/user/.config/obsidian", "size_bytes": 20, "mtime": 2},
            ]
        }
        plan = self.controller.prepare_remove_all()
        self.assertIsInstance(plan, RemoveAllPlan)
        self.assertEqual(len(plan.apps), 2)
        self.assertEqual([item["name"] for item in plan.containers], [PRIMARY_CONTAINER])
        self.assertEqual(
            [item["name"] for item in plan.untracked_containers], ["deblauncher-3"]
        )
        self.assertEqual(len(plan.data_folders), 2)
        self.assertEqual(len(self.store.load().state["apps"]), 2)
        self.assertNotIn("destroy-container", self.host.commands())

    def test_remove_all_requires_confirmation(self):
        self.startup_with(self.apps_and_containers())
        with self.assertRaises(ControllerError) as context:
            self.controller.remove_all([], confirmed=False)
        self.assertEqual(context.exception.code, "confirmation_required")
        self.assertNotIn("destroy-container", self.host.commands())
        self.assertEqual(len(self.store.load().state["apps"]), 2)

    def test_remove_all_success(self):
        self.startup_with(self.apps_and_containers())
        self.allow_data_folders("/home/user/.config/gimp")
        self.host.responses["list-labeled-containers"] = {
            "containers": [
                {
                    "name": "deblauncher-3",
                    "running": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": "480 MB",
                }
            ]
        }
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        result = self.controller.remove_all(
            ["/home/user/.config/gimp"], confirmed=True
        )
        self.assertEqual(result["status"], "removed")
        self.assertEqual(result["containers_left"], [])
        self.assertEqual(result["data_paths_left"], [])
        self.assertEqual(result["errors"], [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertEqual(state["containers"], [])
        self.assertIsNone(state["pending_operation"])
        destroyed = {
            payload["name"] for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-3"})
        removed = {
            payload["path"] for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertIn(
            "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop",
            removed,
        )
        self.assertIn(
            "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png",
            removed,
        )
        self.assertEqual(
            self.host.calls_for("delete-data-path"),
            [{"path": "/home/user/.config/gimp"}],
        )

    def test_remove_all_partial_on_data_error(self):
        self.startup_with(self.apps_and_containers())
        self.allow_data_folders("/home/user/.config/gimp")
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        self.host.responses["delete-data-path"] = HostBridgeError(
            "delete_failed", "Impossible de supprimer le dossier de données."
        )
        result = self.controller.remove_all(
            ["/home/user/.config/gimp"], confirmed=True
        )
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["containers_left"], [])
        self.assertEqual(result["data_paths_left"], ["/home/user/.config/gimp"])
        self.assertTrue(result["errors"])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertEqual(state["containers"], [])
        pending = state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_REMOVE_ALL)
        self.assertEqual(pending["data_paths_to_delete"], ["/home/user/.config/gimp"])


if __name__ == "__main__":
    unittest.main()
