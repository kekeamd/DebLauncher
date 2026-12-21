# Fichier réalisé avec une assistance IA.
"""Tests des commandes de l'assistant hôte de DebLauncher."""

import contextlib
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")
RUN = "/opt/deblauncher/active/files/bin/deblauncher-run"
MIME = "application/vnd.debian.binary-package=io.github.kekeamd.DebLauncher.desktop"
APT_ENV = ["env", "LC_ALL=C", "LANG=C", "DEBIAN_FRONTEND=noninteractive"]
ROOT_APT = ["sudo", "-n"] + APT_ENV


def load_host(name="deblauncher_host_commands"):
    """Charge le script hôte sans l'exécuter comme programme."""
    loader = importlib.machinery.SourceFileLoader(name, HOST_SCRIPT)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def proc(returncode=0, stdout="", stderr=""):
    """Construit un résultat de commande simulé."""
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class HostTestCase(unittest.TestCase):
    """Isole chaque test dans un dossier temporaire."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = os.path.join(self.temp.name, "home")
        self.data = os.path.join(
            self.home, ".var", "app", "io.github.kekeamd.DebLauncher"
        )
        self.work = os.path.join(self.data, "work")
        os.makedirs(self.work)
        self.app_dir = os.path.join(self.home, ".local", "share", "applications")
        self.env = mock.patch.dict(
            os.environ,
            {"HOME": self.home, "DEBLAUNCHER_DATA_DIR": self.data},
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.module = load_host()

    def run_main(self, argv, stdin_text=""):
        """Appelle main() et décode la réponse JSON."""
        output = io.StringIO()
        fake_stdin = io.StringIO(stdin_text)
        with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(output):
            code = self.module.main(argv)
        lines = output.getvalue().strip().splitlines()
        return code, json.loads(lines[-1])

    def assert_host_error(self, code, function, *args, **kwargs):
        with self.assertRaises(self.module.HostError) as context:
            function(*args, **kwargs)
        self.assertEqual(context.exception.code, code)
        return context.exception

    def desktop_content(self, **overrides):
        values = {
            "Name": "GIMP",
            "TryExec": RUN,
            "Exec": "%s --container deblauncher --app-id gimp -- gimp" % RUN,
            "X-DebLauncher-Container": "deblauncher",
            "X-DebLauncher-Package": "gimp",
            "X-DebLauncher-Version": "1.0",
        }
        values.update(overrides)
        lines = ["[Desktop Entry]"]
        for key, value in values.items():
            lines.append("%s=%s" % (key, value))
        return "\n".join(lines) + "\n"


class MainProtocolTest(HostTestCase):
    def test_unknown_command_and_argument_count(self):
        code, data = self.run_main(["deblauncher-host", "inconnue"])
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_command")
        for argv in (
            ["deblauncher-host"],
            ["deblauncher-host", "package-files", "extra"],
            ["deblauncher-host", "idle-stop", "deblauncher", "extra"],
        ):
            with self.subTest(argv=argv):
                code, data = self.run_main(argv)
                self.assertEqual(code, 2)
                self.assertFalse(data["ok"])

    def test_invalid_payload_and_empty_stdin(self):
        code, data = self.run_main(["deblauncher-host", "package-files"], "{")
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_payload")
        code, data = self.run_main(["deblauncher-host", "package-files"], "[]")
        self.assertEqual(code, 2)
        self.assertEqual(data["error"]["code"], "invalid_payload")
        code, data = self.run_main(["deblauncher-host", "container-info"], "")
        self.assertEqual(code, 1)
        self.assertEqual(data["error"]["code"], "invalid_argument")

    def test_tty_does_not_read_stdin(self):
        fake_stdin = mock.MagicMock()
        fake_stdin.isatty.return_value = True
        output = io.StringIO()
        self.module.COMMANDS["idle-stop"] = lambda payload: {"echo": payload}
        with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(output):
            code = self.module.main(["deblauncher-host", "idle-stop", "deblauncher"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output.getvalue())["result"], {"echo": {"container": "deblauncher"}})
        fake_stdin.read.assert_not_called()

    def test_idle_stop_three_arguments_and_stdin_ignored(self):
        seen = {}

        def fake_idle(payload):
            seen.update(payload)
            return {"stopped": True, "reason": "stopped"}

        self.module.COMMANDS["idle-stop"] = fake_idle
        code, data = self.run_main(
            ["deblauncher-host", "idle-stop", "deblauncher"], "pas du json"
        )
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(seen, {"container": "deblauncher"})

    def test_internal_error_has_no_traceback(self):
        def fail(_payload):
            raise RuntimeError("boum")

        original = self.module.COMMANDS["package-files"]
        self.module.COMMANDS["package-files"] = fail
        try:
            code, data = self.run_main(["deblauncher-host", "package-files"], "{}")
        finally:
            self.module.COMMANDS["package-files"] = original
        self.assertEqual(code, 1)
        self.assertEqual(data["error"]["code"], "internal_error")
        self.assertNotIn("Traceback", json.dumps(data))

    def test_host_error_is_encoded(self):
        def fail(_payload):
            raise self.module.HostError("custom", "message", "détail")

        original = self.module.COMMANDS["package-files"]
        self.module.COMMANDS["package-files"] = fail
        try:
            code, data = self.run_main(["deblauncher-host", "package-files"], "{}")
        finally:
            self.module.COMMANDS["package-files"] = original
        self.assertEqual(code, 1)
        self.assertEqual(data["error"], {"code": "custom", "message": "message", "detail": "détail"})


class PayloadAndContainerTest(HostTestCase):
    def test_payload_string_and_bool_types(self):
        self.assert_host_error("invalid_argument", self.module._payload_string, {}, "name")
        self.assert_host_error("invalid_argument", self.module._payload_string, {"name": 1}, "name")
        self.assert_host_error("invalid_argument", self.module._payload_string, {"name": ""}, "name")
        self.assert_host_error("invalid_argument", self.module._payload_string, {"name": "a\x00b"}, "name")
        self.assertEqual(self.module._payload_string({"name": "a"}, "name"), "a")
        self.assertEqual(self.module._payload_string({"name": ""}, "name", True), "")
        self.assert_host_error("invalid_argument", self.module._payload_bool, {"flag": 1}, "flag")
        self.assert_host_error("invalid_argument", self.module._payload_bool, {"flag": "oui"}, "flag")
        self.assertTrue(self.module._payload_bool({"flag": True}, "flag"))
        self.assertFalse(self.module._payload_bool({}, "flag"))

    def test_validators_reject_invalid_values(self):
        for value in ("deblauncher-1", "", "../x", None, "deblauncher-01"):
            with self.subTest(value=value), self.assertRaises(self.module.HostError):
                self.module._validate_container(value)
        for value in ("Gimp", "a", "gimp.", "gimp_x", None):
            with self.subTest(value=value), self.assertRaises(self.module.HostError):
                self.module._validate_package(value)
        for value in ("", "1.0 beta", "1.0-", "1.0\n", "abc:1.0", ":1.0", "-1", None):
            with self.subTest(value=value), self.assertRaises(self.module.HostError):
                self.module._validate_version(value)
        for value in ("GIMP", "", None, "../x"):
            with self.subTest(value=value), self.assertRaises(self.module.HostError):
                self.module._validate_app_id(value)

    def test_valid_version_forms_are_accepted(self):
        for value in ("1.0", "1:1.0-1", "1.0~rc1", "0:1.0"):
            with self.subTest(value=value):
                self.assertEqual(self.module._validate_version(value), value)

    def test_main_rejects_unknown_payload_key_before_command(self):
        called = []
        original = self.module.COMMANDS["container-info"]
        self.module.COMMANDS["container-info"] = lambda payload: called.append(payload)
        try:
            code, data = self.run_main(
                ["deblauncher-host", "container-info"],
                '{"name": "deblauncher", "extra": true}',
            )
        finally:
            self.module.COMMANDS["container-info"] = original
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error"]["code"], "invalid_argument")
        self.assertEqual(called, [])

    def test_container_info_missing_running_invalid(self):
        with mock.patch.object(self.module, "_run", return_value=proc(1, "", "absent")):
            result = self.module.op_container_info({"name": "deblauncher"})
        self.assertEqual(result, {"exists": False, "running": False, "has_label": False, "created": "", "size": None})
        payload = json.dumps([
            {
                "State": {"Running": True},
                "Config": {"Labels": {"io.github.kekeamd.DebLauncher": "1"}},
                "Created": "2026-01-01",
                "SizeRw": 12,
            }
        ])
        with mock.patch.object(self.module, "_run", return_value=proc(0, payload, "")):
            result = self.module.op_container_info({"name": "deblauncher"})
        self.assertEqual(result, {"exists": True, "running": True, "has_label": True, "created": "2026-01-01", "size": 12})
        with mock.patch.object(self.module, "_run", return_value=proc(0, "{", "")):
            self.assert_host_error("podman_invalid", self.module.op_container_info, {"name": "deblauncher"})
        with mock.patch.object(self.module, "_run", return_value=proc(0, "[]", "")):
            result = self.module.op_container_info({"name": "deblauncher"})
        self.assertFalse(result["exists"])
        stopped = json.dumps([
            {
                "State": {"Running": False},
                "Config": {"Labels": {"io.github.kekeamd.DebLauncher": "1"}},
                "Created": "2026-01-01",
                "SizeRw": 0,
            }
        ])
        with mock.patch.object(self.module, "_run", return_value=proc(0, stopped, "")):
            result = self.module.op_container_info({"name": "deblauncher"})
        self.assertEqual(
            result,
            {"exists": True, "running": False, "has_label": True, "created": "2026-01-01", "size": 0},
        )

    def test_require_owned_rejects_missing_and_unlabeled(self):
        with mock.patch.object(
            self.module, "_container_info",
            return_value={"exists": False, "running": False, "has_label": False, "created": "", "size": None},
        ):
            self.assert_host_error("container_missing", self.module._require_owned, "deblauncher")
        with mock.patch.object(
            self.module, "_container_info",
            return_value={"exists": True, "running": False, "has_label": False, "created": "", "size": None},
        ):
            self.assert_host_error("container_not_owned", self.module._require_owned, "deblauncher")

    def test_check_prerequisites_all_ok_and_missing(self):
        with mock.patch.object(self.module.shutil, "which", side_effect=lambda name: "/bin/" + name), \
             mock.patch.object(self.module, "_run") as run:
            run.side_effect = [proc(0, "", ""), proc(0, "3.11.2\n", "")]
            result = self.module.op_check_prerequisites({})
        self.assertTrue(result["all_ok"])
        self.assertEqual(result["checks"]["python_version"], "3.11.2")
        with mock.patch.object(self.module.shutil, "which", return_value=None), \
             mock.patch.object(self.module, "_run") as run:
            run.return_value = proc(0, "3.8.10\n", "")
            result = self.module.op_check_prerequisites({})
        self.assertFalse(result["all_ok"])
        self.assertFalse(result["checks"]["python3"])
        self.assertFalse(result["checks"]["systemd_run_user"])

    def test_check_prerequisites_each_missing_tool(self):
        cases = (
            ("distrobox", ("distrobox",)),
            ("podman", ("podman",)),
            ("systemd-run", ("systemd_run_user", "systemd_user_session")),
            ("python3", ("python3",)),
        )
        for missing, keys in cases:
            with self.subTest(missing=missing):
                def fake_run(argv, timeout=300, binary=False, env=None, missing=missing):
                    if argv and argv[0] == "python3":
                        if missing == "python3":
                            raise self.module.HostError("tool_missing", "absent")
                        return proc(0, "3.9.5\n", "")
                    return proc(0, "", "")

                with mock.patch.object(
                    self.module.shutil,
                    "which",
                    side_effect=lambda name, missing=missing: None if name == missing else "/bin/" + name,
                ), mock.patch.object(self.module, "_run", side_effect=fake_run):
                    result = self.module.op_check_prerequisites({})
                for key in keys:
                    self.assertFalse(result["checks"][key])
                self.assertFalse(result["all_ok"])

    def test_check_prerequisites_python_old_and_failures(self):
        with mock.patch.object(self.module.shutil, "which", side_effect=lambda name: "/bin/" + name), \
             mock.patch.object(self.module, "_run") as run:
            run.side_effect = [proc(1, "", "non"), proc(0, "3.8.1\n", "")]
            result = self.module.op_check_prerequisites({})
        self.assertFalse(result["checks"]["systemd_user_session"])
        self.assertFalse(result["checks"]["python3"])
        with mock.patch.object(self.module.shutil, "which", side_effect=lambda name: "/bin/" + name), \
             mock.patch.object(self.module, "_run") as run:
            run.side_effect = [proc(0, "", ""), self.module.HostError("timeout", "expiré")]
            result = self.module.op_check_prerequisites({})
        self.assertFalse(result["checks"]["python3"])
        with mock.patch.object(self.module.shutil, "which", side_effect=lambda name: "/bin/" + name), \
             mock.patch.object(self.module, "_run", side_effect=self.module.HostError("timeout", "expiré")):
            result = self.module.op_check_prerequisites({})
        self.assertFalse(result["all_ok"])
        self.assertFalse(result["checks"]["systemd_run_user"])
        self.assertFalse(result["checks"]["systemd_user_session"])
        self.assertFalse(result["checks"]["python3"])


    def test_all_owned_commands_reject_unlabeled_container(self):
        owned_required = {
            "start-container": {"name": "deblauncher"},
            "stop-container": {"name": "deblauncher"},
            "destroy-container": {"name": "deblauncher"},
            "container-architecture": {"name": "deblauncher"},
            "read-deb-metadata": {"container": "deblauncher", "path": os.path.join(self.work, "a.deb")},
            "simulate-install": {"container": "deblauncher", "path": os.path.join(self.work, "a.deb")},
            "install-deb": {"container": "deblauncher", "path": os.path.join(self.work, "a.deb"), "package": "gimp"},
            "simulate-uninstall": {"container": "deblauncher", "package": "gimp"},
            "uninstall-package": {"container": "deblauncher", "package": "gimp"},
            "package-status": {"container": "deblauncher", "package": "gimp"},
            "repair-dpkg": {"container": "deblauncher", "package": "gimp"},
            "package-files": {"container": "deblauncher", "package": "gimp"},
            "apt-clean": {"container": "deblauncher"},
            "install-menu-entry": {
                "container": "deblauncher", "package": "gimp", "version": "1.0",
                "app_id": "gimp", "stable_run_path": RUN,
            },
        }
        unlabeled = {"exists": True, "running": False, "has_label": False, "created": "", "size": None}
        with mock.patch.object(self.module, "_container_info", return_value=unlabeled), \
             mock.patch.object(self.module, "_run") as run, \
             mock.patch.object(self.module, "_enter") as enter:
            for command, payload in owned_required.items():
                with self.subTest(command=command):
                    self.assert_host_error("container_not_owned", self.module.COMMANDS[command], payload)
        run.assert_not_called()
        enter.assert_not_called()


class ContainerCommandsTest(HostTestCase):
    def test_list_labeled_containers_filters_and_normalizes(self):
        items = [
            {"Names": ["/deblauncher"], "State": "running", "Labels": {"io.github.kekeamd.DebLauncher": "1"}, "CreatedAt": "hier", "Size": 1073741824},
            {"Names": "deblauncher-2", "Status": "Up 3 minutes", "Labels": {"io.github.kekeamd.DebLauncher": "1"}},
            {"Names": ["autre"], "State": "running", "Labels": {"io.github.kekeamd.DebLauncher": "1"}},
            {"Names": ["deblauncher"], "State": "running", "Labels": {}},
            {"Names": ["deblauncher-1"], "State": "exited", "Labels": {"io.github.kekeamd.DebLauncher": "1"}},
            "pas un objet",
        ]
        with mock.patch.object(self.module, "_run", return_value=proc(0, json.dumps(items), "")) as run:
            result = self.module.op_list_labeled_containers({})
        self.assertEqual([item["name"] for item in result["containers"]], ["deblauncher", "deblauncher-2"])
        self.assertTrue(result["containers"][0]["running"])
        self.assertEqual(result["containers"][0]["created"], "hier")
        self.assertEqual(result["containers"][0]["size"], 1073741824)
        self.assertIsNone(result["containers"][1]["size"])
        self.assertTrue(result["containers"][1]["running"])
        self.assertIn("label=io.github.kekeamd.DebLauncher=1", run.call_args[0][0])

    def test_list_labeled_containers_size_object_and_absent(self):
        items = [
            {
                "Names": ["/deblauncher"],
                "State": "running",
                "Labels": {"io.github.kekeamd.DebLauncher": "1"},
                "Size": {"rootFsSize": 2048, "rwSize": 1536},
            },
            {
                "Names": ["deblauncher-2"],
                "State": "exited",
                "Labels": {"io.github.kekeamd.DebLauncher": "1"},
            },
        ]
        with mock.patch.object(
            self.module, "_run", return_value=proc(0, json.dumps(items), "")
        ):
            result = self.module.op_list_labeled_containers({})
        self.assertEqual(result["containers"][0]["size"], 1536)
        self.assertIsNone(result["containers"][1]["size"])

    def test_list_labeled_containers_failures(self):
        with mock.patch.object(self.module, "_run", return_value=proc(1, "", "erreur")):
            self.assert_host_error("podman_failed", self.module.op_list_labeled_containers, {})
        with mock.patch.object(self.module, "_run", return_value=proc(0, "{", "")):
            self.assert_host_error("podman_invalid", self.module.op_list_labeled_containers, {})

    def test_create_container_validation_exists_failure_and_success(self):
        self.assert_host_error("invalid_container", self.module.op_create_container, {"name": "deblauncher-1"})
        self.assert_host_error("invalid_argument", self.module.op_create_container, {"name": "deblauncher", "image": "-x"})
        with mock.patch.object(self.module, "_container_info", return_value={"exists": True, "running": False, "has_label": True, "created": "", "size": None}):
            self.assert_host_error("container_exists", self.module.op_create_container, {"name": "deblauncher"})
        with mock.patch.object(self.module, "_container_info", return_value={"exists": False, "running": False, "has_label": False, "created": "", "size": None}), \
             mock.patch.object(self.module, "_run", return_value=proc(1, "", "échec")):
            self.assert_host_error("create_failed", self.module.op_create_container, {"name": "deblauncher"})
        side_effect = [
            {"exists": False, "running": False, "has_label": False, "created": "", "size": None},
            {"exists": True, "running": False, "has_label": False, "created": "", "size": None},
        ]
        with mock.patch.object(self.module, "_container_info", side_effect=side_effect), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")):
            self.assert_host_error("create_failed", self.module.op_create_container, {"name": "deblauncher"})
        side_effect = [
            {"exists": False, "running": False, "has_label": False, "created": "", "size": None},
            {"exists": True, "running": False, "has_label": True, "created": "", "size": None},
        ]
        with mock.patch.object(self.module, "_container_info", side_effect=side_effect), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            result = self.module.op_create_container({"name": "deblauncher", "image": "ubuntu:24.04"})
        self.assertEqual(result, {"name": "deblauncher", "image": "ubuntu:24.04", "created": True})
        argv = run.call_args[0][0]
        self.assertEqual(argv[:2], ["distrobox", "create"])
        self.assertIn("--no-entry", argv)
        self.assertLess(argv.index("--yes"), argv.index("--no-entry"))
        self.assertIn("--label io.github.kekeamd.DebLauncher=1", argv)

    def test_start_container_states_and_failure(self):
        base = {"exists": True, "has_label": True, "created": "", "size": None}
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=True)), \
             mock.patch.object(self.module, "_enter") as enter:
            result = self.module.op_start_container({"name": "deblauncher"})
        self.assertTrue(result["already_running"])
        enter.assert_not_called()
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=False)), \
             mock.patch.object(self.module, "_enter", return_value=proc(0, "", "")) as enter:
            result = self.module.op_start_container({"name": "deblauncher"})
        self.assertFalse(result["already_running"])
        self.assertTrue(result["running"])
        enter.assert_called_once_with("deblauncher", ["true"], timeout=900)
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=False)), \
             mock.patch.object(self.module, "_enter", return_value=proc(1, "", "échec")):
            self.assert_host_error("start_failed", self.module.op_start_container, {"name": "deblauncher"})

    def test_stop_container_states_and_failure(self):
        base = {"exists": True, "has_label": True, "created": "", "size": None}
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=False)), \
             mock.patch.object(self.module, "_run") as run:
            result = self.module.op_stop_container({"name": "deblauncher"})
        self.assertTrue(result["already_stopped"])
        run.assert_not_called()
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=True)), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            result = self.module.op_stop_container({"name": "deblauncher"})
        self.assertFalse(result["already_stopped"])
        self.assertEqual(run.call_args[0][0], ["distrobox", "stop", "--yes", "deblauncher"])
        with mock.patch.object(self.module, "_container_info", return_value=dict(base, running=True)), \
             mock.patch.object(self.module, "_run", return_value=proc(1, "", "échec")):
            self.assert_host_error("stop_failed", self.module.op_stop_container, {"name": "deblauncher"})

    def test_destroy_container_absent_unlabeled_stop_failure_and_success(self):
        with mock.patch.object(self.module, "_container_info", return_value={"exists": False, "running": False, "has_label": False, "created": "", "size": None}):
            self.assertTrue(self.module.op_destroy_container({"name": "deblauncher"})["already_absent"])
        with mock.patch.object(self.module, "_container_info", return_value={"exists": True, "running": False, "has_label": False, "created": "", "size": None}), \
             mock.patch.object(self.module, "_run") as run:
            self.assert_host_error("container_not_owned", self.module.op_destroy_container, {"name": "deblauncher"})
        run.assert_not_called()
        running = {"exists": True, "running": True, "has_label": True, "created": "", "size": None}
        absent = {"exists": False, "running": False, "has_label": False, "created": "", "size": None}
        with mock.patch.object(self.module, "_container_info", side_effect=[running, absent]), \
             mock.patch.object(self.module, "_run", side_effect=[proc(0, "", ""), proc(0, "", ""), proc(0, "", "")]) as run:
            result = self.module.op_destroy_container({"name": "deblauncher"})
        self.assertTrue(result["removed"])
        self.assertEqual([call[0][0] for call in run.call_args_list], [
            ["systemctl", "--user", "stop", "deblauncher-idle-deblauncher--*.timer"],
            ["distrobox", "stop", "--yes", "deblauncher"],
            ["distrobox", "rm", "--force", "--yes", "deblauncher"],
        ])
        with mock.patch.object(self.module, "_container_info", side_effect=[dict(running, running=False), absent]), \
             mock.patch.object(self.module, "_run", return_value=proc(1, "", "échec")):
            self.assert_host_error("destroy_failed", self.module.op_destroy_container, {"name": "deblauncher"})
        still = {"exists": True, "running": False, "has_label": True, "created": "", "size": None}
        with mock.patch.object(self.module, "_container_info", side_effect=[dict(running, running=False), still]), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")):
            self.assert_host_error("destroy_failed", self.module.op_destroy_container, {"name": "deblauncher"})

    def test_destroy_container_refuses_active_reference(self):
        running = {
            "exists": True,
            "running": True,
            "has_label": True,
            "created": "",
            "size": None,
        }
        active = [{"pid": 42, "container": "deblauncher", "app_id": "gimp"}]
        with mock.patch.object(
            self.module, "_container_info", return_value=running
        ), mock.patch.object(
            self.module, "_active_references", return_value=active
        ) as refs, mock.patch.object(self.module, "_run") as run:
            error = self.assert_host_error(
                "container_busy",
                self.module.op_destroy_container,
                {"name": "deblauncher"},
            )
        refs.assert_called_once_with(container="deblauncher")
        run.assert_not_called()
        self.assertIn("deblauncher", error.message)

    def test_container_architecture_cases(self):
        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(self.module, "_enter", return_value=proc(0, "amd64\n", "")):
            self.assertEqual(self.module.op_container_architecture({"name": "deblauncher"}), {"architecture": "amd64"})
        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(self.module, "_enter", return_value=proc(1, "", "échec")):
            self.assert_host_error("architecture_failed", self.module.op_container_architecture, {"name": "deblauncher"})
        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(self.module, "_enter", return_value=proc(0, "", "")):
            self.assert_host_error("architecture_failed", self.module.op_container_architecture, {"name": "deblauncher"})
        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(self.module, "_enter", return_value=proc(0, "AMD64\n", "")):
            self.assert_host_error("architecture_failed", self.module.op_container_architecture, {"name": "deblauncher"})
        with mock.patch.object(self.module, "_require_owned", side_effect=self.module.HostError("container_not_owned", "x")), \
             mock.patch.object(self.module, "_enter") as enter:
            self.assert_host_error("container_not_owned", self.module.op_container_architecture, {"name": "deblauncher"})
        enter.assert_not_called()


class PackageCommandsTest(HostTestCase):
    def setUp(self):
        super().setUp()
        self.deb = os.path.join(self.work, "paquet.deb")
        with open(self.deb, "wb") as handle:
            handle.write(b"deb")
        patcher = mock.patch.object(self.module, "_require_owned")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_read_deb_metadata_success_scripts_menu_and_failures(self):
        fields = "Package: gimp\nVersion: 2.10-1\nArchitecture: amd64\n"
        info = " new Debian package\n * postinst\n"
        contents = "drwxr-xr-x root/root 0 2024-01-01 00:00 ./usr\n-rw-r--r-- root/root 10 2024-01-01 00:00 ./usr/share/applications/gimp.desktop\n"
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, fields, ""), proc(0, info, ""), proc(0, contents, "")]):
            result = self.module.op_read_deb_metadata({"container": "deblauncher", "path": self.deb})
        self.assertEqual(result, {
            "package": "gimp", "version": "2.10-1", "architecture": "amd64",
            "has_install_scripts": True, "has_menu_entry": True,
        })
        contents = "-rw-r--r-- root/root 10 2024-01-01 00:00 ./usr/local/share/applications/gimp.desktop\n"
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, fields, ""), proc(0, "", ""), proc(0, contents, "")]):
            result = self.module.op_read_deb_metadata({"container": "deblauncher", "path": self.deb})
        self.assertFalse(result["has_install_scripts"])
        self.assertTrue(result["has_menu_entry"])
        contents = "-rw-r--r-- root/root 10 2024-01-01 00:00 ./etc/applications/gimp.desktop\n"
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, fields, ""), proc(0, "", ""), proc(0, contents, "")]):
            self.assertFalse(self.module.op_read_deb_metadata({"container": "deblauncher", "path": self.deb})["has_menu_entry"])

    def test_read_deb_metadata_menu_entry_symlinks_and_spaces(self):
        fields = "Package: discord\nVersion: 0.0.1\nArchitecture: amd64\n"
        cases = (
            (
                "-rw-r--r-- root/root 10 2024-01-01 00:00 ./usr/share/applications/discord.desktop\n",
                True,
            ),
            (
                "lrwxrwxrwx root/root 0 2024-01-01 00:00 ./usr/share/applications/discord.desktop -> ../discord/discord.desktop\n",
                True,
            ),
            (
                "lrwxrwxrwx root/root 0 2024-01-01 00:00 ./usr/bin/discord -> ../share/applications/discord.desktop\n",
                False,
            ),
            (
                "-rw-r--r-- root/root 10 2024-01-01 00:00 ./usr/share/applications/mon app.desktop\n",
                True,
            ),
        )
        for contents, expected in cases:
            with self.subTest(contents=contents):
                with mock.patch.object(
                    self.module,
                    "_enter",
                    side_effect=[proc(0, fields, ""), proc(0, "", ""), proc(0, contents, "")],
                ):
                    result = self.module.op_read_deb_metadata(
                        {"container": "deblauncher", "path": self.deb}
                    )
                self.assertEqual(result["has_menu_entry"], expected)

    def test_read_deb_metadata_invalid_cases(self):
        self.assert_host_error("invalid_deb", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": os.path.join(self.work, "absent.deb")})
        self.assert_host_error("invalid_path", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": "/tmp/x.deb"})
        with mock.patch.object(self.module, "_enter", return_value=proc(1, "", "bad")):
            self.assert_host_error("invalid_deb", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": self.deb})
        with mock.patch.object(self.module, "_enter", return_value=proc(0, "Package: gimp\n", "")):
            self.assert_host_error("invalid_deb", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": self.deb})
        fields = "Package: Gimp\nVersion: 1.0\nArchitecture: amd64\n"
        with mock.patch.object(self.module, "_enter", return_value=proc(0, fields, "")):
            self.assert_host_error("invalid_deb", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": self.deb})
        for bad_fields in (
            "Package: gimp\nVersion: 1.0-\nArchitecture: amd64\n",
            "Package: gimp\nVersion: 1.0\nArchitecture: AMD64\n",
        ):
            with self.subTest(fields=bad_fields):
                with mock.patch.object(self.module, "_enter", return_value=proc(0, bad_fields, "")):
                    self.assert_host_error("invalid_deb", self.module.op_read_deb_metadata, {"container": "deblauncher", "path": self.deb})
        self.assert_host_error(
            "invalid_argument",
            self.module.op_read_deb_metadata,
            {"container": "deblauncher", "path": self.deb + "\x00"},
        )
        for script in ("preinst", "postinst", "prerm", "postrm"):
            with self.subTest(script=script):
                fields = "Package: gimp\nVersion: 2.10-1\nArchitecture: amd64\n"
                info = " new Debian package\n * %s\n" % script
                contents = "-rw-r--r-- root/root 10 2024-01-01 00:00 ./usr/share/applications/gimp.desktop\n"
                with mock.patch.object(
                    self.module,
                    "_enter",
                    side_effect=[proc(0, fields, ""), proc(0, info, ""), proc(0, contents, "")],
                ):
                    result = self.module.op_read_deb_metadata({"container": "deblauncher", "path": self.deb})
                self.assertTrue(result["has_install_scripts"])

    def test_simulate_install_update_failure_and_reinstall(self):
        with mock.patch.object(self.module, "_enter", side_effect=[proc(1, "", "réseau")]) as enter:
            result = self.module.op_simulate_install({"container": "deblauncher", "path": self.deb})
        self.assertEqual(result["simulate"], None)
        self.assertEqual(enter.call_count, 1)
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, "", ""), proc(0, "simulation", ""), proc(0, "sizes", "")]) as enter:
            result = self.module.op_simulate_install({"container": "deblauncher", "path": self.deb, "reinstall": True})
        self.assertEqual(result["simulate"]["stdout"], "simulation")
        self.assertEqual(result["sizes"]["stdout"], "sizes")
        self.assertEqual(enter.call_args_list[0][0][1], ROOT_APT + ["apt-get", "update"])
        self.assertEqual(enter.call_args_list[1][0][1], APT_ENV + ["apt-get", "--simulate", "install", "--reinstall", self.deb])
        self.assertEqual(enter.call_args_list[2][0][1], ROOT_APT + ["apt-get", "--print-uris", "-y", "install", "--reinstall", self.deb])
        self.assert_host_error("invalid_argument", self.module.op_simulate_install, {"container": "deblauncher", "path": self.deb, "reinstall": 1})
        self.assert_host_error("invalid_path", self.module.op_simulate_install, {"container": "deblauncher", "path": "/tmp/evil.deb"})
        with mock.patch.object(
            self.module, "_enter", side_effect=[proc(0, "", ""), proc(100, "", "conflit")]
        ):
            result = self.module.op_simulate_install({"container": "deblauncher", "path": self.deb})
        self.assertEqual(result["simulate"]["returncode"], 100)
        self.assertEqual(result["simulate"]["stderr"], "conflit")
        self.assertIsNone(result["sizes"])

    def test_simulate_install_sizes_failure_keeps_simulation_valid(self):
        with mock.patch.object(
            self.module,
            "_enter",
            side_effect=[
                proc(0, "", ""),
                proc(0, "simulation", ""),
                proc(1, "", "refus"),
            ],
        ) as enter:
            result = self.module.op_simulate_install(
                {"container": "deblauncher", "path": self.deb}
            )
        self.assertEqual(result["simulate"]["returncode"], 0)
        self.assertEqual(result["simulate"]["stdout"], "simulation")
        self.assertEqual(result["sizes"]["returncode"], 1)
        self.assertEqual(
            enter.call_args_list[2][0][1],
            ROOT_APT + ["apt-get", "--print-uris", "-y", "install", self.deb],
        )

    def test_install_deb_marks_manual_only_on_success(self):
        installed = proc(0, "libasound2t64 installed\nlibpulse0 installed\n", "")
        with mock.patch.object(
            self.module,
            "_enter",
            side_effect=[installed, proc(0, "", ""), proc(0, "", "")],
        ) as enter:
            result = self.module.op_install_deb({"container": "deblauncher", "path": self.deb, "package": "gimp", "reinstall": True})
        self.assertIsNotNone(result["mark_manual"])
        self.assertEqual(
            result["base_libraries"], {"installed": [], "result": None}
        )
        self.assertEqual(
            enter.call_args_list[0][0][1],
            APT_ENV
            + ["dpkg-query", "-W", "-f=${Package} ${db:Status-Status}\\n",
               "libasound2t64", "libasound2", "libpulse0"],
        )
        self.assertEqual(enter.call_args_list[1][0][1], ROOT_APT + ["apt-get", "install", "-y", "--reinstall", self.deb])
        self.assertEqual(enter.call_args_list[2][0][1], ROOT_APT + ["apt-mark", "manual", "gimp"])
        with mock.patch.object(
            self.module,
            "_enter",
            side_effect=[installed, proc(1, "", "échec")],
        ) as enter:
            result = self.module.op_install_deb({"container": "deblauncher", "path": self.deb, "package": "gimp"})
        self.assertIsNone(result["mark_manual"])
        self.assertEqual(enter.call_count, 2)

    def test_base_libraries_all_installed_runs_only_dpkg_query(self):
        with mock.patch.object(
            self.module,
            "_enter",
            return_value=proc(
                0, "libasound2t64 installed\nlibpulse0 installed\n", ""
            ),
        ) as enter:
            result = self.module._ensure_base_libraries("deblauncher")
        self.assertEqual(result, {"installed": [], "result": None})
        self.assertEqual(enter.call_count, 1)
        self.assertEqual(enter.call_args[0][1][:4], APT_ENV)
        self.assertEqual(enter.call_args[0][1][4], "dpkg-query")

    def test_base_libraries_prefers_libasound2t64_when_available(self):
        policy = (
            "libasound2t64:\n"
            "  Installed: (none)\n"
            "  Candidate: 1.2.12-1\n"
            "libasound2:\n"
            "  Installed: (none)\n"
            "  Candidate: (none)\n"
        )
        responses = [
            proc(0, "libasound2t64 not-installed\nlibasound2 not-installed\nlibpulse0 installed\n", ""),
            proc(0, policy, ""),
            proc(0, "ok", ""),
        ]
        with mock.patch.object(self.module, "_enter", side_effect=responses) as enter:
            result = self.module._ensure_base_libraries("deblauncher")
        self.assertEqual(result["installed"], ["libasound2t64"])
        self.assertEqual(result["result"]["returncode"], 0)
        self.assertEqual(
            enter.call_args_list[1][0][1],
            APT_ENV + ["apt-cache", "policy", "libasound2t64", "libasound2"],
        )
        self.assertEqual(
            enter.call_args_list[2][0][1],
            ROOT_APT + ["apt-get", "install", "-y", "libasound2t64"],
        )

    def test_base_libraries_falls_back_to_libasound2_without_t64_candidate(self):
        policy = (
            "libasound2t64:\n"
            "  Installed: (none)\n"
            "  Candidate: (none)\n"
            "libasound2:\n"
            "  Installed: (none)\n"
            "  Candidate: 1.2.12-1\n"
        )
        responses = [
            proc(0, "libasound2t64 not-installed\nlibasound2 not-installed\nlibpulse0 installed\n", ""),
            proc(0, policy, ""),
            proc(0, "ok", ""),
        ]
        with mock.patch.object(self.module, "_enter", side_effect=responses) as enter:
            result = self.module._ensure_base_libraries("deblauncher")
        self.assertEqual(result["installed"], ["libasound2"])
        self.assertEqual(
            enter.call_args_list[2][0][1],
            ROOT_APT + ["apt-get", "install", "-y", "libasound2"],
        )

    def test_base_libraries_no_candidate_is_ignored_and_never_raises(self):
        responses = [
            proc(0, "libasound2t64 not-installed\nlibasound2 not-installed\nlibpulse0 not-installed\n", ""),
            proc(0, "libasound2t64:\n  Candidate: (none)\n", ""),
        ]
        with mock.patch.object(self.module, "_enter", side_effect=responses) as enter:
            result = self.module._ensure_base_libraries("deblauncher")
        self.assertEqual(result, {"installed": [], "result": None})
        self.assertEqual(enter.call_count, 2)
        with mock.patch.object(
            self.module, "_enter", side_effect=self.module.HostError("timeout", "expiré")
        ):
            result = self.module._ensure_base_libraries("deblauncher")
        self.assertEqual(result, {"installed": [], "result": None})

    def test_install_deb_rejects_unowned_before_command(self):
        with mock.patch.object(self.module, "_require_owned", side_effect=self.module.HostError("container_not_owned", "x")), \
             mock.patch.object(self.module, "_enter") as enter:
            self.assert_host_error("container_not_owned", self.module.op_install_deb, {"container": "deblauncher", "path": self.deb, "package": "gimp"})
        enter.assert_not_called()

    def test_simulate_uninstall_exact_command(self):
        with mock.patch.object(self.module, "_enter", return_value=proc(0, "ok", "")) as enter:
            result = self.module.op_simulate_uninstall({"container": "deblauncher", "package": "gimp"})
        self.assertEqual(result["simulate"]["stdout"], "ok")
        self.assertEqual(enter.call_args[0][1], APT_ENV + ["apt-get", "--simulate", "remove", "--purge", "--auto-remove", "gimp"])
        self.assert_host_error("invalid_package", self.module.op_simulate_uninstall, {"container": "deblauncher", "package": "Gimp"})

    def test_uninstall_package_success_and_failure(self):
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, "", ""), proc(0, "auto", ""), proc(0, "clean", "")]) as enter:
            result = self.module.op_uninstall_package({"container": "deblauncher", "package": "gimp"})
        self.assertEqual(result["autoremove"]["stdout"], "auto")
        self.assertEqual(result["clean"]["stdout"], "clean")
        self.assertEqual(enter.call_args_list[0][0][1], ROOT_APT + ["apt-get", "remove", "--purge", "-y", "gimp"])
        self.assertEqual(enter.call_args_list[1][0][1], ROOT_APT + ["apt-get", "autoremove", "--purge", "-y"])
        self.assertEqual(enter.call_args_list[2][0][1], ROOT_APT + ["apt-get", "clean"])
        with mock.patch.object(self.module, "_enter", return_value=proc(1, "", "échec")) as enter:
            result = self.module.op_uninstall_package({"container": "deblauncher", "package": "gimp"})
        self.assertIsNone(result["autoremove"])
        self.assertIsNone(result["clean"])
        self.assertEqual(enter.call_count, 1)

    def test_package_status_states(self):
        def status(output, code=0):
            with mock.patch.object(self.module, "_enter", return_value=proc(code, output, "")):
                return self.module.op_package_status({"container": "deblauncher", "package": "gimp"})
        result = status("install ok installed\t1.2\tamd64\n")
        self.assertTrue(result["installed"])
        self.assertEqual((result["version"], result["architecture"]), ("1.2", "amd64"))
        result = status("install ok half-installed\t1.2\tamd64\n")
        self.assertFalse(result["installed"])
        self.assertEqual(result["status"], "install ok half-installed")
        result = status("deinstall ok config-files\t\t\n")
        self.assertFalse(result["installed"])
        result = status("unknown ok config-files\t\t\n")
        self.assertFalse(result["installed"])
        self.assertEqual(result["status"], "unknown ok config-files")
        result = status("", 1)
        self.assertFalse(result["installed"])
        self.assertEqual(result["status"], "")
        result = status("")
        self.assertFalse(result["installed"])

    def test_repair_dpkg_and_package_files_and_clean(self):
        status = proc(0, "install ok installed\t1.0\tamd64\n", "")
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, "", ""), proc(0, "", ""), status]) as enter:
            result = self.module.op_repair_dpkg({"container": "deblauncher", "package": "gimp"})
        self.assertEqual(result["status"]["version"], "1.0")
        self.assertEqual(enter.call_args_list[0][0][1], ROOT_APT + ["dpkg", "--configure", "-a"])
        self.assertEqual(enter.call_args_list[1][0][1], ROOT_APT + ["apt-get", "-f", "install", "-y"])
        with mock.patch.object(self.module, "_enter", return_value=proc(0, "/usr/a\n\n/usr/b\n", "")):
            self.assertEqual(self.module.op_package_files({"container": "deblauncher", "package": "gimp"}), {"files": ["/usr/a", "/usr/b"]})
        with mock.patch.object(self.module, "_enter", return_value=proc(1, "", "échec")):
            self.assert_host_error("package_files_failed", self.module.op_package_files, {"container": "deblauncher", "package": "gimp"})
        with mock.patch.object(self.module, "_enter", return_value=proc(0, "nettoyé", "")) as enter:
            self.assertEqual(self.module.op_apt_clean({"container": "deblauncher"})["clean"]["stdout"], "nettoyé")
        self.assertEqual(enter.call_args[0][1], ROOT_APT + ["apt-get", "clean"])

    def test_read_only_commands_do_not_use_sudo(self):
        os.makedirs(self.app_dir, exist_ok=True)
        calls = []

        def fake_enter(container, args, timeout=300, binary=False):
            calls.append(list(args))
            if args[:2] == ["dpkg-deb", "-f"]:
                return proc(0, "Package: gimp\nVersion: 1.0\nArchitecture: amd64\n", "")
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "/usr/share/applications/gimp.desktop\n", "")
            if args[0] == "cat":
                return proc(0, b"[Desktop Entry]\nName=GIMP\nExec=gimp\n", "")
            if args[0] == "dpkg-query":
                return proc(0, "install ok installed\t1.0\tamd64\n", "")
            if args[:2] == ["dpkg", "--print-architecture"]:
                return proc(0, "amd64\n", "")
            return proc(0, "", "")

        owned = {"exists": True, "running": False, "has_label": True}
        with mock.patch.object(self.module, "_enter", side_effect=fake_enter), \
             mock.patch.object(self.module, "_require_owned", return_value=owned):
            self.module.op_read_deb_metadata({"container": "deblauncher", "path": self.deb})
            self.module.op_package_status({"container": "deblauncher", "package": "gimp"})
            self.module.op_package_files({"container": "deblauncher", "package": "gimp"})
            self.module.op_container_architecture({"name": "deblauncher"})
            self.module.op_start_container({"name": "deblauncher"})
            self.module.op_install_menu_entry({
                "container": "deblauncher",
                "package": "gimp",
                "version": "1.0",
                "app_id": "gimp",
                "stable_run_path": RUN,
            })

        for command in calls:
            self.assertNotIn("sudo", command)
        self.assertIn(["dpkg-deb", "-f", self.deb], calls)
        self.assertIn(["dpkg-deb", "-I", self.deb], calls)
        self.assertIn(["dpkg-deb", "-c", self.deb], calls)
        self.assertIn(["dpkg-query", "-W", "-f", "${Status}\t${Version}\t${Architecture}\n", "gimp"], calls)
        self.assertIn(["dpkg", "-L", "gimp"], calls)
        self.assertIn(["dpkg", "--print-architecture"], calls)
        self.assertIn(["true"], calls)
        self.assertTrue(any(command[0] == "cat" for command in calls))

    def test_remove_temp_deb_cases(self):
        self.assertTrue(self.module.op_remove_temp_deb({"path": self.deb})["removed"])
        self.assertFalse(os.path.exists(self.deb))
        self.assertTrue(self.module.op_remove_temp_deb({"path": self.deb})["already_absent"])
        with open(self.deb, "wb") as handle:
            handle.write(b"x")
        folder = os.path.join(self.work, "dossier.deb")
        os.makedirs(folder)
        self.assert_host_error("invalid_path", self.module.op_remove_temp_deb, {"path": folder})
        self.assert_host_error("invalid_path", self.module.op_remove_temp_deb, {"path": self.work})
        outside = os.path.join(self.temp.name, "hors.deb")
        with open(outside, "wb") as handle:
            handle.write(b"x")
        external_link = os.path.join(self.work, "lien-externe.deb")
        os.symlink(outside, external_link)
        self.assert_host_error("invalid_path", self.module.op_remove_temp_deb, {"path": outside})
        self.assert_host_error("invalid_path", self.module.op_remove_temp_deb, {"path": external_link})

    def test_remove_temp_deb_symlink_inside_work_is_rejected(self):
        with open(self.deb, "wb") as handle:
            handle.write(b"x")
        link = os.path.join(self.work, "lien.deb")
        os.symlink(self.deb, link)
        self.assert_host_error("invalid_path", self.module.op_remove_temp_deb, {"path": link})
