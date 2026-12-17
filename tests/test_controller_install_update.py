# Fichier réalisé avec une assistance IA.
"""Tests complémentaires du contrôleur : installation et mise à jour.

Ces tests couvrent les sections L et M du cahier des charges, en complément
des scénarios déjà présents dans test_controller.py, test_controller_critical.py
et test_controller_extra.py. Ils utilisent uniquement le faux hôte de test et
des dossiers temporaires.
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

from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    DEBIAN_IMAGE,
    OP_INSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402

DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
NEW_DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp-new.desktop"
ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
NEW_ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.svg"
OLD_TIME = "2026-01-01T00:00:00+00:00"


def install_error_payload(stderr="dpkg: error\n"):
    return {
        "install": {"returncode": 100, "stdout": "", "stderr": stderr},
        "mark_manual": None,
    }


def stop_and_start_responses(host):
    """Configure un conteneur arrêté puis démarré par start-container."""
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
        return {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }

    host.responses["container-info"] = container_info
    host.responses["start-container"] = start_container
    return started


class InstallUpdateBase(ControllerTestBase):
    """Socle commun aux tests d'installation et de mise à jour."""

    def gimp_app(self, **overrides):
        values = {
            "app_id": "gimp",
            "package": "gimp",
            "version": "1.0-1",
            "desktop_paths": [DESKTOP_PATH],
            "icon_paths": [ICON_PATH],
            "hints": ["gimp", "GIMP"],
        }
        values.update(overrides)
        return make_app(**values)

    def assert_controller_error(self, code, action):
        with self.assertRaises(ControllerError) as context:
            action()
        self.assertEqual(context.exception.code, code)
        return context.exception

    def make_pending_install(self, container=PRIMARY_CONTAINER, package="gimp"):
        return {
            "type": OP_INSTALL,
            "container_name": container,
            "package_name": package,
            "step": "preparing",
            "started_at": "2026-12-17T11:55:00+00:00",
        }


class InstallSectionLTest(InstallUpdateBase):
    def test_install_rejects_directory_symlink_and_unreadable_source(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        sources = os.path.join(self.temp.name, "sources")
        os.makedirs(sources, exist_ok=True)
        directory = os.path.join(sources, "dossier.deb")
        os.makedirs(directory)
        target = self.make_source("cible.deb")
        symlink = os.path.join(sources, "lien.deb")
        os.symlink(target, symlink)
        unreadable = self.make_source("illisible.deb")
        os.chmod(unreadable, 0o000)
        self.addCleanup(os.chmod, unreadable, 0o600)
        for source in (directory, symlink, unreadable):
            with self.subTest(source=source):
                self.assert_controller_error(
                    "invalid_deb",
                    lambda source=source: self.controller.install_deb(
                        source, FakePrompts()
                    ),
                )
                self.assertEqual(self.work_entries(), [])
                self.assertNotIn("read-deb-metadata", self.host.commands())

    def test_install_copies_source_to_work_with_safe_name(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        source = os.path.join(self.temp.name, "mon paquet special.deb")
        with open(source, "wb") as handle:
            handle.write(b"originalpayload")
        captured = {}
        metadata = self.host.responses["read-deb-metadata"]

        def read_metadata(payload):
            captured.update(payload)
            with open(payload["path"], "rb") as handle:
                captured["content"] = handle.read()
            return metadata

        self.host.responses["read-deb-metadata"] = read_metadata
        result = self.controller.install_deb(source, FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertIn("path", captured)
        copied = captured["path"]
        self.assertTrue(
            os.path.commonpath([self.work_dir, copied]) == self.work_dir
        )
        self.assertTrue(os.path.basename(copied).endswith(".deb"))
        self.assertNotEqual(os.path.basename(copied), os.path.basename(source))
        self.assertEqual(captured["content"], b"originalpayload")
        with open(source, "rb") as handle:
            self.assertEqual(handle.read(), b"originalpayload")
        self.assertEqual(self.work_entries(), [])

    def test_install_starts_existing_stopped_container(self):
        state = base_state(containers=[make_container()])
        started = stop_and_start_responses(self.host)
        self.startup_with(state)
        started["done"] = False
        configure_install_responses(self.host)
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(
            self.host.calls_for("start-container"),
            [{"name": PRIMARY_CONTAINER}],
        )

    def test_install_does_not_start_new_container_before_creation_consent(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        prompts = FakePrompts(create_container=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("create-container", self.host.commands())
        self.assertNotIn("start-container", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_install_simulation_update_failure_fails_without_fallback(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        self.host.responses["simulate-install"] = {
            "update": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Could not get lock /var/lib/apt/lists/lock\n",
            },
            "simulate": None,
        }
        self.assert_controller_error(
            "simulation_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        calls = self.host.calls_for("simulate-install")
        self.assertEqual(calls, [{"container": PRIMARY_CONTAINER}])
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertEqual(self.work_entries(), [])

    def test_install_simulation_errors_are_fatal_without_fallback(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        fatal_outputs = (
            "E: Failed to fetch http://deb.debian.org/dists/stable/InRelease\n",
            "E: No space left on device\n",
            "E: Could not get lock /var/lib/dpkg/lock-frontend\n",
        )
        for stderr in fatal_outputs:
            with self.subTest(stderr=stderr):
                self.host.calls.clear()
                self.host.responses["simulate-install"] = {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": stderr,
                    },
                }
                self.assert_controller_error(
                    "simulation_failed",
                    lambda: self.controller.install_deb(
                        self.make_source(), FakePrompts()
                    ),
                )
                self.assertEqual(
                    self.host.calls_for("simulate-install"),
                    [{"container": PRIMARY_CONTAINER}],
                )
                self.assertNotIn("create-container", self.host.commands())

    def test_install_fatal_error_with_conflict_word_does_not_fall_back(self):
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
                "stderr": (
                    "E: Failed to fetch http://deb.debian.org/x\n"
                    "E: unmet dependencies mentionnées dans un message fatal\n"
                ),
            },
        }
        self.assert_controller_error(
            "simulation_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertEqual(
            self.host.calls_for("simulate-install"),
            [{"container": PRIMARY_CONTAINER}],
        )

    def test_install_conflict_with_empty_or_illegible_output_fails_cleanly(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        for stdout, stderr in (("", ""), ("sortie illisible\n", "???")):
            with self.subTest(stdout=stdout, stderr=stderr):
                self.host.calls.clear()
                self.host.responses["simulate-install"] = {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": stdout,
                        "stderr": stderr,
                    },
                }
                self.assert_controller_error(
                    "simulation_failed",
                    lambda: self.controller.install_deb(
                        self.make_source(), FakePrompts()
                    ),
                )
                self.assertNotIn("create-container", self.host.commands())

    def test_install_conflict_tries_all_tracked_containers_in_order(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
                make_container("deblauncher-4", False, 2),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        tried = []

        def simulate(payload):
            tried.append(payload["container"])
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 100,
                    "stdout": "",
                    "stderr": "E: Unmet dependencies.\n",
                },
            }

        self.host.responses["simulate-install"] = simulate
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(create_container=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(
            tried, [PRIMARY_CONTAINER, "deblauncher-2", "deblauncher-4"]
        )
        self.assertNotIn("create-container", self.host.commands())

    def test_install_conflict_creates_smallest_free_container_name(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-3", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host)
        created = {"done": False}
        seen_journal = {}

        def container_info(payload):
            if payload["name"] == "deblauncher-2":
                return {
                    "exists": created["done"],
                    "running": created["done"],
                    "has_label": created["done"],
                    "created": (
                        "2026-12-17T12:00:00Z" if created["done"] else ""
                    ),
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
            seen_journal.update(
                self.store.load().state["pending_operation"] or {}
            )
            created["done"] = True
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        def simulate(payload):
            if payload["container"] == "deblauncher-2":
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 0,
                        "stdout": "Inst gimp (2.10.36-2 amd64 [121.5 MB])\n",
                        "stderr": "",
                    },
                }
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 100,
                    "stdout": "",
                    "stderr": "E: Unmet dependencies.\n",
                },
            }

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": "deblauncher-2",
            "running": True,
            "already_running": False,
        }
        self.host.responses["simulate-install"] = simulate
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["container_name"], "deblauncher-2")
        self.assertIn(
            ("create_container", "deblauncher-2", DEBIAN_IMAGE), prompts.events
        )
        self.assertEqual(seen_journal.get("type"), OP_INSTALL)
        self.assertIn("deblauncher-2", seen_journal.get("created_containers", []))

    def test_install_new_container_start_failure_cleans_up(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        created = {"done": False}

        def container_info(payload):
            return {
                "exists": created["done"],
                "running": False,
                "has_label": created["done"],
                "created": "2026-12-17T12:00:00Z" if created["done"] else "",
                "size": None,
            }

        def create_container(payload):
            created["done"] = True
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = HostBridgeError(
            "start_failed", "Impossible de démarrer le conteneur."
        )
        self.assert_controller_error(
            "start_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertIn(
            {"name": PRIMARY_CONTAINER},
            self.host.calls_for("destroy-container"),
        )
        state = self.store.load().state
        self.assertEqual(state["containers"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_apt_failure_destroys_new_container(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        created = {"done": False}

        def container_info(payload):
            return {
                "exists": created["done"],
                "running": created["done"],
                "has_label": created["done"],
                "created": "2026-12-17T12:00:00Z" if created["done"] else "",
                "size": None,
            }

        def create_container(payload):
            created["done"] = True
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        self.host.responses["container-info"] = container_info
        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": PRIMARY_CONTAINER,
            "running": True,
            "already_running": False,
        }
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "",
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertIn(
            {"name": PRIMARY_CONTAINER},
            self.host.calls_for("destroy-container"),
        )
        state = self.store.load().state
        self.assertEqual(state["containers"], [])
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_apt_failure_keeps_existing_container(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": False,
            "status": "install ok not-installed",
            "version": "",
            "architecture": "",
            "stderr": "",
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertNotIn("destroy-container", self.host.commands())
        state = self.store.load().state
        self.assertEqual(
            [item["name"] for item in state["containers"]], [PRIMARY_CONTAINER]
        )
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_rollback_cleanup_failure_keeps_original_error_and_journal(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"] = install_error_payload()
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
        self.host.responses["uninstall-package"] = HostBridgeError(
            "remove_failed", "Impossible de retirer le paquet après échec."
        )
        error = self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertEqual(error.code, "install_failed")
        state = self.store.load().state
        pending = state["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertEqual(pending.get("package_name"), "gimp")
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_install_existing_package_rejects_older_version(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.9-9")
        self.assert_controller_error(
            "version_rejected",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state["apps"][0]["version"], "2.0-1")
        self.assertEqual(self.work_entries(), [])

    def test_install_repair_app_same_version_routes_to_reinstall(self):
        app = self.gimp_app(
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_UPDATE_INCOMPLETE,
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.0-1")
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        reinstall_calls = self.host.calls_for("install-deb")
        self.assertTrue(reinstall_calls)
        self.assertTrue(reinstall_calls[0]["reinstall"])

    def test_install_routes_tracked_package_to_its_secondary_container(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        app = self.gimp_app(container="deblauncher-2", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=containers))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["app"]["container_name"], "deblauncher-2")
        simulated = self.host.calls_for("simulate-install")
        self.assertTrue(simulated)
        self.assertTrue(
            all(payload["container"] == "deblauncher-2" for payload in simulated)
        )

    def test_install_tracked_package_with_absent_container_fails(self):
        app = self.gimp_app(container="deblauncher-2", version="1.0-1")
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        self.host.configure_container("deblauncher-2", exists=False)
        self.startup_with(base_state(apps=[app], containers=containers))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.assert_controller_error(
            "container_missing",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_install_accepts_all_architecture(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, architecture="all")
        self.host.responses["container-architecture"] = {"architecture": "amd64"}
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["architecture"], "all")

    def test_install_container_architecture_error_is_reported(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["container-architecture"] = HostBridgeError(
            "architecture_failed", "Impossible de lire l'architecture du conteneur."
        )
        self.assert_controller_error(
            "architecture_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])

    def test_install_full_plan_and_scripts_do_not_block(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, has_scripts=True)
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        plans = [event[1] for event in prompts.events if event[0] == "install_plan"]
        self.assertEqual(len(plans), 1)
        plan = plans[0]
        self.assertEqual(plan.package, "gimp")
        self.assertEqual(plan.version, "2.10.36-2")
        self.assertTrue(plan.has_install_scripts)
        self.assertTrue(plan.has_menu_entry)
        self.assertEqual(plan.apt_plan.download_size, "123 MB")
        self.assertEqual(plan.apt_plan.disk_space, "300 MB")
        self.assertIn(
            "libdep",
            [entry.name for entry in plan.apt_plan.dependencies("gimp")],
        )
        self.assertNotIn("no_menu_entry", [event[0] for event in prompts.events])
        self.assertTrue(self.host.calls_for("apt-clean"))

    def test_install_plan_refused_keeps_work_and_no_install(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

    def test_install_no_menu_refused_before_any_installation(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, has_menu=False)
        prompts = FakePrompts(no_menu=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertIn(("no_menu_entry", "gimp", "2.10.36-2"), prompts.events)
        self.assertNotIn("install-deb", self.host.commands())
        self.assertNotIn("install-menu-entry", self.host.commands())
        self.assertEqual(self.store.load().state["apps"], [])
        self.assertEqual(self.work_entries(), [])

    def test_install_mark_manual_failure_rolls_back(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"] = {
            "install": {
                "returncode": 0,
                "stdout": "Setting up gimp\n",
                "stderr": "",
            },
            "mark_manual": {
                "returncode": 1,
                "stdout": "",
                "stderr": "apt-mark failed",
            },
        }
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": True,
            "status": "install ok installed",
            "version": "2.10.36-2",
            "architecture": "amd64",
            "stderr": "",
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertTrue(self.host.calls_for("uninstall-package"))
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])

    def test_install_incomplete_menu_result_rolls_back(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-menu-entry"] = {
            "has_menu_entry": True,
            "desktop_paths": [],
            "icon_paths": [],
            "display_name": "GIMP",
            "hints": ["gimp"],
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.assert_controller_error(
            "menu_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertTrue(self.host.calls_for("uninstall-package"))
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_package_status_unavailable_keeps_installation(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["package-status"] = HostBridgeError(
            "host_error", "Vérification de l'état indisponible."
        )
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        state = self.store.load().state
        self.assertEqual([app["id"] for app in state["apps"]], ["gimp"])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_apt_clean_failure_keeps_installation(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["apt-clean"] = {
            "clean": {"returncode": 1, "stdout": "", "stderr": "clean failed"}
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        state = self.store.load().state
        self.assertEqual([app["id"] for app in state["apps"]], ["gimp"])
        self.assertIsNone(state["pending_operation"])
        self.assertTrue(self.host.calls_for("apt-clean"))

    def test_install_temp_removal_failure_keeps_installation(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["remove-temp-deb"] = HostBridgeError(
            "invalid_path", "Impossible de supprimer le fichier temporaire."
        )
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        state = self.store.load().state
        self.assertEqual([app["id"] for app in state["apps"]], ["gimp"])
        self.assertIsNone(state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertTrue(self.host.calls_for("apt-clean"))

    def test_install_journal_written_before_install_deb(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        response = self.host.responses["install-deb"]
        seen = {}

        def install_deb(payload):
            seen.update(self.store.load().state["pending_operation"] or {})
            return response

        self.host.responses["install-deb"] = install_deb
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(seen.get("type"), OP_INSTALL)
        self.assertEqual(seen.get("container_name"), PRIMARY_CONTAINER)
        self.assertEqual(seen.get("package_name"), "gimp")

    def test_install_updates_timestamps_and_clears_journal(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        app = self.store.load().state["apps"][0]
        self.assertEqual(app["installed_at"], FIXED_TIMESTAMP)
        self.assertEqual(app["updated_at"], FIXED_TIMESTAMP)
        self.assertIsNone(self.store.load().state["pending_operation"])

    def test_install_two_deb_files_successively(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.10.36-2")
        first = self.controller.install_deb(
            self.make_source("gimp.deb"), FakePrompts()
        )
        self.assertEqual(first["status"], "installed")
        configure_install_responses(
            self.host, package="inkscape", version="1.2-2"
        )
        second = self.controller.install_deb(
            self.make_source("inkscape.deb"), FakePrompts()
        )
        self.assertEqual(second["status"], "installed")
        state = self.store.load().state
        self.assertEqual(
            {app["id"]: app["version"] for app in state["apps"]},
            {"gimp": "2.10.36-2", "inkscape": "1.2-2"},
        )
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_prompt_exception_cleans_temp_and_releases_lock(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)

        class FailingPrompts(FakePrompts):
            def confirm_install_plan(self, plan):
                raise RuntimeError("refus inattendu du dialogue")

        with self.assertRaises((ControllerError, RuntimeError)) as context:
            self.controller.install_deb(self.make_source(), FailingPrompts())
        self.assertNotIsInstance(context.exception, NotImplementedError)
        self.assertEqual(self.work_entries(), [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertNotIn("install-deb", self.host.commands())


FIXED_TIMESTAMP = TIMESTAMP_PREFIX + "+00:00"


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

    def test_update_replaces_paths_and_removes_old_files(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        self.host.responses["install-menu-entry"] = {
            "has_menu_entry": True,
            "desktop_paths": [NEW_DESKTOP_PATH],
            "icon_paths": [NEW_ICON_PATH],
            "display_name": "GIMP",
            "hints": ["gimp", "GIMP"],
        }
        result = self.controller.update_app("gimp", self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "updated")
        saved = self.store.load().state["apps"][0]
        self.assertEqual(saved["desktop_entry_paths"], [NEW_DESKTOP_PATH])
        self.assertEqual(saved["icon_paths"], [NEW_ICON_PATH])
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertIn(DESKTOP_PATH, removed)
        self.assertIn(ICON_PATH, removed)
        self.assertNotIn(NEW_DESKTOP_PATH, removed)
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


if __name__ == "__main__":
    unittest.main()
