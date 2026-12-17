# Fichier réalisé avec une assistance IA.
"""Tests transverses de parité, de contrat hôte et d'isolation des outils."""

import ast
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import constants, desktop  # noqa: E402

HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")
RUN_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-run")
CONTROLLER_PATH = os.path.join(ROOT, "src", "deblauncher", "controller.py")
CONTROLLER_TEST_PATHS = (
    os.path.join(ROOT, "tests", "test_controller.py"),
    os.path.join(ROOT, "tests", "test_controller_critical.py"),
    os.path.join(ROOT, "tests", "test_controller_extra.py"),
    os.path.join(ROOT, "tests", "test_controller_fakehost.py"),
    os.path.join(ROOT, "tests", "test_controller_lifecycle.py"),
    os.path.join(ROOT, "tests", "test_controller_install_update.py"),
    os.path.join(ROOT, "tests", "test_controller_uninstall_repair_removeall.py"),
    os.path.join(ROOT, "tests", "test_controller_update.py"),
    os.path.join(ROOT, "tests", "test_controller_removeall.py"),
    os.path.join(ROOT, "tests", "test_final_verification.py"),
)
# Jetons à trait d'union présents dans les tests mais qui ne sont pas des
# commandes hôte. Toute nouvelle valeur ici doit rester volontairement listée.
TEST_NON_COMMAND_TOKENS = {
    "deblauncher-host",
    "deblauncher-run",
    "gimp-data",
    "old-plugin",
    "unknown-command",
}
NO_ARGUMENT_COMMANDS = {
    "check-prerequisites",
    "check-disk-space",
    "list-labeled-containers",
    "check-app-running",
    "find-data-folders",
    "scan-desktop-entries",
}
EXPECTED_COMMANDS = {
    "check-prerequisites",
    "container-info",
    "list-labeled-containers",
    "create-container",
    "start-container",
    "stop-container",
    "destroy-container",
    "container-architecture",
    "read-deb-metadata",
    "simulate-install",
    "install-deb",
    "simulate-uninstall",
    "uninstall-package",
    "package-status",
    "repair-dpkg",
    "package-files",
    "apt-clean",
    "check-disk-space",
    "remove-temp-deb",
    "check-app-running",
    "find-data-folders",
    "delete-data-path",
    "scan-desktop-entries",
    "read-desktop-entry",
    "set-deb-association",
    "write-desktop-entry",
    "remove-managed-file",
    "install-menu-entry",
    "arm-idle-timer",
    "cancel-idle-timer",
    "idle-stop",
}


def load_script(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def proc(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class ParityExtraTest(unittest.TestCase):
    def setUp(self):
        self.host = load_script("deblauncher_host_contract_extra", HOST_SCRIPT)
        self.runner = load_script("deblauncher_run_contract_extra", RUN_SCRIPT)

    def test_constants_and_regex_parity(self):
        self.assertEqual(
            self.host.CONTAINER_LABEL,
            self.runner.CONTAINER_LABEL,
        )
        self.assertEqual(self.host.CONTAINER_LABEL, constants.CONTAINER_LABEL)
        self.assertEqual(self.host.DEBIAN_IMAGE, constants.DEBIAN_IMAGE)
        self.assertEqual(self.host.DESKTOP_KEYS, constants.DESKTOP_KEYS)
        regexes = (
            (self.host.CONTAINER_NAME_RE, constants.CONTAINER_NAME_RE),
            (self.runner.CONTAINER_NAME_RE, constants.CONTAINER_NAME_RE),
            (self.host.PACKAGE_NAME_RE, constants.PACKAGE_NAME_RE),
            (self.host.ARCH_RE, constants.ARCHITECTURE_RE),
            (self.host.APP_ID_RE, desktop.APP_ID_RE),
            (self.runner.APP_ID_RE, desktop.APP_ID_RE),
        )
        for actual, expected in regexes:
            with self.subTest(actual=actual.pattern):
                self.assertEqual(actual.pattern, expected.pattern)
                self.assertEqual(actual.flags, expected.flags)
        for name in (
            "DEFAULT_IDLE_SECONDS",
            "MIN_IDLE_SECONDS",
            "MAX_IDLE_SECONDS",
        ):
            with self.subTest(name=name):
                expected = getattr(constants, name)
                self.assertEqual(getattr(self.host, name), expected)
                self.assertEqual(getattr(self.runner, name), expected)

    def test_container_and_app_id_regex_behave_identically(self):
        containers = (
            "deblauncher",
            "deblauncher-2",
            "deblauncher-10",
            "deblauncher-1",
            "deblauncher-0",
            "deblauncher-02",
            "deblauncher-",
            "deblauncher\n",
            "DebLauncher",
            "",
            None,
        )
        for value in containers:
            with self.subTest(value=value):
                expected = (
                    isinstance(value, str)
                    and constants.CONTAINER_NAME_RE.fullmatch(value) is not None
                )
                self.assertEqual(constants.is_valid_container_name(value), expected)
                self.assertEqual(
                    self.host.CONTAINER_NAME_RE.fullmatch(value) is not None
                    if isinstance(value, str)
                    else False,
                    expected,
                )
                self.assertEqual(
                    self.runner.CONTAINER_NAME_RE.fullmatch(value) is not None
                    if isinstance(value, str)
                    else False,
                    expected,
                )
        for value in ("gimp", "gimp-2", "lib_gtk", "2gis", "GIMP", "a b", "gimp\n"):
            with self.subTest(app_id=value):
                expected = desktop.APP_ID_RE.fullmatch(value) is not None
                self.assertEqual(
                    self.host.APP_ID_RE.fullmatch(value) is not None, expected
                )
                self.assertEqual(
                    self.runner.APP_ID_RE.fullmatch(value) is not None, expected
                )
        with self.assertRaises(self.host.HostError):
            self.host._validate_container("deblauncher\n")
        with self.assertRaises(self.host.HostError):
            self.host._validate_app_id("gimp\n")
        with self.assertRaises(desktop.DesktopError):
            desktop.desktop_filename("gimp\n")

    def test_idle_seconds_bounds_behavior_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            state_path = os.path.join(directory, "state.json")
            with mock.patch.dict(
                os.environ, {"DEBLAUNCHER_DATA_DIR": directory}
            ):
                for value, expected in (
                    (-5, 30),
                    (0, 30),
                    (29, 30),
                    (30, 30),
                    (120, 120),
                    (3600, 3600),
                    (3601, 3600),
                    (True, 120),
                    ("60", 120),
                    (None, 120),
                ):
                    with self.subTest(value=value):
                        with open(state_path, "w", encoding="utf-8") as handle:
                            json.dump(
                                {
                                    "settings": {
                                        "container_idle_stop_seconds": value
                                    }
                                },
                                handle,
                            )
                        self.assertEqual(self.host._idle_seconds(), expected)
                        self.assertEqual(self.runner._idle_seconds(), expected)
                with open(state_path, "w", encoding="utf-8") as handle:
                    handle.write("{")
                self.assertEqual(self.host._idle_seconds(), 120)
                self.assertEqual(self.runner._idle_seconds(), 120)
                os.unlink(state_path)
                self.assertEqual(self.host._idle_seconds(), 120)
                self.assertEqual(self.runner._idle_seconds(), 120)

    def test_fake_host_schemas_match_host_contract(self):
        tests_dir = os.path.join(ROOT, "tests")
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from test_controller_fakehost import StrictFakeHost

        host = load_script("deblauncher_host_schema_contract", HOST_SCRIPT)
        schemas = StrictFakeHost.COMMAND_SCHEMAS
        self.assertEqual(set(schemas), set(host.COMMAND_KEYS))
        self.assertEqual(set(schemas), set(host.COMMANDS))
        known_kinds = {
            "container",
            "nullable_container",
            "app_id",
            "nullable_app_id",
            "package",
            "version",
            "image",
            "path",
            "stable_run_path",
            "content",
            "bool",
            "int",
            "string_list",
        }
        validators = {
            "container": ("deblauncher", "deblauncher\n"),
            "app_id": ("gimp", "gimp\n"),
            "package": ("gimp", "gimp."),
            "version": ("1.0", "abc:1.0"),
            "image": ("debian:stable", "bad image"),
        }
        host_validators = {
            "container": host._validate_container,
            "app_id": host._validate_app_id,
            "package": host._validate_package,
            "version": host._validate_version,
        }
        for command, (required, optional) in schemas.items():
            with self.subTest(command=command):
                self.assertEqual(
                    set(required) | set(optional),
                    set(host.COMMAND_KEYS[command]),
                )
                self.assertEqual(set(required) & set(optional), set())
                for kind in list(required.values()) + list(optional.values()):
                    self.assertIn(kind, known_kinds)
                    if kind in validators:
                        valid, invalid = validators[kind]
                        if kind in host_validators:
                            self.assertEqual(host_validators[kind](valid), valid)
                            with self.assertRaises(host.HostError):
                                host_validators[kind](invalid)
        for kind in host_validators:
            valid, invalid = validators[kind]
            self.assertEqual(host_validators[kind](valid), valid)
            with self.assertRaises(host.HostError):
                host_validators[kind](invalid)

    def test_controller_and_test_commands_are_registered(self):
        self.assertEqual(set(self.host.COMMANDS), EXPECTED_COMMANDS)
        self.assertTrue(NO_ARGUMENT_COMMANDS.issubset(EXPECTED_COMMANDS))
        required = EXPECTED_COMMANDS - NO_ARGUMENT_COMMANDS
        self.assertEqual(len(EXPECTED_COMMANDS), 31)
        self.assertEqual(len(required), 25)

        with open(CONTROLLER_PATH, encoding="utf-8") as handle:
            controller_text = handle.read()
        documented = set(
            re.findall(r"`([a-z]+(?:-[a-z]+)+)`", controller_text)
        )
        self.assertTrue(documented)
        self.assertTrue(
            documented.issubset(set(self.host.COMMANDS)),
            sorted(documented - set(self.host.COMMANDS)),
        )

        observed = set()
        for path in CONTROLLER_TEST_PATHS:
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            observed.update(
                re.findall(r'["\']([a-z]+(?:-[a-z]+)+)["\']', text)
            )
        observed -= TEST_NON_COMMAND_TOKENS
        self.assertTrue(
            observed.issubset(set(self.host.COMMANDS)),
            "Commandes utilisées par les tests mais absentes de COMMANDS : %s"
            % sorted(observed - set(self.host.COMMANDS)),
        )
        self.assertIn("check-prerequisites", observed)
        self.assertIn("set-deb-association", observed)

    def test_scripts_have_no_shell_and_use_argument_lists(self):
        for path in (HOST_SCRIPT, RUN_SCRIPT):
            with self.subTest(path=os.path.basename(path)):
                with open(path, encoding="utf-8") as handle:
                    source = handle.read()
                self.assertNotIn("shell=True", source)
                self.assertNotIn("os.system", source)
                tree = ast.parse(source, filename=path)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    func = node.func
                    if not (
                        isinstance(func, ast.Attribute)
                        and func.attr == "run"
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "subprocess"
                    ):
                        continue
                    for keyword in node.keywords:
                        if keyword.arg == "shell":
                            self.assertIsInstance(keyword.value, ast.Constant)
                            self.assertFalse(keyword.value.value)
                    if node.args:
                        self.assertNotIsInstance(
                            node.args[0],
                            ast.Constant,
                            "subprocess.run ne doit pas recevoir une chaîne.",
                        )


class HostContractExtraTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = os.path.join(self.temp.name, "home")
        self.data = os.path.join(
            self.home, ".var", "app", "io.github.kekeamd.DebLauncher"
        )
        os.makedirs(os.path.join(self.data, "work"))
        env = mock.patch.dict(
            os.environ,
            {"HOME": self.home, "DEBLAUNCHER_DATA_DIR": self.data},
        )
        env.start()
        self.addCleanup(env.stop)
        self.module = load_script(
            "deblauncher_host_contract_extra_ops", HOST_SCRIPT
        )

    def run_main(self, argv, stdin_text):
        output = io.StringIO()
        fake_stdin = io.StringIO(stdin_text)
        fake_stdin.isatty = lambda: False
        with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(
            output
        ):
            code = self.module.main(argv)
        raw = output.getvalue().strip()
        self.assertTrue(raw)
        self.assertEqual(len(raw.splitlines()), 1)
        data = json.loads(raw)
        self.assertIsInstance(data, dict)
        return code, data

    def test_required_commands_reject_empty_payload_before_tool_call(self):
        required = EXPECTED_COMMANDS - NO_ARGUMENT_COMMANDS
        self.assertEqual(len(required), 25)

        def forbidden_run(*args, **kwargs):
            raise AssertionError("un outil réel a été appelé")

        with mock.patch.object(self.module, "_run", side_effect=forbidden_run):
            for name in sorted(required):
                with self.subTest(command=name):
                    code, data = self.run_main(
                        ["deblauncher-host", name], "{}"
                    )
                    self.assertEqual(code, 1)
                    self.assertIs(data["ok"], False)
                    error = data["error"]
                    self.assertTrue(error.get("code"))
                    self.assertNotEqual(error["code"], "internal_error")
                    self.assertNotIn("Traceback", json.dumps(data))

    def test_commands_without_arguments_return_clean_json(self):
        calls = []

        def fake_run(argv, timeout=300, binary=False, env=None):
            calls.append(list(argv))
            if argv and argv[0] == "podman":
                if "info" in argv:
                    return proc(
                        0,
                        '{"store": {"graphRoot": "%s"}}' % self.temp.name,
                        "",
                    )
                return proc(0, "[]", "")
            if argv[:3] == [
                "python3",
                "-c",
                "import sys; print('%d.%d.%d' % sys.version_info[:3])",
            ]:
                return proc(0, "3.9.0\n", "")
            return proc(0, "", "")

        with mock.patch.object(self.module, "_run", side_effect=fake_run), \
             mock.patch.object(self.module.shutil, "which", return_value="/bin/outil"):
            for name in sorted(NO_ARGUMENT_COMMANDS):
                with self.subTest(command=name):
                    code, data = self.run_main(
                        ["deblauncher-host", name], "{}"
                    )
                    self.assertEqual(code, 0)
                    self.assertIs(data["ok"], True)
                    self.assertIn("result", data)
        for argv in calls:
            self.assertNotEqual(argv[0], "distrobox")
            self.assertNotEqual(argv[0], "flatpak-spawn")

    def test_every_command_internal_exception_becomes_json(self):
        def boom(_payload):
            raise RuntimeError("panne simulée")

        for name in sorted(EXPECTED_COMMANDS):
            with self.subTest(command=name):
                with mock.patch.dict(self.module.COMMANDS, {name: boom}):
                    code, data = self.run_main(
                        ["deblauncher-host", name], "{}"
                    )
                self.assertEqual(code, 1)
                self.assertIs(data["ok"], False)
                self.assertEqual(data["error"]["code"], "internal_error")
                self.assertEqual(
                    set(data["error"]), {"code", "message", "detail"}
                )
                self.assertNotIn("Traceback", json.dumps(data))

    def test_every_command_rejects_non_object_payload_as_json(self):
        for name in sorted(EXPECTED_COMMANDS):
            with self.subTest(command=name):
                code, data = self.run_main(
                    ["deblauncher-host", name], "[]"
                )
                self.assertEqual(code, 2)
                self.assertEqual(data["error"]["code"], "invalid_payload")

    def test_every_command_rejects_unknown_payload_key(self):
        for name in sorted(EXPECTED_COMMANDS):
            with self.subTest(command=name):
                called = []

                def marker(_payload, called=called):
                    called.append(True)
                    return {}

                with mock.patch.dict(self.module.COMMANDS, {name: marker}):
                    code, data = self.run_main(
                        ["deblauncher-host", name],
                        json.dumps({"extra": True}),
                    )
                self.assertEqual(code, 1)
                self.assertIs(data["ok"], False)
                self.assertEqual(data["error"]["code"], "invalid_argument")
                self.assertNotIn("Traceback", json.dumps(data))
                self.assertEqual(called, [])

    def test_commands_never_use_a_shell_helper(self):
        with open(HOST_SCRIPT, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("shell=True", source)
        self.assertNotIn("os.system", source)
        self.assertNotIn("os.popen", source)
        tree = ast.parse(source)
        imported = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        self.assertNotIn("pty", imported)


if __name__ == "__main__":
    unittest.main()
