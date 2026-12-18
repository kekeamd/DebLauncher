# Fichier réalisé avec une assistance IA.
"""Tests unitaires des .desktop, du pont Flatpak, de l'assistant hôte et du lanceur."""

import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core import desktop, host_bridge  # noqa: E402
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402

HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")
RUN_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-run")


def proc(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


def load_script(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


ORIGINAL_DESKTOP = """\
[Desktop Entry]
Type=Application
Name=GIMP
Comment=Image editor
Exec=gimp %U
Icon=gimp
Terminal=false
Categories=Graphics;
StartupWMClass=gimp

[Desktop Action new]
Name=New image
Exec=gimp --new
"""


class DesktopTest(unittest.TestCase):
    def test_build_launcher_desktop_and_rewrite(self):
        content = desktop.build_launcher_desktop(
            ORIGINAL_DESKTOP,
            "deblauncher",
            "gimp",
            "2.10.36-2",
            "gimp",
            "/opt/deblauncher/active/files/bin/deblauncher-run",
            icon_path="/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png",
        )
        keys = desktop.parse_desktop_keys(content)
        self.assertEqual(keys["Name"], "GIMP")
        self.assertEqual(keys["Comment"], "Image editor")
        self.assertEqual(keys["TryExec"], "/opt/deblauncher/active/files/bin/deblauncher-run")
        self.assertEqual(
            keys["Exec"],
            "/opt/deblauncher/active/files/bin/deblauncher-run --container "
            "deblauncher --app-id gimp -- gimp %U",
        )
        self.assertEqual(keys["X-DebLauncher-Container"], "deblauncher")
        self.assertEqual(keys["X-DebLauncher-Package"], "gimp")
        self.assertEqual(keys["X-DebLauncher-Version"], "2.10.36-2")
        self.assertEqual(keys["Icon"], "/home/user/.var/app/io.github.kekeamd.DebLauncher/icons/gimp.png")
        self.assertIn("[Desktop Action new]", content)
        self.assertIn("Exec=gimp --new", content)

        rewritten = desktop.rewrite_launcher_desktop(
            content, "/system/deblauncher/active/files/bin/deblauncher-run"
        )
        keys = desktop.parse_desktop_keys(rewritten)
        self.assertEqual(keys["TryExec"], "/system/deblauncher/active/files/bin/deblauncher-run")
        self.assertEqual(
            keys["Exec"],
            "/system/deblauncher/active/files/bin/deblauncher-run --container "
            "deblauncher --app-id gimp -- gimp %U",
        )
        self.assertEqual(keys["Name"], "GIMP")

    def test_quoting_and_validation(self):
        content = desktop.build_launcher_desktop(
            "[Desktop Entry]\nName=Test\nExec=app --open \"a b\"\n",
            "deblauncher-2",
            "test-app",
            "1.0",
            "test_app",
            "/tmp/my apps/run",
        )
        keys = desktop.parse_desktop_keys(content)
        self.assertTrue(keys["Exec"].startswith('"/tmp/my apps/run" --container deblauncher-2'))
        self.assertTrue(keys["Exec"].endswith('-- app --open "a b"'))
        with self.assertRaises(desktop.DesktopError):
            desktop.build_launcher_desktop(
                ORIGINAL_DESKTOP, "deblauncher-1", "gimp", "1.0", "gimp", "/bin/run"
            )
        with self.assertRaises(desktop.DesktopError):
            desktop.build_launcher_desktop(
                ORIGINAL_DESKTOP, "deblauncher", "gimp", "1.0", "GIMP", "/bin/run"
            )
        with self.assertRaises(desktop.DesktopError):
            desktop.rewrite_launcher_desktop("[Desktop Entry]\nName=X\n", "/bin/run")
        self.assertEqual(desktop.desktop_filename("gimp"), "io.github.kekeamd.DebLauncher.gimp.desktop")
        with self.assertRaises(desktop.DesktopError):
            desktop.desktop_filename("../evil")


class HostBridgeTest(unittest.TestCase):
    def make_deployment(self, directory):
        deployment = os.path.join(directory, "deployment")
        commit = os.path.join(deployment, "commit123")
        bin_dir = os.path.join(commit, "files", "bin")
        os.makedirs(bin_dir)
        for name in ("deblauncher-host", "deblauncher-run"):
            path = os.path.join(bin_dir, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("#!/bin/sh\n")
            os.chmod(path, 0o755)
        os.symlink("commit123", os.path.join(deployment, "active"))
        info_path = os.path.join(directory, "flatpak-info")
        with open(info_path, "w", encoding="utf-8") as handle:
            handle.write("[Instance]\napp-path=%s\n" % os.path.join(commit, "files"))
        return deployment, bin_dir, info_path

    def test_stable_bin_dir_and_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            deployment, bin_dir, info_path = self.make_deployment(directory)
            stable = host_bridge.stable_bin_dir(info_path)
            self.assertEqual(
                stable,
                os.path.join(deployment, "active", "files", "bin"),
            )
            os.symlink("autre", os.path.join(deployment, "active.new"))
            os.unlink(os.path.join(deployment, "active"))
            os.symlink("autre", os.path.join(deployment, "active"))
            with self.assertRaises(HostBridgeError) as context:
                host_bridge.stable_bin_dir(info_path)
            self.assertEqual(context.exception.code, "flatpak_active_mismatch")
            with self.assertRaises(HostBridgeError):
                host_bridge.stable_bin_dir(os.path.join(directory, "absent"))

    def test_call_success_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            _deployment, bin_dir, info_path = self.make_deployment(directory)
            calls = []

            def runner(argv, **kwargs):
                calls.append((argv, kwargs))
                return proc(0, json.dumps({"ok": True, "result": {"value": 42}}), "")

            bridge = host_bridge.HostBridge(info_path, runner=runner)
            self.assertEqual(bridge.call("container-info", {"name": "deblauncher"}), {"value": 42})
            argv, kwargs = calls[0]
            self.assertEqual(argv[0:2], ["flatpak-spawn", "--host"])
            self.assertTrue(argv[2].endswith("/active/files/bin/deblauncher-host"))
            self.assertEqual(argv[3], "container-info")
            self.assertEqual(json.loads(kwargs["input"]), {"name": "deblauncher"})

            def error_runner(argv, **kwargs):
                return proc(
                    1,
                    json.dumps(
                        {"ok": False, "error": {"code": "container_missing", "message": "absent", "detail": ""}}
                    ),
                    "",
                )

            bridge = host_bridge.HostBridge(info_path, runner=error_runner)
            with self.assertRaises(HostBridgeError) as context:
                bridge.call("start-container", {"name": "deblauncher"})
            self.assertEqual(context.exception.code, "container_missing")

            def invalid_runner(argv, **kwargs):
                return proc(0, "pas du json", "")

            bridge = host_bridge.HostBridge(info_path, runner=invalid_runner)
            with self.assertRaises(HostBridgeError) as context:
                bridge.call("package-files", {})
            self.assertEqual(context.exception.code, "host_invalid_response")

    def test_call_default_timeout_covers_long_operations(self):
        self.assertGreater(host_bridge.HOST_CALL_TIMEOUT, 1380)
        with tempfile.TemporaryDirectory() as directory:
            _deployment, _bin_dir, info_path = self.make_deployment(directory)
            captured = {}

            def runner(argv, **kwargs):
                captured.update(kwargs)
                return proc(0, json.dumps({"ok": True, "result": {}}), "")

            bridge = host_bridge.HostBridge(info_path, runner=runner)
            bridge.call("package-files", {})
            self.assertEqual(captured["timeout"], 1500)


class HostScriptBase(unittest.TestCase):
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
        self.module = load_script("deblauncher_host_test", HOST_SCRIPT)
        self.original_run = self.module._run
        self.addCleanup(self.restore_run)

    def restore_run(self):
        self.module._run = self.original_run

    def fake_run(self, responder):
        calls = []

        def run(argv, timeout=300, binary=False, env=None):
            calls.append(list(argv))
            return responder(argv, binary)

        self.module._run = run
        return calls

    def owned_container_response(self, argv, binary):
        if argv[:2] == ["podman", "inspect"]:
            return proc(
                0,
                json.dumps(
                    [
                        {
                            "State": {"Running": True},
                            "Config": {"Labels": {self.module.CONTAINER_LABEL: "1"}},
                            "Created": "2026-12-17T10:00:00Z",
                        }
                    ]
                ),
                "",
            )
        raise AssertionError("commande inattendue : %r" % (argv,))


class HostScriptTest(HostScriptBase):
    def test_temp_deb_and_path_safety(self):
        path = os.path.join(self.data, "work", "paquet.deb")
        with open(path, "wb") as handle:
            handle.write(b"deb")
        self.assertEqual(
            self.module.op_remove_temp_deb({"path": path}),
            {"removed": True, "already_absent": False},
        )
        self.assertEqual(
            self.module.op_remove_temp_deb({"path": path}),
            {"removed": False, "already_absent": True},
        )
        with self.assertRaises(self.module.HostError) as context:
            self.module.op_remove_temp_deb({"path": "/etc/passwd"})
        self.assertEqual(context.exception.code, "invalid_path")

    def test_data_folders_and_deletion_safety(self):
        gimp = os.path.join(self.home, ".config", "gimp")
        other = os.path.join(self.home, ".cache", "GIMP")
        os.makedirs(gimp)
        os.makedirs(other)
        with open(os.path.join(gimp, "gimprc"), "wb") as handle:
            handle.write(b"x" * 100)
        os.makedirs(os.path.join(self.home, ".local", "share"))
        os.symlink(gimp, os.path.join(self.home, ".config", "lien"))
        result = self.module.op_find_data_folders(
            {"hints": ["gimp", "GIMP", "lien"], "reserved": ["GIMP"]}
        )
        self.assertEqual(
            [item["path"] for item in result["folders"]],
            [gimp],
        )
        self.assertEqual(result["folders"][0]["size_bytes"], 100)
        self.assertGreater(result["folders"][0]["mtime"], 0)

        with self.assertRaises(self.module.HostError):
            self.module.op_delete_data_path({"path": os.path.join(self.home, ".config")})
        with self.assertRaises(self.module.HostError):
            self.module.op_delete_data_path({"path": os.path.join(gimp, "gimprc")})
        with self.assertRaises(self.module.HostError):
            self.module.op_delete_data_path({"path": os.path.join(self.home, ".config", "lien")})
        os.makedirs(os.path.join(gimp, "sub"))
        with self.assertRaises(self.module.HostError):
            self.module.op_delete_data_path({"path": os.path.join(gimp, "sub")})
        self.assertTrue(self.module.op_delete_data_path({"path": gimp})["deleted"])
        self.assertFalse(os.path.exists(gimp))
        self.assertTrue(self.module.op_delete_data_path({"path": gimp})["already_absent"])

    def test_desktop_scan_write_and_remove(self):
        app_dir = os.path.join(self.home, ".local", "share", "applications")
        os.makedirs(app_dir)
        path = os.path.join(app_dir, "io.github.kekeamd.DebLauncher.gimp.desktop")
        content = (
            "[Desktop Entry]\n"
            "Name=GIMP\n"
            "TryExec=/opt/run\n"
            "Exec=/opt/run --container deblauncher --app-id gimp -- gimp %U\n"
            "X-DebLauncher-Container=deblauncher\n"
            "X-DebLauncher-Package=gimp\n"
            "X-DebLauncher-Version=2.10.36-2\n"
        )
        self.module.op_write_desktop_entry({"path": path, "content": content})
        entries = self.module.op_scan_desktop_entries({})["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["container"], "deblauncher")
        self.assertEqual(entries[0]["package"], "gimp")
        suspicious = os.path.join(app_dir, "suspicious.desktop")
        with open(suspicious, "w", encoding="utf-8") as handle:
            handle.write("[Desktop Entry]\nName=Autre\n")
        with self.assertRaises(self.module.HostError):
            self.module.op_remove_managed_file({"path": suspicious})
        self.assertTrue(self.module.op_remove_managed_file({"path": path})["removed"])
        self.assertFalse(os.path.exists(path))

    def test_read_deb_metadata(self):
        path = os.path.join(self.data, "work", "gimp.deb")
        with open(path, "wb") as handle:
            handle.write(b"deb")

        def responder(argv, binary):
            if argv[:2] == ["podman", "inspect"]:
                return self.owned_container_response(argv, binary)
            if argv[:4] == ["distrobox", "enter", "deblauncher", "--"]:
                command = argv[4:]
                if command[:3] == ["dpkg-deb", "-f", path]:
                    return proc(
                        0,
                        "Package: gimp\nVersion: 2.10.36-2\nArchitecture: amd64\nDescription: test\n",
                        "",
                    )
                if command[:3] == ["dpkg-deb", "-I", path]:
                    return proc(0, " 4 bytes, 1 lines * postinst #!/bin/sh\n", "")
                if command[:3] == ["dpkg-deb", "-c", path]:
                    return proc(0, "drwxr-xr-x root/root 0 2026-01-01 ./usr/share/applications/\n-rw-r--r-- root/root 10 2026-01-01 ./usr/share/applications/gimp.desktop\n", "")
            raise AssertionError("commande inattendue : %r" % (argv,))

        self.fake_run(responder)
        metadata = self.module.op_read_deb_metadata({"container": "deblauncher", "path": path})
        self.assertEqual(
            metadata,
            {
                "package": "gimp",
                "version": "2.10.36-2",
                "architecture": "amd64",
                "has_install_scripts": True,
                "has_menu_entry": True,
            },
        )

    def test_install_menu_entry(self):
        path = os.path.join(self.data, "work", "gimp.deb")
        desktop_path = "/usr/share/applications/gimp.desktop"
        icon_path = "/usr/share/icons/hicolor/256x256/apps/gimp.png"
        stable_run = "/opt/deblauncher/active/files/bin/deblauncher-run"

        def responder(argv, binary):
            if argv[:2] == ["podman", "inspect"]:
                return self.owned_container_response(argv, binary)
            if argv[:4] == ["distrobox", "enter", "deblauncher", "--"]:
                command = argv[4:]
                if command[:3] == ["dpkg", "-L", "gimp"]:
                    return proc(0, "%s\n%s\n/usr/bin/gimp\n" % (desktop_path, icon_path), "")
                if command[:2] == ["cat", desktop_path]:
                    return proc(0, ORIGINAL_DESKTOP if not binary else ORIGINAL_DESKTOP.encode(), "")
                if command[:2] == ["cat", icon_path]:
                    return proc(0, b"\x89PNG-icone" if binary else "x", "")
            raise AssertionError("commande inattendue : %r" % (argv,))

        self.fake_run(responder)
        result = self.module.op_install_menu_entry(
            {
                "container": "deblauncher",
                "package": "gimp",
                "version": "2.10.36-2",
                "app_id": "gimp",
                "stable_run_path": stable_run,
            }
        )
        self.assertTrue(result["has_menu_entry"])
        expected_desktop = os.path.join(
            self.home, ".local", "share", "applications",
            "io.github.kekeamd.DebLauncher.gimp.desktop",
        )
        self.assertEqual(result["desktop_paths"], [expected_desktop])
        with open(expected_desktop, encoding="utf-8") as handle:
            content = handle.read()
        keys = self.module._parse_desktop_keys(content)
        self.assertEqual(keys["TryExec"], stable_run)
        self.assertEqual(
            keys["Exec"],
            stable_run + " --container deblauncher --app-id gimp -- gimp %U",
        )
        self.assertEqual(keys["X-DebLauncher-Version"], "2.10.36-2")
        expected_icon = os.path.join(self.data, "icons", "gimp.png")
        self.assertEqual(result["icon_paths"], [expected_icon])
        self.assertEqual(keys["Icon"], expected_icon)
        with open(expected_icon, "rb") as handle:
            self.assertEqual(handle.read(), b"\x89PNG-icone")
        self.assertIn("gimp", result["hints"])
        self.assertIn("GIMP", result["hints"])

    def test_simulate_install_and_apt_failure(self):
        path = os.path.join(self.data, "work", "gimp.deb")
        with open(path, "wb") as handle:
            handle.write(b"deb")

        def responder(argv, binary):
            if argv[:2] == ["podman", "inspect"]:
                return self.owned_container_response(argv, binary)
            if argv[:4] == ["distrobox", "enter", "deblauncher", "--"]:
                command = argv[4:]
                if command == ["apt-get", "update"]:
                    return proc(0, "Hit:1 http://deb.debian.org\n", "")
                if command[:3] == ["apt-get", "--simulate", "install"]:
                    self.assertIn(path, command)
                    return proc(0, "Inst gimp (2.10.36-2 amd64 [121.5 MB])\n", "")
            raise AssertionError("commande inattendue : %r" % (argv,))

        self.fake_run(responder)
        result = self.module.op_simulate_install(
            {"container": "deblauncher", "path": path}
        )
        self.assertEqual(result["update"]["returncode"], 0)
        self.assertEqual(result["simulate"]["returncode"], 0)
        self.assertIn("Inst gimp", result["simulate"]["stdout"])

        def failing_update(argv, binary):
            if argv[:2] == ["podman", "inspect"]:
                return self.owned_container_response(argv, binary)
            if argv[:4] == ["distrobox", "enter", "deblauncher", "--"] and argv[4:] == ["apt-get", "update"]:
                return proc(100, "", "E: Failed to fetch\n")
            raise AssertionError("commande inattendue : %r" % (argv,))

        self.fake_run(failing_update)
        result = self.module.op_simulate_install(
            {"container": "deblauncher", "path": path}
        )
        self.assertEqual(result["update"]["returncode"], 100)
        self.assertIsNone(result["simulate"])

    def test_timers_commands(self):
        calls = []
        self.fake_run(lambda argv, binary: calls.append(list(argv)) or proc(0, "", ""))
        result = self.module.op_arm_idle_timer(
            {"container": "deblauncher", "seconds": 45}
        )
        self.assertTrue(result["armed"])
        self.assertTrue(
            result["unit"].startswith("deblauncher-idle-deblauncher--")
        )
        argv = calls[-1]
        self.assertEqual(argv[:3], ["systemd-run", "--user", "--unit=" + result["unit"]])
        self.assertEqual(argv[3], "--on-active=45s")
        self.assertEqual(argv[-3:], [self.module._stable_host_script(), "idle-stop", "deblauncher"])
        self.module.op_cancel_idle_timer({"container": "deblauncher"})
        self.assertEqual(
            calls[-1],
            ["systemctl", "--user", "stop", "deblauncher-idle-deblauncher--*.timer"],
        )


class LauncherScriptTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "data")
        os.makedirs(self.data)
        self.env = mock.patch.dict(
            os.environ,
            {"HOME": self.temp.name, "DEBLAUNCHER_DATA_DIR": self.data},
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.module = load_script("deblauncher_run_test", RUN_SCRIPT)

    def test_parse_args(self):
        parsed = self.module._parse_args(
            ["--container", "deblauncher", "--app-id", "gimp", "--", "gimp", "%U"]
        )
        self.assertEqual(parsed, ("deblauncher", "gimp", ["gimp", "%U"]))
        with mock.patch.object(self.module, "_notify") as notify:
            self.assertIsNone(
                self.module._parse_args(
                    ["--container", "deblauncher-1", "--app-id", "gimp", "--", "gimp"]
                )
            )
            self.assertIsNone(
                self.module._parse_args(
                    ["--container", "deblauncher", "--app-id", "gimp", "--"]
                )
            )
            notify.assert_called()

    def test_refs_created_and_stale_removed(self):
        path = self.module._add_ref("deblauncher", "gimp")
        self.assertIsNotNone(path)
        self.assertTrue(os.path.exists(path))
        self.assertEqual(len(self.module._active_refs()), 1)
        stale = os.path.join(self.module._refs_dir(), "999999-1.json")
        with open(stale, "w", encoding="utf-8") as handle:
            json.dump(
                {"pid": 999999, "start_time": "1", "container": "deblauncher", "app_id": "absent"},
                handle,
            )
        self.assertEqual(len(self.module._active_refs()), 1)
        self.assertFalse(os.path.exists(stale))
        os.unlink(path)
        self.assertEqual(self.module._active_refs(), [])

    def test_operation_blocks_launch_and_idle_seconds(self):
        state_path = os.path.join(self.data, "state.json")
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump(
                {
                    "settings": {"container_idle_stop_seconds": 99999},
                    "apps": [
                        {"id": "gimp", "package_name": "gimp"},
                        {"id": "obsidian", "package_name": "obsidian"},
                    ],
                    "pending_operation": {
                        "type": "update",
                        "container_name": "deblauncher",
                        "package_name": "gimp",
                    },
                },
                handle,
            )
        self.assertTrue(
            self.module._operation_blocks_launch("deblauncher", "gimp")
        )
        self.assertFalse(
            self.module._operation_blocks_launch("deblauncher", "obsidian")
        )
        self.assertEqual(self.module._idle_seconds(), 3600)
        with open(state_path, "w", encoding="utf-8") as handle:
            json.dump({"settings": {}, "pending_operation": None}, handle)
        self.assertEqual(self.module._idle_seconds(), 120)
        self.assertFalse(
            self.module._operation_blocks_launch("deblauncher", "gimp")
        )

    def test_process_start_time(self):
        start = self.module._process_start_time(os.getpid())
        self.assertIsNotNone(start)
        self.assertIsNone(self.module._process_start_time(999999))


if __name__ == "__main__":
    unittest.main()
