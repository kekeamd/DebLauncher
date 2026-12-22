# Fichier réalisé avec une assistance IA.
"""Définit le FakeHost strict des tests contrôleur et vérifie le second startup().

Le module fournit `StrictFakeHost`, utilisé directement par
`ControllerTestBase.setUp`. Il valide les payloads, enregistre les délais et
calcule les réponses `container-info` depuis l'état local, sans remplacer
`FakeHost` à l'import.
"""

import copy
import os
import re
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

import test_controller as tc  # noqa: E402

PRIMARY_CONTAINER = tc.PRIMARY_CONTAINER
RUN_SCRIPT = tc.RUN_SCRIPT
base_state = tc.base_state
make_container = tc.make_container


class StrictFakeHost(tc.FakeHost):
    """Assistant hôte simulé, avec validation du contrat et délais."""

    CONTAINER_RE = re.compile(r"^deblauncher(?:-(?:[2-9]|[1-9][0-9]+))?$")
    PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
    ARCH_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
    APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
    IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9._/-]*(?::[A-Za-z0-9._-]+)?$")

    COMMAND_SCHEMAS = {
        "check-prerequisites": ({}, {}),
        "container-info": ({"name": "container"}, {}),
        "list-labeled-containers": ({}, {}),
        "create-container": ({"name": "container"}, {"image": "image"}),
        "start-container": ({"name": "container"}, {}),
        "stop-container": ({"name": "container"}, {}),
        "destroy-container": ({"name": "container"}, {}),
        "container-architecture": ({"name": "container"}, {}),
        "read-deb-metadata": ({"container": "container", "path": "path"}, {}),
        "simulate-install": (
            {"container": "container", "path": "path"},
            {"reinstall": "bool"},
        ),
        "install-deb": (
            {"container": "container", "path": "path", "package": "package"},
            {"reinstall": "bool"},
        ),
        "simulate-uninstall": (
            {"container": "container", "package": "package"},
            {},
        ),
        "uninstall-package": (
            {"container": "container", "package": "package"},
            {},
        ),
        "package-status": (
            {"container": "container", "package": "package"},
            {},
        ),
        "repair-dpkg": (
            {"container": "container", "package": "package"},
            {},
        ),
        "package-files": (
            {"container": "container", "package": "package"},
            {},
        ),
        "apt-clean": ({"container": "container"}, {}),
        "check-disk-space": ({}, {}),
        "remove-temp-deb": ({"path": "path"}, {}),
        "check-app-running": (
            {},
            {"container": "nullable_container", "app_id": "nullable_app_id"},
        ),
        "list-data-folders": ({}, {}),
        "find-data-folders": (
            {},
            {
                "hints": "string_list",
                "reserved": "string_list",
                "before": "nullable_string_list",
            },
        ),
        "delete-data-path": ({"path": "path"}, {}),
        "scan-desktop-entries": ({}, {}),
        "read-desktop-entry": ({"path": "path"}, {}),
        "set-deb-association": ({"enabled": "bool"}, {}),
        "write-desktop-entry": ({"path": "path", "content": "content"}, {}),
        "remove-managed-file": ({"path": "path"}, {}),
        "install-menu-entry": (
            {
                "container": "container",
                "package": "package",
                "version": "version",
                "app_id": "app_id",
                "stable_run_path": "stable_run_path",
            },
            {},
        ),
        "arm-idle-timer": (
            {"container": "container"},
            {"seconds": "int"},
        ),
        "cancel-idle-timer": ({"container": "container"}, {}),
        "idle-stop": ({"container": "container"}, {}),
    }

    def __init__(self):
        super().__init__()
        self.defaults.pop("container-info", None)
        self.call_records = []
        self.state_provider = None
        self.container_overrides = {}
        self.running_overrides = {}

    def configure_container(
        self,
        name,
        running=True,
        exists=True,
        has_label=True,
        created="2026-12-17T10:00:00Z",
        size=None,
    ):
        """Configure une réponse `container-info` explicite."""
        if not isinstance(name, str) or self.CONTAINER_RE.fullmatch(name) is None:
            raise AssertionError("nom de conteneur invalide : %r" % (name,))
        self.container_overrides[name] = {
            "exists": exists,
            "running": running if exists else False,
            "has_label": has_label if exists else False,
            "created": created if exists else "",
            "size": size if exists else None,
        }

    def set_container_running(self, name, running):
        """Force l'état démarré ou arrêté d'un conteneur suivi."""
        if not isinstance(running, bool):
            raise AssertionError("état running invalide : %r" % (running,))
        self.running_overrides[name] = running

    def _valid_version(self, value):
        valid = (
            isinstance(value, str)
            and bool(value)
            and not any(
                character.isspace() or ord(character) < 32
                for character in value
            )
        )
        if not valid:
            return False
        rest = value
        if ":" in rest:
            epoch_text, rest = rest.split(":", 1)
            if not epoch_text.isdigit():
                return False
        if "-" in rest:
            upstream, revision = rest.rsplit("-", 1)
            if not revision:
                return False
        else:
            upstream = rest
        return bool(upstream)

    def _check_value(self, command, key, value, kind):
        label = "%s.%s" % (command, key)
        if kind in ("nullable_container", "nullable_app_id"):
            if value is None:
                return
            kind = "container" if kind == "nullable_container" else "app_id"
        if kind == "container":
            valid = isinstance(value, str) and self.CONTAINER_RE.fullmatch(value)
        elif kind == "app_id":
            valid = isinstance(value, str) and self.APP_ID_RE.fullmatch(value)
        elif kind == "package":
            valid = (
                isinstance(value, str)
                and self.PACKAGE_RE.fullmatch(value)
                and not value.endswith(".")
            )
        elif kind == "version":
            valid = self._valid_version(value)
        elif kind == "image":
            valid = isinstance(value, str) and self.IMAGE_RE.fullmatch(value)
        elif kind == "path":
            valid = (
                isinstance(value, str)
                and value.startswith("/")
                and "\x00" not in value
            )
        elif kind == "stable_run_path":
            valid = (
                isinstance(value, str)
                and value.startswith("/")
                and "\x00" not in value
                and "\n" not in value
            )
        elif kind == "content":
            valid = isinstance(value, str) and bool(value) and "\x00" not in value
        elif kind == "bool":
            valid = isinstance(value, bool)
        elif kind == "int":
            valid = isinstance(value, int) and not isinstance(value, bool)
        elif kind == "nullable_string_list":
            valid = value is None or (
                isinstance(value, list) and all(
                    isinstance(item, str) and "\x00" not in item for item in value
                )
            )
        elif kind == "string_list":
            valid = isinstance(value, list) and all(
                isinstance(item, str) and "\x00" not in item for item in value
            )
        else:
            raise AssertionError("type de validation inconnu : %s" % kind)
        if not valid:
            raise AssertionError("payload %s invalide : %r" % (label, value))

    def _validate_payload(self, command, payload):
        if not isinstance(command, str) or command not in self.COMMAND_SCHEMAS:
            raise AssertionError("commande hôte inattendue : %r" % (command,))
        if not isinstance(payload, dict):
            raise AssertionError(
                "payload hôte invalide pour %s : %r" % (command, payload)
            )
        required, optional = self.COMMAND_SCHEMAS[command]
        allowed = set(required) | set(optional)
        extra = sorted(set(payload) - allowed)
        if extra:
            raise AssertionError(
                "clé(s) hôte inconnue(s) pour %s : %s"
                % (command, ", ".join(extra))
            )
        for key, kind in required.items():
            if key not in payload:
                raise AssertionError(
                    "clé hôte obligatoire absente pour %s : %s"
                    % (command, key)
                )
            self._check_value(command, key, payload[key], kind)
        for key, kind in optional.items():
            if key in payload:
                self._check_value(command, key, payload[key], kind)

    def _default_container_info(self, name):
        """Calcule `container-info` depuis l'état ou une configuration."""
        if name in self.container_overrides:
            return copy.deepcopy(self.container_overrides[name])
        state = self.state_provider() if callable(self.state_provider) else None
        containers = state.get("containers", []) if isinstance(state, dict) else []
        for container in containers:
            if isinstance(container, dict) and container.get("name") == name:
                return {
                    "exists": True,
                    "running": self.running_overrides.get(name, True),
                    "has_label": True,
                    "created": "2026-12-17T10:00:00Z",
                    "size": None,
                }
        return {
            "exists": False,
            "running": False,
            "has_label": False,
            "created": "",
            "size": None,
        }

    def call(self, command, payload=None, timeout=600):
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise AssertionError(
                "payload hôte invalide pour %r : %r" % (command, payload)
            )
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or timeout <= 0
        ):
            raise AssertionError(
                "timeout invalide pour %r : %r" % (command, timeout)
            )
        data = copy.deepcopy(payload)
        self._validate_payload(command, data)
        self.calls.append((command, data))
        self.call_records.append(
            {"command": command, "payload": data, "timeout": timeout}
        )
        source = self.responses.get(command, self.defaults.get(command))
        if source is None and command == "container-info":
            return self._default_container_info(data["name"])
        if source is None:
            raise AssertionError("commande hôte inattendue : %s" % command)
        if callable(source):
            return source(data)
        if isinstance(source, Exception):
            raise source
        return copy.deepcopy(source)

    def timeouts_for(self, command):
        """Renvoie les délais enregistrés pour une commande, dans l'ordre."""
        return [
            record["timeout"]
            for record in self.call_records
            if record["command"] == command
        ]


class FakeHostContractTest(unittest.TestCase):
    """Vérifie le contrat simulé de l'hôte et le suivi des délais."""

    def setUp(self):
        self.host = StrictFakeHost()

    def test_container_info_default_absent_when_no_container(self):
        info = self.host.call("container-info", {"name": PRIMARY_CONTAINER})
        self.assertFalse(info["exists"])
        self.assertFalse(info["running"])
        self.assertFalse(info["has_label"])
        self.assertEqual(info["created"], "")
        self.assertIsNone(info["size"])

    def test_container_info_default_follows_state_and_overrides(self):
        state = base_state(containers=[make_container()])
        self.host.state_provider = lambda: state
        info = self.host.call("container-info", {"name": PRIMARY_CONTAINER})
        self.assertTrue(info["exists"])
        self.assertTrue(info["running"])
        self.assertTrue(info["has_label"])
        self.host.set_container_running(PRIMARY_CONTAINER, False)
        info = self.host.call("container-info", {"name": PRIMARY_CONTAINER})
        self.assertTrue(info["exists"])
        self.assertFalse(info["running"])
        absent = self.host.call("container-info", {"name": "deblauncher-2"})
        self.assertFalse(absent["exists"])
        self.assertFalse(absent["running"])

    def test_configure_container_explicit_override(self):
        self.host.configure_container("deblauncher-2", running=False)
        info = self.host.call("container-info", {"name": "deblauncher-2"})
        self.assertTrue(info["exists"])
        self.assertFalse(info["running"])
        self.assertTrue(info["has_label"])
        self.host.configure_container("deblauncher-3", exists=False)
        absent = self.host.call("container-info", {"name": "deblauncher-3"})
        self.assertFalse(absent["exists"])
        with self.assertRaises(AssertionError):
            self.host.configure_container("deblauncher-1")

    def test_payload_missing_required_key_is_rejected(self):
        cases = [
            ("stop-container", {}),
            ("container-info", {}),
            ("read-deb-metadata", {"container": PRIMARY_CONTAINER}),
            (
                "install-deb",
                {"container": PRIMARY_CONTAINER, "path": "/tmp/a.deb"},
            ),
            ("set-deb-association", {}),
            ("write-desktop-entry", {"path": "/home/user/a.desktop"}),
            ("install-menu-entry", {"container": PRIMARY_CONTAINER}),
        ]
        for command, payload in cases:
            with self.subTest(command=command):
                with self.assertRaises(AssertionError):
                    self.host.call(command, payload)

    def test_payload_unknown_key_is_rejected(self):
        cases = [
            ("check-prerequisites", {"extra": True}),
            ("list-labeled-containers", {"all": True}),
            ("container-info", {"name": PRIMARY_CONTAINER, "force": True}),
            ("destroy-container", {"name": PRIMARY_CONTAINER, "force": True}),
            ("find-data-folders", {"hints": [], "other": []}),
            ("idle-stop", {"container": PRIMARY_CONTAINER, "force": True}),
        ]
        for command, payload in cases:
            with self.subTest(command=command):
                with self.assertRaises(AssertionError):
                    self.host.call(command, payload)

    def test_payload_wrong_types_and_values_are_rejected(self):
        cases = [
            ("container-info", {"name": 123}),
            ("container-info", {"name": "deblauncher-1"}),
            ("container-info", {"name": "../evil"}),
            ("container-architecture", {"name": "Other"}),
            ("remove-temp-deb", {"path": "relative.deb"}),
            ("remove-temp-deb", {"path": "/tmp/evil\x00.deb"}),
            (
                "read-deb-metadata",
                {"container": PRIMARY_CONTAINER, "path": 42},
            ),
            (
                "install-deb",
                {
                    "container": PRIMARY_CONTAINER,
                    "path": "/tmp/a.deb",
                    "package": "BadName",
                },
            ),
            (
                "install-deb",
                {
                    "container": PRIMARY_CONTAINER,
                    "path": "/tmp/a.deb",
                    "package": "gimp.",
                },
            ),
            (
                "install-deb",
                {
                    "container": PRIMARY_CONTAINER,
                    "path": "/tmp/a.deb",
                    "package": "gimp",
                    "reinstall": "yes",
                },
            ),
            (
                "install-menu-entry",
                {
                    "container": PRIMARY_CONTAINER,
                    "package": "gimp",
                    "version": "1.0\n",
                    "app_id": "gimp",
                    "stable_run_path": RUN_SCRIPT,
                },
            ),
            (
                "install-menu-entry",
                {
                    "container": PRIMARY_CONTAINER,
                    "package": "gimp",
                    "version": "1.0",
                    "app_id": "Bad/App",
                    "stable_run_path": RUN_SCRIPT,
                },
            ),
            (
                "install-menu-entry",
                {
                    "container": PRIMARY_CONTAINER,
                    "package": "gimp",
                    "version": "1.0",
                    "app_id": "gimp",
                    "stable_run_path": "relative/run",
                },
            ),
            ("set-deb-association", {"enabled": 1}),
            ("set-deb-association", {"enabled": None}),
            ("find-data-folders", {"hints": "gimp"}),
            ("find-data-folders", {"hints": [1]}),
            ("find-data-folders", {"reserved": [None]}),
            (
                "arm-idle-timer",
                {"container": PRIMARY_CONTAINER, "seconds": True},
            ),
            (
                "arm-idle-timer",
                {"container": PRIMARY_CONTAINER, "seconds": "120"},
            ),
            (
                "write-desktop-entry",
                {"path": "/home/user/a.desktop", "content": 1},
            ),
            (
                "write-desktop-entry",
                {"path": "a.desktop", "content": "[Desktop Entry]\n"},
            ),
            ("check-app-running", {"app_id": "Bad Id"}),
            ("create-container", {"name": PRIMARY_CONTAINER, "image": "bad image"}),
        ]
        for command, payload in cases:
            with self.subTest(command=command, payload=payload):
                with self.assertRaises(AssertionError):
                    self.host.call(command, payload)

    def test_payload_not_dict_or_unknown_command_is_rejected(self):
        with self.assertRaises(AssertionError):
            self.host.call("check-prerequisites", ["x"])
        with self.assertRaises(AssertionError):
            self.host.call("unknown-command", {})

    def test_invalid_version_values_are_rejected(self):
        for value in ("abc:1.0", ":1.0", "-1", "1.0-", "1.0 beta"):
            with self.subTest(value=value), self.assertRaises(AssertionError):
                self.host.call(
                    "install-menu-entry",
                    {
                        "container": PRIMARY_CONTAINER,
                        "package": "gimp",
                        "version": value,
                        "app_id": "gimp",
                        "stable_run_path": RUN_SCRIPT,
                    },
                )

    def test_timeout_is_recorded_per_command(self):
        self.host.responses["check-app-running"] = {
            "running": False,
            "references": [],
        }
        self.host.call("container-info", {"name": PRIMARY_CONTAINER}, timeout=30)
        self.host.call("check-app-running", {}, timeout=12.5)
        self.host.call("container-info", {"name": PRIMARY_CONTAINER})
        self.assertEqual(self.host.timeouts_for("container-info"), [30, 600])
        self.assertEqual(self.host.timeouts_for("check-app-running"), [12.5])
        self.assertEqual(self.host.timeouts_for("missing"), [])
        self.assertEqual(
            self.host.call_records[0],
            {
                "command": "container-info",
                "payload": {"name": PRIMARY_CONTAINER},
                "timeout": 30,
            },
        )

    def test_invalid_timeout_is_rejected(self):
        for timeout in (0, -1, True, "600", None):
            with self.subTest(timeout=timeout):
                with self.assertRaises(AssertionError):
                    self.host.call(
                        "container-info",
                        {"name": PRIMARY_CONTAINER},
                        timeout=timeout,
                    )

    def test_invalid_call_is_not_recorded(self):
        with self.assertRaises(AssertionError):
            self.host.call("container-info", {"name": "invalid"})
        self.assertEqual(self.host.calls, [])
        self.assertEqual(self.host.call_records, [])

    def test_set_deb_association_default_follows_payload(self):
        self.assertEqual(
            self.host.call("set-deb-association", {"enabled": True}),
            {"enabled": True},
        )
        self.assertEqual(
            self.host.call("set-deb-association", {"enabled": False}),
            {"enabled": False},
        )


class SecondStartupCallTest(tc.ControllerTestBase):
    """Vérifie les appels hôtes du second startup(), sans nouvelle demande."""

    def test_second_startup_uses_only_read_commands(self):
        state = base_state()
        state["settings"]["deb_association_prompted"] = True
        self.startup_with(state)
        report = self.controller.startup()
        self.assertFalse(report.show_association_prompt)
        self.assertEqual(self.host.calls_for("set-deb-association"), [])
        self.assertTrue(
            set(self.host.commands())
            <= {
                "container-info",
                "list-labeled-containers",
                "scan-desktop-entries",
                "check-app-running",
            }
        )
        self.assertEqual(
            self.host.calls_for("set-deb-association"),
            [],
        )


if __name__ == "__main__":
    unittest.main()
