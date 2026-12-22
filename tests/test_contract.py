# Fichier réalisé avec une assistance IA.
"""Tests de parité, de contrat hôte et du lanceur de DebLauncher."""

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import constants, desktop  # noqa: E402
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402

HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")
RUN_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-run")
RUN = "/opt/deblauncher/active/files/bin/deblauncher-run"


def load_script(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def proc(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def fake_process(returncode=0, stderr=b""):
    return SimpleNamespace(
        stderr=io.BytesIO(stderr),
        wait=mock.Mock(return_value=returncode),
    )


class ParityTest(unittest.TestCase):
    def setUp(self):
        self.host = load_script("deblauncher_host_contract", HOST_SCRIPT)
        self.runner = load_script("deblauncher_run_contract", RUN_SCRIPT)

    def test_constants_match_between_core_and_scripts(self):
        self.assertEqual(self.host.CONTAINER_LABEL, constants.CONTAINER_LABEL)
        self.assertEqual(self.runner.CONTAINER_LABEL, constants.CONTAINER_LABEL)
        self.assertEqual(
            self.host.CONTAINER_NAME_RE.pattern, constants.CONTAINER_NAME_RE.pattern
        )
        self.assertEqual(
            self.runner.CONTAINER_NAME_RE.pattern, constants.CONTAINER_NAME_RE.pattern
        )
        self.assertEqual(self.host.DEBIAN_IMAGE, constants.DEBIAN_IMAGE)
        for module in (self.host, self.runner):
            self.assertEqual(module.MIN_IDLE_SECONDS, constants.MIN_IDLE_SECONDS)
            self.assertEqual(module.MAX_IDLE_SECONDS, constants.MAX_IDLE_SECONDS)
            self.assertEqual(module.DEFAULT_IDLE_SECONDS, constants.DEFAULT_IDLE_SECONDS)
        self.assertEqual(self.host.IDLE_TIMER_PREFIX, "deblauncher-idle-")
        self.assertEqual(self.runner.IDLE_TIMER_PREFIX, "deblauncher-idle-")
        self.assertEqual(self.host.IDLE_TIMER_SEPARATOR, "--")
        self.assertEqual(self.runner.IDLE_TIMER_SEPARATOR, "--")
        self.assertEqual(
            self.host.IDLE_TIMER_PREFIX, self.runner.IDLE_TIMER_PREFIX
        )
        self.assertEqual(
            self.host.IDLE_TIMER_SEPARATOR, self.runner.IDLE_TIMER_SEPARATOR
        )

    def test_rule_8_limits_startup_checks_to_the_relevant_app(self):
        path = os.path.join(ROOT, "docs", "diagrams", "README.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(
            "Une mise à jour, une réparation de lanceur ou une désinstallation "
            "ne démarre pas pendant que l'application concernée tourne.",
            text,
        )
        self.assertNotIn(
            "Une opération ne démarre pas pendant qu'une application de ce "
            "conteneur tourne.",
            text,
        )

    def test_container_lock_name_parity(self):
        self.assertEqual(
            self.host.CONTAINER_LOCK_NAME, self.runner.CONTAINER_LOCK_NAME
        )
        self.assertEqual(self.host.CONTAINER_LOCK_NAME, "container-%s.lock")

    def test_host_commands_include_controller_commands(self):
        commands = set(self.host.COMMANDS)
        expected = {
            "check-prerequisites", "list-labeled-containers", "container-info",
            "container-architecture", "create-container", "start-container",
            "stop-container", "destroy-container", "read-deb-metadata",
            "simulate-install", "install-deb", "install-menu-entry",
            "package-status", "repair-dpkg", "uninstall-package",
            "simulate-uninstall", "apt-clean", "check-disk-space", "remove-temp-deb",
            "check-app-running", "list-data-folders", "find-data-folders", "delete-data-path",
            "write-desktop-entry", "remove-managed-file", "scan-desktop-entries",
            "read-desktop-entry", "set-deb-association", "arm-idle-timer",
            "cancel-idle-timer", "idle-stop",
        }
        self.assertTrue(expected.issubset(commands))
        self.assertIn("read-desktop-entry", commands)
        self.assertIn("set-deb-association", commands)

    def test_desktop_helpers_parity(self):
        text = (
            "[Desktop Action new]\nExec=other\n"
            "[Desktop Entry]\nName=First\nName=Second\nExec=gimp %U\n"
        )
        self.assertEqual(
            desktop.parse_desktop_keys(text), self.host._parse_desktop_keys(text)
        )
        for argument in ("simple", "a b", 'a"b\\c$d`e', ""):
            with self.subTest(argument=argument):
                self.assertEqual(
                    desktop.quote_exec_arg(argument),
                    self.host._quote_exec_arg(argument),
                )
        for argument in ("a\nb", "a\x00b"):
            with self.subTest(argument=argument):
                with self.assertRaises(desktop.DesktopError):
                    desktop.quote_exec_arg(argument)
                with self.assertRaises(self.host.HostError):
                    self.host._quote_exec_arg(argument)
        with self.assertRaises(desktop.DesktopError):
            desktop.parse_desktop_keys(None)
        with self.assertRaises(self.host.HostError):
            self.host._parse_desktop_keys(None)

    def test_package_and_version_validators_parity(self):
        for value in ("gimp", "g++", "libgtk-3-0", "foo.bar"):
            self.assertEqual(self.host._validate_package(value), value)
        for value in ("Gimp", "gimp.", "a", "gimp_x"):
            with self.subTest(value=value):
                with self.assertRaises(self.host.HostError):
                    self.host._validate_package(value)
        for value in ("1.0", "1:2.0-1", "1.0~rc1"):
            self.assertEqual(self.host._validate_version(value), value)
        for value in ("", "1.0 beta", "1.0-", "1.0\n"):
            with self.subTest(value=value), self.assertRaises(self.host.HostError):
                self.host._validate_version(value)

    def test_no_shell_usage_in_scripts(self):
        for path in (HOST_SCRIPT, RUN_SCRIPT):
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            self.assertNotIn("shell=True", source)
            self.assertTrue(source.startswith("#!/usr/bin/env python3\n"))
            self.assertNotIn("sh -c", source)


class HostContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = os.path.join(self.temp.name, "home")
        self.data = os.path.join(self.home, ".var", "app", "io.github.kekeamd.DebLauncher")
        os.makedirs(os.path.join(self.data, "work"))
        self.env = mock.patch.dict(
            os.environ,
            {"HOME": self.home, "DEBLAUNCHER_DATA_DIR": self.data},
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.module = load_script("deblauncher_host_contract_ops", HOST_SCRIPT)

    def test_main_protocol_errors(self):
        def run_main(argv, stdin_text=""):
            output = io.StringIO()
            fake_stdin = io.StringIO(stdin_text)
            fake_stdin.isatty = lambda: False
            with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(output):
                code = self.module.main(argv)
            return code, json.loads(output.getvalue().strip().splitlines()[-1])

        code, data = run_main(["deblauncher-host", "inconnue"])
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_command")
        code, data = run_main(["deblauncher-host", "package-files", "extra"])
        self.assertEqual(code, 2)
        self.assertFalse(data["ok"])
        code, data = run_main(["deblauncher-host", "package-files"], "{")
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_payload")
        code, data = run_main(["deblauncher-host", "container-info"], "")
        self.assertEqual(code, 1)
        self.assertEqual(data["error"]["code"], "invalid_argument")
        code, data = run_main(["deblauncher-host", "idle-stop", "deblauncher", "extra"])
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_command")

        original = self.module.COMMANDS["package-files"]

        def fail(_payload):
            raise RuntimeError("boom")

        self.module.COMMANDS["package-files"] = fail
        try:
            code, data = run_main(["deblauncher-host", "package-files"], "{}")
        finally:
            self.module.COMMANDS["package-files"] = original
        self.assertEqual(code, 1)
        self.assertEqual(data["error"]["code"], "internal_error")
        self.assertNotIn("Traceback", json.dumps(data))

    def test_main_idle_stop_three_arguments_and_tty(self):
        seen = {}

        def fake_idle(payload):
            seen.update(payload)
            return {"stopped": True, "reason": "stopped"}

        self.module.COMMANDS["idle-stop"] = fake_idle
        output = io.StringIO()
        fake_stdin = io.StringIO("")
        fake_stdin.isatty = lambda: True
        with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(output):
            code = self.module.main(["deblauncher-host", "idle-stop", "deblauncher"])
        self.assertEqual(code, 0)
        self.assertEqual(seen, {"container": "deblauncher"})
        self.assertEqual(json.loads(output.getvalue())["result"]["stopped"], True)

    def test_empty_payload_rejected_for_required_commands(self):
        for name in (
            "container-info", "create-container", "start-container", "stop-container",
            "destroy-container", "container-architecture", "read-deb-metadata",
            "simulate-install", "install-deb", "simulate-uninstall",
            "uninstall-package", "package-status", "repair-dpkg", "package-files",
            "apt-clean", "remove-temp-deb", "delete-data-path", "read-desktop-entry",
            "write-desktop-entry", "remove-managed-file", "install-menu-entry",
            "arm-idle-timer", "cancel-idle-timer", "idle-stop",
        ):
            with self.subTest(command=name):
                with self.assertRaises(self.module.HostError):
                    self.module.COMMANDS[name]({})
        for name in ("set-deb-association",):
            with self.subTest(command=name), self.assertRaises(self.module.HostError):
                self.module.COMMANDS[name]({})
        with self.assertRaises(self.module.HostError):
            self.module.COMMANDS["set-deb-association"]({"enabled": 1})
        with self.assertRaises(self.module.HostError):
            self.module.COMMANDS["check-app-running"]({"container": "deblauncher-1"})
        with self.assertRaises(self.module.HostError):
            self.module.COMMANDS["find-data-folders"]({"hints": "gimp"})

    def test_read_desktop_entry_and_write_validation(self):
        app_dir = os.path.join(self.home, ".local", "share", "applications")
        os.makedirs(app_dir)
        path = os.path.join(app_dir, "io.github.kekeamd.DebLauncher.gimp.desktop")
        content = (
            "[Desktop Entry]\nName=GIMP\nTryExec=%s\n"
            "Exec=%s --container deblauncher --app-id gimp -- gimp\n"
            "X-DebLauncher-Container=deblauncher\n"
            "X-DebLauncher-Package=gimp\n"
            "X-DebLauncher-Version=1.0\n" % (RUN, RUN)
        )
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        result = self.module.op_read_desktop_entry({"path": path})
        self.assertEqual(result["path"], path)
        self.assertEqual(result["content"], content)
        with self.assertRaises(self.module.HostError):
            self.module.op_read_desktop_entry({"path": os.path.join(app_dir, "../evil.desktop")})
        with self.assertRaises(self.module.HostError):
            self.module.op_read_desktop_entry({"path": "/etc/passwd"})
        os.unlink(path)
        with self.assertRaises(self.module.HostError):
            self.module.op_read_desktop_entry({"path": path})
        link = os.path.join(app_dir, "lien.desktop")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        os.symlink(path, link)
        with self.assertRaises(self.module.HostError):
            self.module.op_read_desktop_entry({"path": link})
        with self.assertRaises(self.module.HostError):
            self.module.op_write_desktop_entry({"path": path, "content": "pas marqué"})
        with self.assertRaises(self.module.HostError):
            self.module.op_write_desktop_entry({"path": path, "content": "x" * 10})
        with self.assertRaises(self.module.HostError):
            self.module.op_write_desktop_entry({"path": link, "content": content})
        self.assertEqual(os.listdir(app_dir).count("io.github.kekeamd.DebLauncher.gimp.desktop"), 1)

    def test_set_deb_association_toggle(self):
        config = os.path.join(self.home, ".config")
        os.makedirs(config)
        mimeapps = os.path.join(config, "mimeapps.list")
        with open(mimeapps, "w", encoding="utf-8") as handle:
            handle.write(
                "[Default Applications]\n"
                "[Added Associations]\n"
                "application/vnd.debian.binary-package=other.desktop\n"
            )
        os.chmod(mimeapps, 0o600)
        result = self.module.op_set_deb_association({"enabled": True})
        self.assertTrue(result["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("[Default Applications]", text)
        self.assertIn("application/vnd.debian.binary-package=io.github.kekeamd.DebLauncher.desktop", text)
        self.assertIn("application/vnd.debian.binary-package=other.desktop", text)
        self.assertEqual(stat.S_IMODE(os.stat(mimeapps).st_mode), 0o600)
        self.module.op_set_deb_association({"enabled": True})
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(
            text.count("application/vnd.debian.binary-package="), 2
        )
        self.assertEqual(
            text.count("io.github.kekeamd.DebLauncher.desktop"), 1
        )
        self.assertFalse(self.module.op_set_deb_association({"enabled": False})["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("io.github.kekeamd.DebLauncher.desktop", text)
        self.assertIn("application/vnd.debian.binary-package=other.desktop", text)
        self.assertEqual(stat.S_IMODE(os.stat(mimeapps).st_mode), 0o600)
        self.assertEqual(
            [name for name in os.listdir(config) if name.endswith(".tmp")],
            [],
        )
        for value in (1, "oui", None):
            with self.subTest(value=value), self.assertRaises(self.module.HostError):
                self.module.op_set_deb_association({"enabled": value})

    def test_desktop_scan_ignores_unmarked_symlinks_and_sorted(self):
        app_dir = os.path.join(self.home, ".local", "share", "applications")
        os.makedirs(app_dir)
        contents = {
            "io.github.kekeamd.DebLauncher.b.desktop": "[Desktop Entry]\nX-DebLauncher-Container=deblauncher\nName=B\n",
            "io.github.kekeamd.DebLauncher.a.desktop": "[Desktop Entry]\nX-DebLauncher-Container=deblauncher\nName=A\n",
            "autre.desktop": "[Desktop Entry]\nName=Autre\n",
        }
        for name, text in contents.items():
            with open(os.path.join(app_dir, name), "w", encoding="utf-8") as handle:
                handle.write(text)
        os.symlink(
            os.path.join(app_dir, "io.github.kekeamd.DebLauncher.a.desktop"),
            os.path.join(app_dir, "lien.desktop"),
        )
        entries = self.module.op_scan_desktop_entries({})["entries"]
        self.assertEqual([entry["path"] for entry in entries], [
            os.path.join(app_dir, "io.github.kekeamd.DebLauncher.a.desktop"),
            os.path.join(app_dir, "io.github.kekeamd.DebLauncher.b.desktop"),
        ])

    def test_simulate_install_response_contains_sizes_key(self):
        path = os.path.join(self.data, "work", "a.deb")
        with mock.patch.object(self.module, "_require_owned"), mock.patch.object(
            self.module, "_enter_root", return_value=proc(0, "", "")
        ), mock.patch.object(
            self.module, "_enter", return_value=proc(0, "", "")
        ):
            result = self.module.op_simulate_install(
                {"container": "deblauncher", "path": path}
            )
        self.assertEqual(set(result), {"update", "simulate", "sizes"})
        self.assertIsInstance(result["sizes"], dict)

    def test_owned_container_required_before_commands(self):
        self.module._run = lambda argv, **kwargs: proc(
            0,
            json.dumps([{"State": {"Running": True}, "Config": {"Labels": {}}}]),
            "",
        )
        for command, payload in (
            ("start-container", {"name": "deblauncher"}),
            ("stop-container", {"name": "deblauncher"}),
            ("destroy-container", {"name": "deblauncher"}),
            ("container-architecture", {"name": "deblauncher"}),
            ("read-deb-metadata", {"container": "deblauncher", "path": os.path.join(self.data, "work", "a.deb")}),
            ("simulate-install", {"container": "deblauncher", "path": os.path.join(self.data, "work", "a.deb")}),
            ("install-deb", {"container": "deblauncher", "path": os.path.join(self.data, "work", "a.deb"), "package": "gimp"}),
            ("simulate-uninstall", {"container": "deblauncher", "package": "gimp"}),
            ("uninstall-package", {"container": "deblauncher", "package": "gimp"}),
            ("package-status", {"container": "deblauncher", "package": "gimp"}),
            ("repair-dpkg", {"container": "deblauncher", "package": "gimp"}),
            ("package-files", {"container": "deblauncher", "package": "gimp"}),
            ("apt-clean", {"container": "deblauncher"}),
        ):
            with self.subTest(command=command):
                with self.assertRaises(self.module.HostError) as context:
                    self.module.COMMANDS[command](payload)
                self.assertEqual(context.exception.code, "container_not_owned")


class RunnerContractTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "data")
        os.makedirs(self.data)
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": self.temp.name,
                "DEBLAUNCHER_DATA_DIR": self.data,
                "LC_ALL": "C",
                "LC_MESSAGES": "",
                "LANG": "",
                "LANGUAGE": "",
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.module = load_script("deblauncher_run_contract_ops", RUN_SCRIPT)

    def test_parse_args_errors_and_separator(self):
        self.assertEqual(
            self.module._parse_args(
                ["--container", "deblauncher", "--app-id", "gimp", "--", "-x", "a b"]
            ),
            ("deblauncher", "gimp", ["-x", "a b"]),
        )
        with mock.patch.object(self.module, "_notify") as notify:
            self.assertIsNone(self.module._parse_args(["--inconnu"]))
            self.assertIsNone(self.module._parse_args(["--container"]))
            self.assertIsNone(self.module._parse_args(["--app-id"]))
            self.assertIsNone(
                self.module._parse_args(["--container", "deblauncher", "--app-id", "GIMP", "--", "gimp"])
            )
            self.assertIsNone(
                self.module._parse_args(["--container", "deblauncher-1", "--app-id", "gimp", "--", "gimp"])
            )
            self.assertIsNone(
                self.module._parse_args(["--container", "deblauncher", "--app-id", "gimp", "--", "a\x00b"])
            )
            self.assertTrue(notify.called)

    def test_idle_seconds_and_operation_state(self):
        self.assertEqual(self.module._idle_seconds(), 120)
        state_path = os.path.join(self.data, "state.json")
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump({"settings": {"container_idle_stop_seconds": 5}}, handle)
        self.assertEqual(self.module._idle_seconds(), 30)
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump({"settings": {"container_idle_stop_seconds": 99999}}, handle)
        self.assertEqual(self.module._idle_seconds(), 3600)
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump({"settings": {"container_idle_stop_seconds": True}}, handle)
        self.assertEqual(self.module._idle_seconds(), 120)
        with open(state_path, "w", encoding="utf-8") as handle:
            handle.write("{")
        self.assertEqual(self.module._idle_seconds(), 120)
        def write_state(payload):
            with open(state_path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)

        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "gimp"))
        lock_path = os.path.join(self.data, "locks", "operation.lock")
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            write_state(
                {"pending_operation": {"type": "update", "container_name": "deblauncher"}}
            )
            self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
            self.assertFalse(self.module._operation_blocks_launch("deblauncher-2", "gimp"))
            write_state({"pending_operation": {"type": "remove_all"}})
            self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
            self.assertTrue(self.module._operation_blocks_launch("deblauncher-2", "gimp"))
            with mock.patch.object(self.module, "_notify") as notify:
                self.assertTrue(self.module._abort_if_operation("deblauncher", "gimp"))
                self.assertTrue(notify.called)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        write_state(
            {
                "apps": [
                    {"id": "gimp", "package_name": "gimp"},
                    {"id": "obsidian", "package_name": "obsidian"},
                ],
                "pending_operation": {
                    "type": "update",
                    "container_name": "deblauncher",
                    "package_name": "gimp",
                    "step": "updating",
                },
            }
        )
        self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "obsidian"))
        write_state(
            {
                "apps": [{"id": "gimp", "package_name": "gimp"}],
                "pending_operation": {
                    "type": "uninstall",
                    "container_name": "deblauncher",
                    "package_name": "gimp",
                    "step": "cleanup",
                },
            }
        )
        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "gimp"))
        write_state(
            {
                "pending_operation": {
                    "type": "remove_all",
                    "step": "destroying",
                    "containers_left": ["deblauncher"],
                }
            }
        )
        self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
        self.assertFalse(self.module._operation_blocks_launch("deblauncher-2", "gimp"))
        write_state(
            {
                "pending_operation": {
                    "type": "remove_all",
                    "step": "cleanup",
                    "containers_left": ["deblauncher-2"],
                }
            }
        )
        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "gimp"))
        self.assertTrue(self.module._operation_blocks_launch("deblauncher-2", "gimp"))
        write_state(
            {
                "pending_operation": {
                    "type": "remove_all",
                    "step": "destroying",
                    "containers_left": [],
                }
            }
        )
        self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
        write_state(
            {
                "pending_operation": {
                    "type": "remove_all",
                    "step": "cleanup",
                }
            }
        )
        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "gimp"))
        write_state(
            {
                "pending_operation": {
                    "type": "remove_all",
                    "step": "cleanup",
                    "containers_left": ["deblauncher"],
                }
            }
        )
        self.assertTrue(self.module._operation_blocks_launch("deblauncher", "gimp"))
        with open(state_path, "w", encoding="utf-8") as handle:
            handle.write("{")
        self.assertFalse(self.module._operation_blocks_launch("deblauncher", "gimp"))

    def test_container_running_and_timers(self):
        with mock.patch.object(self.module.subprocess, "run") as run:
            run.return_value = proc(0, json.dumps([{"State": {"Running": True}}]), "")
            self.assertTrue(self.module._container_running("deblauncher"))
            run.return_value = proc(0, json.dumps([{"State": {"Running": False}}]), "")
            self.assertFalse(self.module._container_running("deblauncher"))
            run.return_value = proc(1, "", "")
            self.assertFalse(self.module._container_running("deblauncher"))
            run.return_value = proc(0, "{", "")
            self.assertFalse(self.module._container_running("deblauncher"))
            run.side_effect = FileNotFoundError("podman")
            self.assertFalse(self.module._container_running("deblauncher"))
        with mock.patch.object(self.module.subprocess, "run") as run:
            self.module._cancel_timer("deblauncher")
            self.assertEqual(
                run.call_args[0][0],
                [
                    "systemctl", "--user", "stop",
                    "deblauncher-idle-deblauncher--*.timer",
                ],
            )
            run.side_effect = OSError("absent")
            self.module._cancel_timer("deblauncher")
        with mock.patch.object(self.module.os.path, "exists", return_value=False), \
             mock.patch.object(self.module.subprocess, "run") as run:
            self.module._arm_timer("deblauncher")
            self.assertFalse(run.called)
        with mock.patch.object(self.module.os.path, "exists", return_value=True), \
             mock.patch.object(self.module, "_idle_seconds", return_value=45), \
             mock.patch.object(self.module.subprocess, "run") as run:
            self.module._arm_timer("deblauncher")
            payload = json.loads(run.call_args[1]["input"])
            self.assertEqual(payload, {"container": "deblauncher", "seconds": 45})

    def test_notify_fallback_and_lock_release_none(self):
        self.module._release_lock(None)
        with mock.patch.object(self.module.shutil, "which", return_value=None), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.module._notify("message")
        self.assertIn("message", err.getvalue())
        with mock.patch.object(self.module.shutil, "which", return_value="/bin/notify-send"), \
             mock.patch.object(self.module.subprocess, "run") as run:
            self.module._notify("message")
            self.assertEqual(run.call_args[0][0][0], "/bin/notify-send")
            run.side_effect = OSError("échec")
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.module._notify("message")
            self.assertIn("message", err.getvalue())

    def test_lock_timeout_and_acquire(self):
        path = os.path.join(self.data, "locks", "container-deblauncher.lock")
        first = self.module._acquire_lock(path, 0.1)
        self.assertIsNotNone(first)
        try:
            with mock.patch.object(self.module.time, "sleep"):
                second = self.module._acquire_lock(path, 0.0)
            self.assertIsNone(second)
        finally:
            self.module._release_lock(first)

    def test_stale_refs_removed_and_active_kept(self):
        refs = self.module._refs_dir()
        os.makedirs(refs, exist_ok=True)
        active = self.module._add_ref("deblauncher", "gimp")
        self.assertTrue(os.path.exists(active))
        with open(os.path.join(refs, "x.tmp"), "w", encoding="utf-8") as handle:
            handle.write("x")
        bad = os.path.join(refs, "bad.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{")
        dead = os.path.join(refs, "999999-1.json")
        with open(dead, "w", encoding="utf-8") as handle:
            json.dump({"pid": 999999, "start_time": "1", "container": "deblauncher", "app_id": "x"}, handle)
        with open(active, encoding="utf-8") as handle:
            record = json.load(handle)
        changed = dict(record)
        changed["start_time"] = "0"
        changed_path = os.path.join(refs, "1-1.json")
        with open(changed_path, "w", encoding="utf-8") as handle:
            json.dump(changed, handle)
        active_refs = self.module._active_refs()
        self.assertEqual(len(active_refs), 1)
        self.assertEqual(active_refs[0]["app_id"], "gimp")
        for path in (os.path.join(refs, "x.tmp"), bad, dead, changed_path):
            self.assertFalse(os.path.exists(path))

    def test_main_success_failure_and_cleanup(self):
        # Argument invalide : code 2.
        with mock.patch.object(self.module, "_parse_args", return_value=None):
            self.assertEqual(self.module.main(["deblauncher-run"]), 2)
        # Opération en cours : code 1, aucune référence laissée.
        with mock.patch.object(self.module, "_parse_args", return_value=("deblauncher", "gimp", ["gimp"])), \
             mock.patch.object(self.module, "_remove_stale_refs"), \
             mock.patch.object(self.module, "_abort_if_operation", return_value=True), \
             mock.patch.object(self.module, "_notification" if False else "_notify"):
            self.assertEqual(self.module.main(["deblauncher-run"]), 1)
            self.assertEqual(self.module._active_refs(), [])
        # Échec de démarrage du conteneur : référence retirée, code 1.
        with mock.patch.object(self.module, "_parse_args", return_value=("deblauncher", "gimp", ["gimp"])), \
             mock.patch.object(self.module, "_remove_stale_refs"), \
             mock.patch.object(self.module, "_abort_if_operation", return_value=False), \
             mock.patch.object(self.module, "_container_running", return_value=True), \
             mock.patch.object(self.module, "_cancel_timer"), \
             mock.patch.object(self.module, "_arm_timer"), \
             mock.patch.object(self.module, "_notify"), \
             mock.patch.object(
                 self.module.subprocess, "Popen",
                 return_value=fake_process(1, "échec\n".encode("utf-8")),
             ):
            self.assertEqual(self.module.main(["deblauncher-run"]), 1)
            self.assertEqual(self.module._active_refs(), [])
        # Succès : code retour propagé, référence retirée, minuterie armée.
        calls = {"timer": 0}

        def arm(container):
            calls["timer"] += 1

        with mock.patch.object(self.module, "_parse_args", return_value=("deblauncher", "gimp", ["gimp"])), \
             mock.patch.object(self.module, "_remove_stale_refs"), \
             mock.patch.object(self.module, "_abort_if_operation", return_value=False), \
             mock.patch.object(self.module, "_container_running", return_value=True), \
             mock.patch.object(self.module, "_cancel_timer"), \
             mock.patch.object(self.module, "_arm_timer", side_effect=arm), \
             mock.patch.object(
                 self.module.subprocess, "Popen",
                 return_value=fake_process(7),
             ):
            self.assertEqual(self.module.main(["deblauncher-run"]), 7)
            self.assertEqual(self.module._active_refs(), [])
            self.assertEqual(calls["timer"], 1)
        # OSError au lancement : notification et code 1.
        with mock.patch.object(self.module, "_parse_args", return_value=("deblauncher", "gimp", ["gimp"])), \
             mock.patch.object(self.module, "_remove_stale_refs"), \
             mock.patch.object(self.module, "_abort_if_operation", return_value=False), \
             mock.patch.object(self.module, "_container_running", return_value=True), \
             mock.patch.object(self.module, "_cancel_timer"), \
             mock.patch.object(self.module, "_arm_timer"), \
             mock.patch.object(self.module, "_notify") as notify, \
             mock.patch.object(self.module.subprocess, "Popen", side_effect=OSError("absent")):
            self.assertEqual(self.module.main(["deblauncher-run"]), 1)
            self.assertTrue(notify.called)
            self.assertEqual(self.module._active_refs(), [])


if __name__ == "__main__":
    unittest.main()
