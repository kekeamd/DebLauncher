# Fichier réalisé avec une assistance IA.
"""Tests complémentaires du contrôleur : installation et mise à jour.

Ces tests couvrent la section L du cahier des charges, en complément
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
    MIN_FREE_DISK_BYTES,
    OP_INSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_CONTAINER_MISSING,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.locks import OperationLock  # noqa: E402

DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png"
NEW_ICON_PATH = "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.svg"
OLD_TIME = "2026-01-01T00:00:00+00:00"


def install_error_payload(stderr="dpkg: error\n"):
    return {
        "install": {"returncode": 100, "stdout": "", "stderr": stderr},
        "mark_manual": None,
    }


class ChoicePrompts(FakePrompts):
    """Confirmations de création de conteneur données dans l'ordre."""

    def __init__(self, create_answers, **kwargs):
        super().__init__(**kwargs)
        self.create_answers = list(create_answers)

    def confirm_create_container(self, container_name, image):
        self.events.append(("create_container", container_name, image))
        return self.create_answers.pop(0) if self.create_answers else False


def enable_container_creation(host):
    """Configure le faux hôte pour créer et démarrer un conteneur."""
    host.responses["create-container"] = lambda payload: {
        "name": payload["name"],
        "image": payload["image"],
        "created": True,
    }
    host.responses["start-container"] = lambda payload: {
        "name": payload["name"],
        "running": True,
        "already_running": False,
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

    def test_install_recreates_absent_registered_primary_after_consent(self):
        state = base_state(containers=[make_container()])
        self.startup_with(state)
        self.host.configure_container(PRIMARY_CONTAINER, exists=False)
        configure_install_responses(self.host)

        def create_container(payload):
            self.host.configure_container(
                payload["name"], exists=True, running=True
            )
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": PRIMARY_CONTAINER,
            "running": True,
            "already_running": False,
        }
        prompts = FakePrompts()
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "installed")
        self.assertIn(
            ("create_container", PRIMARY_CONTAINER, DEBIAN_IMAGE),
            prompts.events,
        )
        self.assertEqual(
            self.host.calls_for("create-container"),
            [{"name": PRIMARY_CONTAINER, "image": DEBIAN_IMAGE}],
        )
        saved = self.store.load().state
        self.assertEqual(
            saved["containers"],
            [make_container(PRIMARY_CONTAINER, True, 0)],
        )

    def test_install_recreates_primary_when_all_tracked_containers_are_absent(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        self.host.configure_container(PRIMARY_CONTAINER, exists=False)
        self.host.configure_container("deblauncher-2", exists=False)
        configure_install_responses(self.host)

        def create_container(payload):
            self.host.configure_container(
                payload["name"], exists=True, running=True
            )
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        self.host.responses["create-container"] = create_container
        self.host.responses["start-container"] = {
            "name": PRIMARY_CONTAINER,
            "running": True,
            "already_running": False,
        }
        result = self.controller.install_deb(
            self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "installed")
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        self.assertEqual(
            self.host.calls_for("create-container"),
            [{"name": PRIMARY_CONTAINER, "image": DEBIAN_IMAGE}],
        )

    def test_install_primary_recreation_refused_keeps_state_intact(self):
        app = self.gimp_app(
            status=STATUS_NEEDS_REPAIR,
            reason=REPAIR_CONTAINER_MISSING,
        )
        state = base_state(apps=[app], containers=[make_container()])
        self.startup_with(state)
        self.host.configure_container(PRIMARY_CONTAINER, exists=False)
        before = self.store.load().state
        configure_install_responses(self.host)
        prompts = FakePrompts(create_container=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertIn(
            ("create_container", PRIMARY_CONTAINER, DEBIAN_IMAGE),
            prompts.events,
        )
        self.assertNotIn("create-container", self.host.commands())
        self.assertNotIn("start-container", self.host.commands())
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.store.load().state, before)
        self.assertEqual(self.work_entries(), [])

    def test_install_failure_after_primary_recreation_keeps_record(self):
        state = base_state(containers=[make_container()])
        self.startup_with(state)
        self.host.configure_container(PRIMARY_CONTAINER, exists=False)
        configure_install_responses(self.host)

        def create_container(payload):
            self.host.configure_container(
                payload["name"], exists=True, running=True
            )
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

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
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": PRIMARY_CONTAINER}],
        )
        saved = self.store.load().state
        self.assertEqual(
            saved["containers"],
            [make_container(PRIMARY_CONTAINER, True, 0)],
        )
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_primary_creation_refused_when_disk_full(self):
        state = base_state(containers=[])
        self.startup_with(state)
        configure_install_responses(self.host)
        self.host.responses["check-disk-space"] = {
            "path": "/var/lib/containers/storage",
            "free_bytes": MIN_FREE_DISK_BYTES - 1,
            "total_bytes": 10 * 1024 ** 3,
        }
        prompts = FakePrompts()
        error = self.assert_controller_error(
            "disk_full",
            lambda: self.controller.install_deb(self.make_source(), prompts),
        )
        self.assertEqual(error.code, "disk_full")
        self.assertNotIn(
            "create_container", [event[0] for event in prompts.events]
        )
        self.assertNotIn("create-container", self.host.commands())
        self.assertNotIn("install-deb", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_fallback_creation_refused_when_disk_full(self):
        state = base_state(containers=[make_container()])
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
        self.host.responses["check-disk-space"] = {
            "path": "/var/lib/containers/storage",
            "free_bytes": MIN_FREE_DISK_BYTES - 1,
            "total_bytes": 10 * 1024 ** 3,
        }
        prompts = FakePrompts()
        self.assert_controller_error(
            "disk_full",
            lambda: self.controller.install_deb(self.make_source(), prompts),
        )
        self.assertNotIn(
            "create_container", [event[0] for event in prompts.events]
        )
        self.assertNotIn("create-container", self.host.commands())
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(
            [item["name"] for item in self.store.load().state["containers"]],
            [PRIMARY_CONTAINER],
        )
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
        self.assertEqual(
            [payload["container"] for payload in calls],
            [PRIMARY_CONTAINER],
        )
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
                    [
                        payload["container"]
                        for payload in self.host.calls_for("simulate-install")
                    ],
                    [PRIMARY_CONTAINER],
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
            [
                payload["container"]
                for payload in self.host.calls_for("simulate-install")
            ],
            [PRIMARY_CONTAINER],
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

    def test_install_plan_that_removes_existing_package_falls_back_to_new_container(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0")
        state = base_state(
            apps=[app], containers=[make_container(PRIMARY_CONTAINER, True, 0)]
        )
        self.startup_with(state)
        configure_install_responses(self.host, package="newpkg", version="1.0")
        created = {"done": False}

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
            created["done"] = True
            return {
                "name": payload["name"],
                "image": payload["image"],
                "created": True,
            }

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 0,
                        "stdout": (
                            "Remv gimp [1.0]\n"
                            "Inst newpkg (1.0 amd64 [1.0 kB])\n"
                        ),
                        "stderr": "",
                    },
                }
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 0,
                    "stdout": "Inst newpkg (1.0 amd64 [1.0 kB])\n",
                    "stderr": "",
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
        self.assertEqual(
            [
                payload["container"]
                for payload in self.host.calls_for("simulate-install")
            ],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )
        installed_in = [
            payload["container"]
            for payload in self.host.calls_for("install-deb")
        ]
        self.assertEqual(installed_in, ["deblauncher-2"])
        saved = self.store.load().state
        kept = [
            item for item in saved["apps"]
            if item.get("package_name") == "gimp"
        ]
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["container_name"], PRIMARY_CONTAINER)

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
        self.assertEqual(self.host.calls_for("arm-idle-timer"), [])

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

    def test_install_tries_next_container_after_architecture_mismatch(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )
        self.startup_with(state)
        configure_install_responses(self.host, architecture="amd64")
        architectures = {
            PRIMARY_CONTAINER: "arm64",
            "deblauncher-2": "amd64",
        }
        self.host.responses["container-architecture"] = lambda payload: {
            "architecture": architectures[payload["name"]]
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["container_name"], "deblauncher-2")
        self.assertEqual(
            [
                payload["container"]
                for payload in self.host.calls_for("simulate-install")
            ],
            ["deblauncher-2"],
        )

    def test_install_cancel_after_fallback_destroys_all_created_containers(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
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

        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "image": payload["image"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["simulate-install"] = simulate
        prompts = FakePrompts(install_plan=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_conflict_refused_after_new_primary_destroys_it(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        enable_container_creation(self.host)
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Unmet dependencies. Try 'apt --fix-broken install'.\n",
            },
        }
        prompts = ChoicePrompts([True, False])
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": PRIMARY_CONTAINER}],
        )
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_no_menu_refused_after_new_primary_destroys_it(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host, has_menu=False)
        enable_container_creation(self.host)
        prompts = ChoicePrompts([True], no_menu=False)
        result = self.controller.install_deb(self.make_source(), prompts)
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": PRIMARY_CONTAINER}],
        )
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_conflict_refused_after_new_primary_cleanup_failure(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        enable_container_creation(self.host)
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Unmet dependencies.\n",
            },
        }
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        self.assert_controller_error(
            "cleanup_failed",
            lambda: self.controller.install_deb(
                self.make_source(), ChoicePrompts([True, False])
            ),
        )
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": PRIMARY_CONTAINER}],
        )

    def test_install_new_fallback_container_architecture_mismatch_cleans_up(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        enable_container_creation(self.host)

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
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

        def architecture(payload):
            return {
                "architecture": (
                    "arm64"
                    if payload["name"] == "deblauncher-2"
                    else "amd64"
                )
            }

        self.host.responses["simulate-install"] = simulate
        self.host.responses["container-architecture"] = architecture
        self.assert_controller_error(
            "architecture_mismatch",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER],
        )
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_new_fallback_container_simulation_failure_cleans_up(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        enable_container_creation(self.host)

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
                    },
                }
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 100,
                    "stdout": "",
                    "stderr": "E: No space left on device\n",
                },
            }

        self.host.responses["simulate-install"] = simulate
        self.assert_controller_error(
            "simulation_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": "deblauncher-2"}],
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER],
        )
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_error_after_fallback_destroys_all_created_containers(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
                    },
                }
            return {
                "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                "simulate": {
                    "returncode": 100,
                    "stdout": "",
                    "stderr": "E: No space left on device\n",
                },
            }

        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "image": payload["image"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["simulate-install"] = simulate
        self.assert_controller_error(
            "simulation_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        destroyed = {
            payload["name"]
            for payload in self.host.calls_for("destroy-container")
        }
        self.assertEqual(destroyed, {PRIMARY_CONTAINER, "deblauncher-2"})
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_cancel_cleanup_failure_keeps_journal_and_can_resume(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        self.assert_controller_error(
            "cleanup_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts(install_plan=False)
            ),
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER]
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertIn(PRIMARY_CONTAINER, pending["created_containers"])
        self.assertEqual(self.work_entries(), [])
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])

    def test_install_cancel_cleanup_failure_resumes_when_package_status_returncode_one(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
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

        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "image": payload["image"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["simulate-install"] = simulate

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
        self.assert_controller_error(
            "cleanup_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts(install_plan=False)
            ),
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]], ["deblauncher-2"]
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertEqual(pending["package_name"], "gimp")
        self.assertEqual(pending["created_containers"], ["deblauncher-2"])
        self.host.responses["package-status"] = {
            "returncode": 1,
            "installed": False,
            "status": "",
            "version": "",
            "architecture": "",
            "stderr": "dpkg-query: no packages found matching gimp\n",
        }
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("destroy-container"), [{"name": "deblauncher-2"}]
        )
        self.assertNotIn("uninstall-package", self.host.commands())
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])

    def test_install_rollback_absent_package_destroy_failure_resumes_with_returncode_one(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = {
            "returncode": 1,
            "installed": False,
            "status": "",
            "version": "",
            "architecture": "",
            "stderr": "dpkg-query: no packages found matching gimp\n",
        }
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state
        self.assertEqual(
            [item["name"] for item in saved["containers"]], [PRIMARY_CONTAINER]
        )
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["type"], OP_INSTALL)
        self.assertEqual(pending["package_name"], "gimp")
        self.assertEqual(pending["created_containers"], [PRIMARY_CONTAINER])
        self.assertNotIn("uninstall-package", self.host.commands())
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertTrue(report.resumed_operation)
        self.assertEqual(
            self.host.calls_for("destroy-container"),
            [{"name": PRIMARY_CONTAINER}],
        )
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_rollback_new_container_destroyed_clears_journal(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        self.host.responses["create-container"] = lambda payload: {
            "name": payload["name"],
            "created": True,
        }
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = {
            "returncode": 0,
            "installed": False,
            "status": "install ok unpacked",
            "version": "2.10.36-2",
            "architecture": "amd64",
            "stderr": "",
        }
        self.host.responses["repair-dpkg"] = {
            "configure": {"returncode": 0, "stdout": "", "stderr": ""},
            "fix": {"returncode": 0, "stdout": "", "stderr": ""},
            "status": {
                "returncode": 1,
                "installed": False,
                "status": "",
                "version": "",
                "architecture": "",
                "stderr": "",
            },
        }
        self.host.responses["uninstall-package"] = HostBridgeError(
            "remove_failed", "Impossible de retirer le paquet après échec."
        )
        self.host.responses["destroy-container"] = lambda payload: {
            "name": payload["name"],
            "removed": True,
            "already_absent": False,
        }
        self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        saved = self.store.load().state
        self.assertEqual(saved["containers"], [])
        self.assertIsNone(saved["pending_operation"])
        self.assertEqual(self.work_entries(), [])
        self.host.calls.clear()
        report = self.controller.startup()
        self.assertFalse(report.resumed_operation)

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

    def test_install_plan_refused_cleans_work_and_no_install(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        result = self.controller.install_deb(
            self.make_source(), FakePrompts(install_plan=False)
        )
        self.assertEqual(result["status"], "cancelled")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(
            self.host.calls_for("apt-clean"),
            [{"container": PRIMARY_CONTAINER}],
        )
        self.assertEqual(self.work_entries(), [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())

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

    def test_install_no_visible_menu_entry_succeeds_with_warning(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-menu-entry"] = {
            "has_menu_entry": False,
            "desktop_paths": [],
            "icon_paths": [],
            "display_name": "gimp",
            "hints": ["gimp"],
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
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
        self.assertNotIn("uninstall-package", self.host.commands())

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

    def test_install_state_write_failure_after_menu_rolls_back(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        original_save = self.controller._save
        failed = {"done": False}

        def failing_save():
            pending = self.controller.state.get("pending_operation") or {}
            if pending.get("created_paths") and not failed["done"]:
                failed["done"] = True
                raise OSError("disque plein")
            return original_save()

        self.controller._save = failing_save
        error = self.assert_controller_error(
            "state_write_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertEqual(error.code, "state_write_failed")
        self.assertTrue(self.host.calls_for("uninstall-package"))
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(removed, {DESKTOP_PATH, ICON_PATH})
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertEqual(self.work_entries(), [])

    def test_install_final_state_write_failure_rolls_back(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        original_save = self.controller._save
        failed = {"done": False}

        def failing_save():
            state = self.controller.state
            if (
                state.get("apps")
                and state.get("pending_operation") is None
                and not failed["done"]
            ):
                failed["done"] = True
                raise OSError("disque plein")
            return original_save()

        self.controller._save = failing_save
        error = self.assert_controller_error(
            "state_write_failed",
            lambda: self.controller.install_deb(self.make_source(), FakePrompts()),
        )
        self.assertEqual(error.code, "state_write_failed")
        self.assertTrue(self.host.calls_for("uninstall-package"))
        removed = {
            payload["path"]
            for payload in self.host.calls_for("remove-managed-file")
        }
        self.assertEqual(removed, {DESKTOP_PATH, ICON_PATH})
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])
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

        with self.assertRaises(RuntimeError) as context:
            self.controller.install_deb(self.make_source(), FailingPrompts())
        self.assertEqual(str(context.exception), "refus inattendu du dialogue")
        self.assertEqual(self.work_entries(), [])
        state = self.store.load().state
        self.assertEqual(state["apps"], [])
        self.assertIsNone(state["pending_operation"])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertNotIn("install-deb", self.host.commands())

    def test_install_arms_idle_timer_for_used_container(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )
        self.assertEqual(
            self.host.calls_for("check-app-running")[-1],
            {"container": PRIMARY_CONTAINER},
        )

    def test_install_skips_idle_timer_when_reference_exists(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["check-app-running"] = {
            "running": True,
            "references": [{"pid": 42, "container": PRIMARY_CONTAINER}],
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(self.host.calls_for("arm-idle-timer"), [])

    def test_install_timer_error_does_not_fail_operation(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["arm-idle-timer"] = HostBridgeError(
            "timer_failed", "Impossible d'armer la minuterie."
        )
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(
            result["warnings"],
            [
                "The automatic stop of container deblauncher could not be scheduled."
            ],
        )

    def test_update_arms_idle_timer_for_used_container(self):
        app = make_app(app_id="gimp", package="gimp", version="1.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "updated")
        self.assertEqual(
            self.host.calls_for("arm-idle-timer"),
            [{"container": PRIMARY_CONTAINER}],
        )

    def test_install_fallback_refuses_tracked_container_without_label(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )

        def container_info(payload):
            if payload["name"] == "deblauncher-2":
                return {
                    "exists": True,
                    "running": True,
                    "has_label": False,
                    "created": "2026-12-17T10:00:00Z",
                    "size": None,
                }
            return {
                "exists": True,
                "running": True,
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        self.startup_with(state)
        configure_install_responses(self.host)
        self.host.responses["container-info"] = container_info
        self.host.responses["simulate-install"] = {
            "update": {"returncode": 0, "stdout": "Hit:1\n", "stderr": ""},
            "simulate": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: Unmet dependencies.\n",
            },
        }
        error = self.assert_controller_error(
            "container_not_owned",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(error.code, "container_not_owned")
        self.assertNotIn("install-deb", self.host.commands())
        self.assertEqual(self.work_entries(), [])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertEqual(
            [item["name"] for item in saved["containers"]],
            [PRIMARY_CONTAINER, "deblauncher-2"],
        )

    def test_install_fallback_starts_stopped_tracked_container(self):
        state = base_state(
            containers=[
                make_container(PRIMARY_CONTAINER, True, 0),
                make_container("deblauncher-2", False, 1),
            ]
        )

        def container_info(payload):
            if payload["name"] == "deblauncher-2":
                return {
                    "exists": True,
                    "running": False,
                    "has_label": True,
                    "created": "2026-12-17T10:00:00Z",
                    "size": None,
                }
            return {
                "exists": True,
                "running": True,
                "has_label": True,
                "created": "2026-12-17T10:00:00Z",
                "size": None,
            }

        def simulate(payload):
            if payload["container"] == PRIMARY_CONTAINER:
                return {
                    "update": {
                        "returncode": 0,
                        "stdout": "Hit:1\n",
                        "stderr": "",
                    },
                    "simulate": {
                        "returncode": 100,
                        "stdout": "",
                        "stderr": "E: Unmet dependencies.\n",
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

        self.startup_with(state)
        configure_install_responses(self.host)
        self.host.responses["container-info"] = container_info
        self.host.responses["simulate-install"] = simulate
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["container_name"], "deblauncher-2")
        self.assertNotIn("create-container", self.host.commands())
        calls = self.host.calls
        start_index = next(
            index
            for index, (command, payload) in enumerate(calls)
            if command == "start-container"
            and payload.get("name") == "deblauncher-2"
        )
        simulate_index = next(
            index
            for index, (command, payload) in enumerate(calls)
            if command == "simulate-install"
            and payload.get("container") == "deblauncher-2"
        )
        self.assertLess(start_index, simulate_index)
        self.assertEqual(
            self.store.load().state["apps"][0]["container_name"],
            "deblauncher-2",
        )

    def test_install_rejects_invalid_metadata_fields(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        before = self.store.load().state
        valid = {
            "package": "gimp",
            "version": "2.10.36-2",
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
                    lambda: self.controller.install_deb(
                        self.make_source(), FakePrompts()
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

    def test_install_rollback_tolerates_package_status_host_error(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"] = install_error_payload()
        self.host.responses["package-status"] = HostBridgeError(
            "host_error", "panne"
        )
        error = self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(error.code, "install_failed")
        self.assertNotIn("uninstall-package", self.host.commands())
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertEqual(self.work_entries(), [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])

    def test_install_rollback_tolerates_repair_dpkg_host_error(self):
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
        self.host.responses["repair-dpkg"] = HostBridgeError(
            "host_error", "panne"
        )
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        error = self.assert_controller_error(
            "install_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(error.code, "install_failed")
        self.assertTrue(self.host.calls_for("uninstall-package"))
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertEqual(self.work_entries(), [])
        saved = self.store.load().state
        self.assertEqual(saved["apps"], [])
        self.assertIsNone(saved["pending_operation"])

    def test_install_rollback_keeps_journal_when_cleanup_commands_fail(self):
        self.startup_with(base_state(containers=[]))
        configure_install_responses(self.host)
        created = {"done": False}

        def container_info(payload):
            return {
                "exists": created["done"],
                "running": created["done"],
                "has_label": created["done"],
                "created": (
                    "2026-12-17T12:00:00Z" if created["done"] else ""
                ),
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
        self.host.responses["start-container"] = lambda payload: {
            "name": payload["name"],
            "running": True,
            "already_running": False,
        }
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }
        self.host.responses["remove-managed-file"] = HostBridgeError(
            "remove_failed", "Impossible de supprimer le fichier."
        )
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "Impossible de supprimer le conteneur."
        )
        original_save = self.controller._save
        failed = {"done": False}

        def failing_save():
            state = self.controller.state
            if (
                state.get("apps")
                and state.get("pending_operation") is None
                and not failed["done"]
            ):
                failed["done"] = True
                raise OSError("disque plein")
            return original_save()

        self.controller._save = failing_save
        error = self.assert_controller_error(
            "state_write_failed",
            lambda: self.controller.install_deb(
                self.make_source(), FakePrompts()
            ),
        )
        self.assertEqual(error.code, "state_write_failed")
        saved = self.store.load().state
        pending = saved["pending_operation"]
        self.assertIsNotNone(pending)
        self.assertEqual(pending["created_paths"], [DESKTOP_PATH, ICON_PATH])
        self.assertEqual(pending["created_containers"], [PRIMARY_CONTAINER])
        self.assertFalse(OperationLock(self.data_dir).is_locked_by_other())
        self.assertEqual(self.work_entries(), [])


class InstallDataFoldersTest(InstallUpdateBase):
    """Relève les dossiers XDG avant une installation neuve."""

    def test_install_records_folders_before_and_lists_before_install(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        before = [
            "/home/user/.config/existant",
            "/home/user/.local/state/existant",
        ]
        self.host.responses["list-data-folders"] = {"paths": before}
        result = self.controller.install_deb(
            self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "installed")
        self.assertEqual(result["app"]["data_folders_before"], before)
        saved = self.store.load().state
        self.assertEqual(saved["apps"][0]["data_folders_before"], before)
        commands = self.host.commands()
        self.assertLess(
            commands.index("list-data-folders"),
            commands.index("install-deb"),
        )

    def test_install_succeeds_without_field_when_list_fails_or_is_too_long(self):
        for response in (
            HostBridgeError("host_error", "Impossible de lister les dossiers."),
            {"paths": None, "too_many": True},
        ):
            with self.subTest(response=response):
                self.controller = self.controller.__class__(
                    store=self.store,
                    host=self.host,
                    data_dir=self.data_dir,
                    clock=lambda: __import__("datetime").datetime(
                        2026, 12, 17, 12, 0, 0, tzinfo=__import__("datetime").timezone.utc
                    ),
                )
                self.host.calls.clear()
                self.host.responses.clear()
                self.startup_with(base_state(containers=[make_container()]))
                configure_install_responses(self.host)
                self.host.responses["list-data-folders"] = response
                result = self.controller.install_deb(
                    self.make_source(), FakePrompts()
                )
                self.assertEqual(result["status"], "installed")
                self.assertNotIn("data_folders_before", result["app"])
                self.assertNotIn(
                    "data_folders_before",
                    self.store.load().state["apps"][0],
                )
                self.host.responses.clear()

    def test_update_keeps_folders_before_without_new_list(self):
        before = ["/home/user/.config/existant"]
        app = make_app(
            app_id="gimp",
            package="gimp",
            version="1.0-1",
            data_folders_before=before,
        )
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.1-1")
        result = self.controller.update_app(
            "gimp", self.make_source(), FakePrompts()
        )
        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["app"]["data_folders_before"], before)
        self.assertEqual(
            self.store.load().state["apps"][0]["data_folders_before"], before
        )
        self.assertEqual(self.host.calls_for("list-data-folders"), [])

    def test_adoption_does_not_create_folders_before(self):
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
                    "path": DESKTOP_PATH,
                    "container": "deblauncher-2",
                    "package": "gimp",
                    "version": "1.0-1",
                    "name": "GIMP",
                    "try_exec": RUN_SCRIPT,
                    "exec": RUN_SCRIPT
                    + " --container deblauncher-2 --app-id gimp -- gimp",
                }
            ]
        }
        self.controller.startup()
        self.host.responses["container-info"] = {
            "exists": True,
            "running": False,
            "has_label": True,
            "created": "2026-12-17T10:00:00Z",
            "size": "1.2 GB",
        }
        result = self.controller.adopt_container("deblauncher-2")
        self.assertNotIn("data_folders_before", result["apps"][0])
        self.assertNotIn(
            "data_folders_before",
            self.store.load().state["apps"][0],
        )


FIXED_TIMESTAMP = TIMESTAMP_PREFIX + "+00:00"


if __name__ == "__main__":
    unittest.main()
