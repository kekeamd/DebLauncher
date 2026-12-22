# Fichier réalisé avec une assistance IA.
"""Tests des commandes hôte : données, bureau, menus et minuteries."""
import contextlib
import errno
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST_SCRIPT = os.path.join(ROOT, "src", "bin", "deblauncher-host")
RUN = "/opt/deblauncher/active/files/bin/deblauncher-run"
MIME = "application/vnd.debian.binary-package=io.github.kekeamd.DebLauncher.desktop"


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



from test_host_commands import (  # noqa: E402
    HOST_SCRIPT,
    MIME,
    ROOT,
    RUN,
    HostTestCase,
    load_host,
    proc,
)

sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher.core.locks import process_start_time  # noqa: E402


class DataAndReferenceTest(HostTestCase):
    def test_active_references_cleans_and_filters(self):
        refs = os.path.join(self.data, "locks", "refs")
        os.makedirs(refs)

        def write(name, payload):
            with open(os.path.join(refs, name), "w", encoding="utf-8") as handle:
                if isinstance(payload, str):
                    handle.write(payload)
                else:
                    json.dump(payload, handle)

        write("valide.json", {"pid": 1234, "start_time": "42", "container": "deblauncher", "app_id": "gimp"})
        write("autre.json", {"pid": 1234, "start_time": "42", "container": "deblauncher-2", "app_id": "gimp"})
        write("app.json", {"pid": 1234, "start_time": "42", "container": "deblauncher", "app_id": "vlc"})
        write("perime.json", {"pid": 1234, "start_time": "0", "container": "deblauncher", "app_id": "x"})
        write("incomplet.json", {"pid": 1234})
        write("invalide.json", "{")
        write("orphelin.tmp", "x")
        write("note.txt", "x")
        os.symlink(os.path.join(refs, "valide.json"), os.path.join(refs, "lien.json"))
        with mock.patch.object(self.module, "_process_start_time", return_value="42"):
            active = self.module._active_references()
            self.assertEqual({item["app_id"] for item in active}, {"gimp", "vlc"})
            self.assertEqual(len(self.module._active_references("deblauncher", "gimp")), 1)
            self.assertEqual(self.module._active_references("deblauncher-2", "gimp")[0]["container"], "deblauncher-2")
            self.assertEqual(self.module._active_references(container="deblauncher", app_id="absent"), [])
        for name in ("perime.json", "incomplet.json", "invalide.json", "orphelin.tmp"):
            self.assertFalse(os.path.exists(os.path.join(refs, name)))
        self.assertTrue(os.path.exists(os.path.join(refs, "valide.json")))
        self.assertTrue(os.path.islink(os.path.join(refs, "lien.json")))
        self.assertTrue(os.path.exists(os.path.join(refs, "note.txt")))

    def test_check_app_running_validation_and_filters(self):
        refs = os.path.join(self.data, "locks", "refs")
        os.makedirs(refs)
        with open(os.path.join(refs, "a.json"), "w", encoding="utf-8") as handle:
            json.dump({"pid": 1234, "start_time": "42", "container": "deblauncher", "app_id": "gimp"}, handle)
        with mock.patch.object(self.module, "_process_start_time", return_value="42"):
            result = self.module.op_check_app_running({"container": "deblauncher", "app_id": "gimp"})
            self.assertTrue(result["running"])
            self.assertEqual(len(result["references"]), 1)
            self.assertFalse(self.module.op_check_app_running({"container": "deblauncher", "app_id": "vlc"})["running"])
        self.assert_host_error("invalid_container", self.module.op_check_app_running, {"container": "deblauncher-1"})
        self.assert_host_error("invalid_argument", self.module.op_check_app_running, {"app_id": "GIMP"})

    def test_find_data_folders_filters_size_and_symlinks(self):
        config = os.path.join(self.home, ".config")
        gimp = os.path.join(config, "gimp")
        os.makedirs(gimp)
        with open(os.path.join(gimp, "fichier"), "wb") as handle:
            handle.write(b"12345")
        cache = os.path.join(self.home, ".cache")
        os.makedirs(os.path.join(cache, "gimp"))
        with open(os.path.join(config, "simple"), "w", encoding="utf-8") as handle:
            handle.write("x")
        os.symlink(gimp, os.path.join(config, "lien"))
        result = self.module.op_find_data_folders({
            "hints": ["gimp", "gimp", "simple", "lien", "../x", "a/b", ""],
            "reserved": ["reserve"],
        })
        folders = result["folders"]
        self.assertEqual([item["path"] for item in folders], [gimp, os.path.join(cache, "gimp")])
        self.assertEqual(folders[0]["size_bytes"], 5)
        self.assertIsInstance(folders[0]["mtime"], int)
        os.makedirs(os.path.join(config, "reserve"))
        result = self.module.op_find_data_folders({"hints": ["reserve"], "reserved": ["reserve"]})
        self.assertEqual(result["folders"], [])

    def test_find_data_folders_name_variants_and_short_hints(self):
        config = os.path.join(self.home, ".config")
        for name in (
            "Freebuff",
            "freebuff-desktop",
            "free_buff",
            "freebuff-data",
            "freebuffish",
            "go",
            "Go",
            "go-autre",
            "appli",
            "appli-data",
        ):
            os.makedirs(os.path.join(config, name))
        result = self.module.op_find_data_folders({"hints": ["freebuff"]})
        names = {os.path.basename(item["path"]) for item in result["folders"]}
        self.assertEqual(
            names,
            {"Freebuff", "freebuff-desktop", "free_buff", "freebuff-data"},
        )
        for item in result["folders"]:
            self.assertEqual(item["match"], "name")
        result = self.module.op_find_data_folders({"hints": ["go"]})
        names = {os.path.basename(item["path"]) for item in result["folders"]}
        self.assertEqual(names, {"go", "Go"})
        result = self.module.op_find_data_folders(
            {"hints": ["io.github.editeur.appli"]}
        )
        names = {os.path.basename(item["path"]) for item in result["folders"]}
        self.assertEqual(names, {"appli", "appli-data"})

    def test_find_data_folders_before_new_group_and_reserved(self):
        config = os.path.join(self.home, ".config")
        state_root = os.path.join(self.home, ".local", "state")
        for path in (
            os.path.join(config, "freebuff"),
            os.path.join(config, "manicode"),
            os.path.join(config, "avant"),
            os.path.join(state_root, "manicode"),
        ):
            os.makedirs(path)
        os.makedirs(os.path.join(self.home, ".var", "app", "freebuff"))
        with open(os.path.join(config, "fichier"), "w", encoding="utf-8") as handle:
            handle.write("x")
        os.symlink(
            os.path.join(config, "freebuff"),
            os.path.join(config, "lien"),
        )
        avant = [os.path.join(config, "avant"), "/tmp/hors-racine"]
        result = self.module.op_find_data_folders(
            {"hints": ["freebuff"], "reserved": [], "before": avant}
        )
        matches = {os.path.basename(item["path"]): item["match"] for item in result["folders"]}
        self.assertEqual(
            matches,
            {"freebuff": "name", "manicode": "new"},
        )
        result = self.module.op_find_data_folders(
            {"hints": ["freebuff"], "reserved": ["Freebuff", "manicode"], "before": avant}
        )
        self.assertEqual(result["folders"], [])
        result = self.module.op_find_data_folders(
            {"hints": ["freebuff"], "reserved": [], "before": None}
        )
        self.assertEqual(
            [os.path.basename(item["path"]) for item in result["folders"]],
            ["freebuff"],
        )
        for before in ("invalide", {"x": 1}, [1], [None]):
            with self.subTest(before=before):
                self.assert_host_error(
                    "invalid_argument",
                    self.module.op_find_data_folders,
                    {"hints": [], "before": before},
                )

    def test_find_data_folders_ignores_symlinks_files_and_var_app(self):
        config = os.path.join(self.home, ".config")
        state_root = os.path.join(self.home, ".local", "state")
        appli = os.path.join(config, "appli")
        os.makedirs(appli)
        os.makedirs(state_root)
        os.makedirs(os.path.join(state_root, "appli-state"))
        os.makedirs(os.path.join(self.home, ".var", "app", "appli"))
        with open(os.path.join(config, "appli-fichier"), "w", encoding="utf-8") as handle:
            handle.write("x")
        os.symlink(appli, os.path.join(config, "appli-lien"))
        result = self.module.op_find_data_folders(
            {"hints": ["appli"], "before": []}
        )
        paths = [item["path"] for item in result["folders"]]
        self.assertIn(appli, paths)
        self.assertIn(os.path.join(state_root, "appli-state"), paths)
        self.assertFalse(any(".var/app" in path for path in paths))
        self.assertFalse(any(path.endswith("appli-fichier") for path in paths))
        self.assertFalse(any(path.endswith("appli-lien") for path in paths))
        self.assertEqual(
            {item["match"] for item in result["folders"] if item["path"] == appli},
            {"name"},
        )

    def test_list_data_folders_sorted_and_too_many(self):
        config = os.path.join(self.home, ".config")
        state_root = os.path.join(self.home, ".local", "state")
        for path in (
            os.path.join(config, "z"),
            os.path.join(config, "a"),
            os.path.join(self.home, ".local", "share"),
            state_root,
        ):
            os.makedirs(path, exist_ok=True)
        os.makedirs(os.path.join(state_root, "s"))
        with open(os.path.join(config, "fichier"), "w", encoding="utf-8") as handle:
            handle.write("x")
        os.symlink(os.path.join(config, "a"), os.path.join(config, "lien"))
        result = self.module.op_list_data_folders({})
        self.assertEqual(
            result["paths"],
            sorted(
                [
                    os.path.join(config, "a"),
                    os.path.join(config, "z"),
                    os.path.join(state_root, "s"),
                ]
            ),
        )
        self.assertNotIn("too_many", result)
        with mock.patch.object(
            self.module,
            "_root_folders",
            return_value=["/tmp/folder-%d" % index for index in range(5001)],
        ):
            result = self.module.op_list_data_folders({})
        self.assertIsNone(result["paths"])
        self.assertTrue(result["too_many"])

    def test_delete_data_path_accepts_state_root_and_rejects_var_app(self):
        state_root = os.path.join(self.home, ".local", "state")
        app = os.path.join(state_root, "appli")
        os.makedirs(os.path.join(app, "sous"))
        with self.assertRaises(self.module.HostError) as context:
            self.module.op_delete_data_path(
                {"path": os.path.join(app, "sous")}
            )
        self.assertEqual(context.exception.code, "invalid_path")
        with self.assertRaises(self.module.HostError) as context:
            self.module.op_delete_data_path(
                {"path": os.path.join(self.home, ".var", "app", "appli")}
            )
        self.assertEqual(context.exception.code, "invalid_path")
        self.assertTrue(self.module.op_delete_data_path({"path": app})["deleted"])

    def test_check_disk_space_reads_podman_graph_root(self):
        completed = proc(
            0,
            '{"store": {"graphRoot": "/var/lib/containers/storage"}}',
            "",
        )
        usage = SimpleNamespace(
            total=20 * 1024 ** 3,
            used=18 * 1024 ** 3,
            free=2 * 1024 ** 3,
        )
        with mock.patch.object(
            self.module, "_run", return_value=completed
        ) as run, mock.patch.object(
            self.module.shutil, "disk_usage", return_value=usage
        ) as disk_usage:
            result = self.module.op_check_disk_space({})
        self.assertEqual(
            result,
            {
                "path": "/var/lib/containers/storage",
                "free_bytes": 2 * 1024 ** 3,
                "total_bytes": 20 * 1024 ** 3,
            },
        )
        run.assert_called_once_with(
            ["podman", "info", "--format", "json"], timeout=30
        )
        disk_usage.assert_called_once_with("/var/lib/containers/storage")

    def test_check_disk_space_reports_podman_and_disk_errors(self):
        cases = (
            (proc(1, "", "podman en panne"), "podman_failed"),
            (proc(0, "pas du json", ""), "podman_invalid"),
            (proc(0, "{\"store\": {}}", ""), "podman_invalid"),
            (proc(0, "[]", ""), "podman_invalid"),
        )
        for completed, code in cases:
            with self.subTest(code=code, stdout=completed.stdout):
                with mock.patch.object(
                    self.module, "_run", return_value=completed
                ):
                    self.assert_host_error(
                        code, self.module.op_check_disk_space, {}
                    )
        completed = proc(
            0,
            '{"store": {"graphRoot": "/var/lib/containers/storage"}}',
            "",
        )
        with mock.patch.object(
            self.module, "_run", return_value=completed
        ), mock.patch.object(
            self.module.shutil, "disk_usage", side_effect=OSError("refus")
        ):
            self.assert_host_error(
                "disk_check_failed", self.module.op_check_disk_space, {}
            )

    def test_find_data_folders_validation(self):
        self.assert_host_error("invalid_argument", self.module.op_find_data_folders, {"hints": "gimp"})
        self.assert_host_error("invalid_argument", self.module.op_find_data_folders, {"reserved": {}})
        self.assert_host_error("invalid_argument", self.module.op_find_data_folders, {"hints": [1]})

    def test_delete_data_path_validation_and_deletion(self):
        config = os.path.join(self.home, ".config")
        gimp = os.path.join(config, "gimp")
        os.makedirs(gimp)
        with open(os.path.join(gimp, "a"), "w", encoding="utf-8") as handle:
            handle.write("x")
        for bad in (
            "relatif",
            gimp + "\x00",
            os.path.join(config, "gimp", "sous"),
            config,
            os.path.join(config, "..", "gimp"),
            "/tmp/x",
        ):
            with self.subTest(path=bad), self.assertRaises(self.module.HostError) as context:
                self.module._resolve_data_path(bad)
            self.assertEqual(context.exception.code, "invalid_path")
        missing = os.path.join(config, "absent")
        result = self.module.op_delete_data_path({"path": missing})
        self.assertTrue(result["already_absent"])
        file_path = os.path.join(config, "fichier")
        with open(file_path, "w", encoding="utf-8") as handle:
            handle.write("x")
        self.assert_host_error("invalid_path", self.module.op_delete_data_path, {"path": file_path})
        link = os.path.join(config, "lien")
        os.symlink(gimp, link)
        self.assert_host_error("invalid_path", self.module.op_delete_data_path, {"path": link})
        with mock.patch.object(self.module.shutil, "rmtree", side_effect=OSError("refus")):
            self.assert_host_error("delete_failed", self.module.op_delete_data_path, {"path": gimp})
        result = self.module.op_delete_data_path({"path": gimp})
        self.assertTrue(result["deleted"])
        self.assertFalse(os.path.exists(gimp))

    def test_idle_seconds_reads_and_clamps(self):
        state_path = os.path.join(self.data, "state.json")
        self.assertEqual(self.module._idle_seconds(), 120)

        def write(value):
            with open(state_path, "w", encoding="utf-8") as handle:
                json.dump({"settings": {"container_idle_stop_seconds": value}}, handle)

        write(5)
        self.assertEqual(self.module._idle_seconds(), 30)
        write(99999)
        self.assertEqual(self.module._idle_seconds(), 3600)
        write(True)
        self.assertEqual(self.module._idle_seconds(), 120)
        write("60")
        self.assertEqual(self.module._idle_seconds(), 120)
        with open(state_path, "w", encoding="utf-8") as handle:
            handle.write("{")
        self.assertEqual(self.module._idle_seconds(), 120)

    def test_operation_locked_absent_free_and_held(self):
        self.assertFalse(self.module._operation_locked())
        locks = os.path.join(self.data, "locks")
        os.makedirs(locks)
        lock_path = os.path.join(locks, "operation.lock")
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT)
        try:
            self.assertFalse(self.module._operation_locked())
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertTrue(self.module._operation_locked())
            fcntl.flock(fd, fcntl.LOCK_UN)
            self.assertFalse(self.module._operation_locked())
        finally:
            os.close(fd)

    def test_process_start_time_parity_and_invalid_inputs(self):
        pid = os.getpid()
        host_value = self.module._process_start_time(pid)
        core_value = process_start_time(pid)
        self.assertIsNotNone(host_value)
        self.assertTrue(host_value)
        self.assertEqual(host_value, core_value)
        for bad in ("abc", -1):
            with self.subTest(pid=bad):
                self.assertIsNone(self.module._process_start_time(bad))
        with mock.patch("builtins.open", side_effect=OSError("refus")):
            self.assertIsNone(self.module._process_start_time(pid))
        with mock.patch("builtins.open", mock.mock_open(read_data="123 (x) S 1\n")):
            self.assertIsNone(self.module._process_start_time(pid))
        with mock.patch("builtins.open", mock.mock_open(read_data="123 x S 1\n")):
            self.assertIsNone(self.module._process_start_time(pid))


class DesktopCommandsTest(HostTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(self.app_dir, exist_ok=True)

    def test_scan_desktop_entries_reads_keys_and_ignores(self):
        with open(os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.b.desktop"), "w", encoding="utf-8") as handle:
            handle.write(self.desktop_content(Name="B"))
        with open(os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.a.desktop"), "w", encoding="utf-8") as handle:
            handle.write(self.desktop_content(Name="A"))
        with open(os.path.join(self.app_dir, "autre.desktop"), "w", encoding="utf-8") as handle:
            handle.write("[Desktop Entry]\nName=Autre\nExec=autre\n")
        os.symlink(
            os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.a.desktop"),
            os.path.join(self.app_dir, "lien.desktop"),
        )
        entries = self.module.op_scan_desktop_entries({})["entries"]
        self.assertEqual([os.path.basename(item["path"]) for item in entries], [
            "io.github.kekeamd.DebLauncher.a.desktop",
            "io.github.kekeamd.DebLauncher.b.desktop",
        ])
        unreadable = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.illisible.desktop")
        with open(unreadable, "w", encoding="utf-8") as handle:
            handle.write(self.desktop_content(Name="Illisible"))
        real_open = open

        def fake_open(path, *args, **kwargs):
            if os.fspath(path) == unreadable:
                raise PermissionError("refus")
            return real_open(path, *args, **kwargs)

        with mock.patch("builtins.open", side_effect=fake_open):
            entries = self.module.op_scan_desktop_entries({})["entries"]
        self.assertNotIn(unreadable, [item["path"] for item in entries])
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["package"], "gimp")
        self.assertEqual(entries[0]["version"], "1.0")
        self.assertEqual(entries[0]["try_exec"], RUN)
        self.assertIn("--container deblauncher", entries[0]["exec"])

    def test_read_desktop_entry_success_and_errors(self):
        path = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp.desktop")
        content = self.desktop_content()
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content)
        result = self.module.op_read_desktop_entry({"path": path})
        self.assertEqual(result, {"path": path, "content": content})
        self.assert_host_error("invalid_path", self.module.op_read_desktop_entry, {"path": os.path.join(self.app_dir, "../evil.desktop")})
        self.assert_host_error("invalid_path", self.module.op_read_desktop_entry, {"path": "/etc/passwd"})
        self.assert_host_error("invalid_path", self.module.op_read_desktop_entry, {"path": os.path.join(self.app_dir, "absent.desktop")})
        link = os.path.join(self.app_dir, "lien.desktop")
        os.symlink(path, link)
        self.assert_host_error("invalid_path", self.module.op_read_desktop_entry, {"path": link})

    def test_write_desktop_entry_success_validation_and_symlink(self):
        path = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp.desktop")
        content = self.desktop_content()
        self.assertEqual(self.module.op_write_desktop_entry({"path": path, "content": content}), {"path": path})
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), content)
        self.assertEqual([name for name in os.listdir(self.app_dir) if name.endswith(".tmp")], [])
        missing_marker = "[Desktop Entry]\nExec=gimp\n"
        self.assert_host_error("invalid_argument", self.module.op_write_desktop_entry, {"path": path, "content": missing_marker})
        for key in ("X-DebLauncher-Container", "X-DebLauncher-Package", "X-DebLauncher-Version", "TryExec", "Exec"):
            with self.subTest(key=key):
                broken = self.desktop_content(**{key: ""})
                self.assert_host_error("invalid_argument", self.module.op_write_desktop_entry, {"path": path, "content": broken})
        link = os.path.join(self.app_dir, "lien.desktop")
        os.unlink(path)
        os.symlink(os.path.join(self.temp.name, "cible"), link)
        self.assert_host_error("invalid_path", self.module.op_write_desktop_entry, {"path": link, "content": content})
        self.assert_host_error("invalid_path", self.module.op_write_desktop_entry, {"path": "/etc/x.desktop", "content": content})
        self.assert_host_error("invalid_path", self.module.op_write_desktop_entry, {"path": os.path.join(self.app_dir, "x.txt"), "content": content})

    def test_set_deb_association_enable_disable_and_errors(self):
        mimeapps = os.path.join(self.home, ".config", "mimeapps.list")
        self.assertTrue(self.module.op_set_deb_association({"enabled": True})["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("[Default Applications]\n" + MIME, text)
        self.module.op_set_deb_association({"enabled": True})
        with open(mimeapps, encoding="utf-8") as handle:
            self.assertEqual(handle.read().count("application/vnd.debian.binary-package="), 1)
        with open(mimeapps, "w", encoding="utf-8") as handle:
            handle.write("[Default Applications]\n" + MIME + "\n[Added Associations]\ntext/plain=other.desktop\n")
        self.assertFalse(self.module.op_set_deb_association({"enabled": False})["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("application/vnd.debian.binary-package=", text)
        self.assertIn("text/plain=other.desktop", text)
        for value in (1, "oui", None):
            with self.subTest(value=value), self.assertRaises(self.module.HostError) as context:
                self.module.op_set_deb_association({"enabled": value})
            self.assertEqual(context.exception.code, "invalid_argument")
        with mock.patch.object(self.module, "_atomic_write_bytes", side_effect=OSError("refus")):
            self.assert_host_error("association_failed", self.module.op_set_deb_association, {"enabled": True})
        os.unlink(mimeapps)
        os.makedirs(mimeapps)
        self.assert_host_error("association_failed", self.module.op_set_deb_association, {"enabled": True})

    def test_set_deb_association_inserts_line_and_section(self):
        mimeapps = os.path.join(self.home, ".config", "mimeapps.list")
        os.makedirs(os.path.dirname(mimeapps), exist_ok=True)
        # Scénario A : section existante sans ligne .deb.
        with open(mimeapps, "w", encoding="utf-8") as handle:
            handle.write("[Default Applications]\ntext/plain=other.desktop\n")
        self.assertTrue(self.module.op_set_deb_association({"enabled": True})["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertEqual(text.count("text/plain=other.desktop"), 1)
        self.assertEqual(text.count(MIME), 1)
        section_lines = []
        section = ""
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                section = stripped
                continue
            if section == "[Default Applications]" and stripped:
                section_lines.append(stripped)
        self.assertIn("text/plain=other.desktop", section_lines)
        self.assertIn(MIME, section_lines)
        self.assertEqual(section_lines.count("text/plain=other.desktop"), 1)
        self.assertEqual(section_lines.count(MIME), 1)
        # Scénario B : fichier sans section [Default Applications].
        with open(mimeapps, "w", encoding="utf-8") as handle:
            handle.write("[Added Associations]\ntext/plain=other.desktop\n")
        self.assertTrue(self.module.op_set_deb_association({"enabled": True})["enabled"])
        with open(mimeapps, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("text/plain=other.desktop", text)
        self.assertIn("\n\n[Default Applications]\n" + MIME, text)
        self.assertEqual(text.count(MIME), 1)

    def test_remove_managed_file_desktop_and_icons(self):
        desktop = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp.desktop")
        with open(desktop, "w", encoding="utf-8") as handle:
            handle.write(self.desktop_content())
        self.assertTrue(self.module.op_remove_managed_file({"path": desktop})["removed"])
        self.assertFalse(os.path.exists(desktop))
        self.assertTrue(self.module.op_remove_managed_file({"path": desktop})["already_absent"])
        unmarked = os.path.join(self.app_dir, "autre.desktop")
        with open(unmarked, "w", encoding="utf-8") as handle:
            handle.write("[Desktop Entry]\nName=Autre\n")
        self.assert_host_error("not_owned", self.module.op_remove_managed_file, {"path": unmarked})
        self.assert_host_error("invalid_path", self.module.op_remove_managed_file, {"path": "/etc/passwd"})
        self.assert_host_error("invalid_path", self.module.op_remove_managed_file, {"path": "relatif.desktop"})
        icons = os.path.join(self.data, "icons")
        os.makedirs(icons, exist_ok=True)
        icon = os.path.join(icons, "gimp.png")
        with open(icon, "wb") as handle:
            handle.write(b"png")
        self.assertTrue(self.module.op_remove_managed_file({"path": icon})["removed"])
        with open(icon, "wb") as handle:
            handle.write(b"png")
        link = os.path.join(icons, "lien.png")
        os.symlink(icon, link)
        self.assert_host_error("invalid_path", self.module.op_remove_managed_file, {"path": link})
        folder = os.path.join(icons, "dossier.png")
        os.makedirs(folder)
        self.assert_host_error("invalid_path", self.module.op_remove_managed_file, {"path": folder})
        self.assert_host_error("invalid_path", self.module.op_remove_managed_file, {"path": icons})


class MenuEntryTest(HostTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(self.app_dir, exist_ok=True)
        patcher = mock.patch.object(self.module, "_require_owned")
        patcher.start()
        self.addCleanup(patcher.stop)

    def enter_mock(self, files, desktop_bytes, icon_bytes=None):
        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat":
                if args[1] == desktop_path:
                    return proc(0, desktop_bytes, b"") if binary else proc(0, "", "")
                if icon_bytes is not None:
                    return proc(0, icon_bytes, b"") if binary else proc(0, "", "")
                return proc(1, b"", b"absent")
            return proc(1, "", "inattendu")

        desktop_path = "/usr/share/applications/gimp-file.desktop"
        return fake_enter

    def payload(self, **overrides):
        values = {
            "container": "deblauncher",
            "package": "gimp",
            "version": "2.10",
            "app_id": "gimp_app",
            "stable_run_path": RUN,
        }
        values.update(overrides)
        return values

    def test_install_menu_entry_no_desktop(self):
        with mock.patch.object(self.module, "_enter", return_value=proc(0, "/usr/bin/gimp\n/usr/lib/gimp/x\n", "")) as enter:
            result = self.module.op_install_menu_entry(self.payload())
        self.assertFalse(result["has_menu_entry"])
        self.assertEqual(result["desktop_paths"], [])
        self.assertEqual(result["icon_paths"], [])
        self.assertEqual(result["display_name"], "gimp")
        self.assertEqual(result["hints"], ["gimp"])
        self.assertEqual(enter.call_count, 1)

    def test_install_menu_entry_success_with_icon_and_keys(self):
        desktop = (
            "[Desktop Entry]\nName=GIMP\nIcon=gimp\nStartupWMClass=Gimp\n"
            "Exec=gimp %U\nTryExec=gimp\nActions=new;\n"
            "[Desktop Action new]\nExec=gimp --new\n"
        )
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.svg",
            "/usr/share/icons/hicolor/48x48/apps/gimp.png",
            "/usr/share/hicolor/48x48/apps/gimp.png",
        ]
        fake_enter = self.enter_mock(files, desktop.encode("utf-8"), b"PNG")
        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        target = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp-file.desktop")
        icon = os.path.join(self.data, "icons", "gimp_app--gimp-file.png")
        self.assertTrue(result["has_menu_entry"])
        self.assertEqual(result["desktop_paths"], [target])
        self.assertEqual(result["icon_paths"], [icon])
        self.assertEqual(result["display_name"], "GIMP")
        self.assertEqual(result["hints"], ["gimp", "GIMP", "gimp-file", "Gimp"])
        with open(target, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("TryExec=" + RUN + "\n", text)
        self.assertIn("Exec=%s --container deblauncher --app-id gimp_app -- gimp %%U\n" % RUN, text)
        self.assertIn("X-DebLauncher-Container=deblauncher\n", text)
        self.assertIn("X-DebLauncher-Package=gimp\n", text)
        self.assertIn("X-DebLauncher-Version=2.10\n", text)
        self.assertIn("Icon=" + icon + "\n", text)
        self.assertNotIn("[Desktop Action", text)
        self.assertNotIn("Actions=", text)
        with open(icon, "rb") as handle:
            self.assertEqual(handle.read(), b"PNG")
        self.assertEqual([name for name in os.listdir(self.app_dir) if name.endswith(".tmp")], [])

    def icon_result(self, files, icon_value="gimp", fail_icon=False):
        desktop = "[Desktop Entry]\nName=GIMP\nIcon=%s\nExec=gimp\n" % icon_value
        desktop_path = "/usr/share/applications/gimp-file.desktop"
        seen = []

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat":
                seen.append(args[1])
                if args[1] == desktop_path:
                    return proc(0, desktop.encode("utf-8"), b"")
                if fail_icon:
                    return proc(1, b"", b"absent")
                return proc(0, b"ICON", b"")
            return proc(1, "", "inattendu")

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        return result, seen

    def test_install_menu_entry_icon_extension_and_length_choice(self):
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/z/gimp.xpm",
            "/usr/share/icons/a/gimp.svg",
        ]
        result, seen = self.icon_result(files)
        self.assertEqual(result["icon_paths"], [os.path.join(self.data, "icons", "gimp_app--gimp-file.svg")])
        self.assertEqual(seen[-1], "/usr/share/icons/a/gimp.svg")
        result, seen = self.icon_result([files[0], "/usr/share/icons/z/gimp.xpm"])
        self.assertEqual(result["icon_paths"], [os.path.join(self.data, "icons", "gimp_app--gimp-file.xpm")])
        self.assertTrue(seen[-1].endswith(".xpm"))
        shorter = [
            files[0],
            "/usr/share/icons/bb/gimp.png",
            "/usr/share/icons/a/gimp.png",
        ]
        result, seen = self.icon_result(shorter)
        self.assertEqual(result["icon_paths"], [os.path.join(self.data, "icons", "gimp_app--gimp-file.png")])
        self.assertEqual(seen[-1], "/usr/share/icons/a/gimp.png")

    def test_install_menu_entry_existing_icon_kept_when_new_read_fails(self):
        icons = os.path.join(self.data, "icons")
        os.makedirs(icons, exist_ok=True)
        existing = os.path.join(icons, "gimp_app.png")
        with open(existing, "wb") as handle:
            handle.write(b"OLD")
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.png",
        ]
        result, _seen = self.icon_result(files, fail_icon=True)
        self.assertEqual(result["icon_paths"], [])
        with open(existing, "rb") as handle:
            self.assertEqual(handle.read(), b"OLD")
        target = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp-file.desktop")
        with open(target, encoding="utf-8") as handle:
            self.assertIn("Icon=gimp\n", handle.read())

    def _run_menu(self, files, desktop, icon_bytes=None):
        fake_enter = self.enter_mock(files, desktop, icon_bytes)
        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            return self.module.op_install_menu_entry(self.payload())

    def test_install_menu_entry_desktop_read_failures(self):
        files = ["/usr/share/applications/gimp-file.desktop"]
        # Lecture en échec : cat renvoie un code non nul.
        with mock.patch.object(self.module, "_require_owned"), mock.patch.object(
            self.module, "_enter", side_effect=[proc(0, "\n".join(files) + "\n", ""), proc(1, b"", b"absent")]
        ):
            self.assert_host_error("menu_failed", self.module.op_install_menu_entry, self.payload())
        with mock.patch.object(self.module, "_require_owned"), mock.patch.object(
            self.module, "_enter", side_effect=[proc(0, "\n".join(files) + "\n", ""), proc(0, b"\xff\xfe", b"")]
        ):
            self.assert_host_error("menu_failed", self.module.op_install_menu_entry, self.payload())

    def test_install_menu_entry_symlink_target_rejected(self):
        target = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp-file.desktop")
        os.symlink(os.path.join(self.temp.name, "cible"), target)
        desktop = "[Desktop Entry]\nName=GIMP\nExec=gimp\n"
        files = ["/usr/share/applications/gimp-file.desktop"]
        with mock.patch.object(self.module, "_enter", side_effect=[proc(0, "\n".join(files) + "\n", ""), proc(0, desktop.encode(), b"")]):
            self.assert_host_error("menu_failed", self.module.op_install_menu_entry, self.payload())

    def test_install_menu_entry_empty_name_and_missing_icon(self):
        desktop = "[Desktop Entry]\nName=\nIcon=absent\nExec=gimp\n"
        files = ["/usr/share/applications/gimp-file.desktop", "/usr/share/icons/hicolor/48x48/apps/autre.png"]
        result = self._run_menu(files, desktop.encode())
        self.assertEqual(result["display_name"], "gimp")
        self.assertEqual(result["icon_paths"], [])
        self.assertEqual(result["hints"], ["gimp", "gimp-file"])

    def test_install_menu_entry_creates_one_entry_per_desktop(self):
        files = [
            "/usr/share/applications/gimp.desktop",
            "/usr/share/applications/gimp-photo.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.png",
            "/usr/share/icons/hicolor/48x48/apps/gimp-photo.svg",
        ]
        contents = {
            "/usr/share/applications/gimp.desktop": (
                "[Desktop Entry]\nType=Application\nName=GIMP\nIcon=gimp\nExec=gimp %U\n"
            ).encode("utf-8"),
            "/usr/share/applications/gimp-photo.desktop": (
                "[Desktop Entry]\nType=Application\nName=GIMP Photo\nIcon=gimp-photo\nExec=gimp --photo\n"
            ).encode("utf-8"),
            "/usr/share/icons/hicolor/48x48/apps/gimp.png": b"PNG",
            "/usr/share/icons/hicolor/48x48/apps/gimp-photo.svg": b"SVG",
        }

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat" and args[1] in contents:
                if binary:
                    return proc(0, contents[args[1]], b"")
                return proc(0, contents[args[1]].decode("utf-8"), "")
            return proc(1, b"", b"absent")

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        photo_path = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp-photo.desktop")
        main_path = os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp.desktop")
        photo_icon = os.path.join(self.data, "icons", "gimp_app--gimp-photo.svg")
        main_icon = os.path.join(self.data, "icons", "gimp_app--gimp.png")
        self.assertTrue(result["has_menu_entry"])
        self.assertEqual(result["desktop_paths"], [photo_path, main_path])
        self.assertEqual(result["icon_paths"], [photo_icon, main_icon])
        self.assertEqual(result["display_name"], "GIMP")
        self.assertEqual(
            result["hints"], ["gimp", "GIMP Photo", "gimp-photo", "GIMP"]
        )
        with open(photo_path, encoding="utf-8") as handle:
            photo_text = handle.read()
        with open(main_path, encoding="utf-8") as handle:
            main_text = handle.read()
        self.assertIn(
            "Exec=%s --container deblauncher --app-id gimp_app -- gimp --photo\n" % RUN,
            photo_text,
        )
        self.assertIn("Icon=" + photo_icon + "\n", photo_text)
        self.assertIn(
            "Exec=%s --container deblauncher --app-id gimp_app -- gimp %%U\n" % RUN,
            main_text,
        )
        self.assertIn("Icon=" + main_icon + "\n", main_text)
        with open(photo_icon, "rb") as handle:
            self.assertEqual(handle.read(), b"SVG")
        with open(main_icon, "rb") as handle:
            self.assertEqual(handle.read(), b"PNG")

    def test_install_menu_entry_strips_desktop_actions(self):
        desktop = (
            "[Desktop Entry]\nType=Application\nName=GIMP\nExec=gimp %U\n"
            "Actions=new;open;\n\n"
            "[Desktop Action new]\nName=New\nExec=gimp --new\n\n"
            "[Desktop Action open]\nName=Open\nExec=gimp --open\n"
        )
        files = ["/usr/share/applications/gimp-file.desktop"]
        result = self._run_menu(files, desktop.encode())
        with open(result["desktop_paths"][0], encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("[Desktop Action", text)
        self.assertNotIn("Actions=", text)
        self.assertNotIn("gimp --new", text)
        self.assertNotIn("gimp --open", text)
        self.assertIn("Name=GIMP\n", text)
        self.assertIn(
            "Exec=%s --container deblauncher --app-id gimp_app -- gimp %%U\n" % RUN,
            text,
        )

    def test_install_menu_entry_ignores_nodisplay_hidden_and_non_application(self):
        files = [
            "/usr/share/applications/a.desktop",
            "/usr/share/applications/b.desktop",
            "/usr/share/applications/c.desktop",
            "/usr/share/applications/d.desktop",
        ]
        contents = {
            "/usr/share/applications/a.desktop": "[Desktop Entry]\nType=Application\nName=A\nNoDisplay=true\nExec=a\n",
            "/usr/share/applications/b.desktop": "[Desktop Entry]\nType=Application\nName=B\nHidden=true\nExec=b\n",
            "/usr/share/applications/c.desktop": "[Desktop Entry]\nType=Link\nName=C\nExec=c\n",
            "/usr/share/applications/d.desktop": "[Desktop Entry]\nType=Application\nName=D\nExec=d\n",
        }

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat" and args[1] in contents:
                return proc(0, contents[args[1]].encode("utf-8"), b"") if binary else proc(0, "", "")
            return proc(1, b"", b"absent")

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        self.assertEqual(
            result["desktop_paths"],
            [os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--d.desktop")],
        )
        self.assertEqual(result["display_name"], "D")
        self.assertEqual(result["icon_paths"], [])

    def test_install_menu_entry_all_desktops_ignored_returns_no_menu(self):
        files = ["/usr/share/applications/a.desktop"]
        for text in (
            "[Desktop Entry]\nName=A\nNoDisplay=true\nExec=a\n",
            "[Desktop Entry]\nName=A\nHidden=true\nExec=a\n",
            "[Desktop Entry]\nType=Link\nName=A\nExec=a\n",
            "[Desktop Entry]\nName=A\n",
            "[Desktop Entry]\nName=A\nExec=a\x00\n",
        ):
            with self.subTest(text=text):
                def fake_enter(container, args, timeout=300, binary=False, desktop=text):
                    if args[:2] == ["dpkg", "-L"]:
                        return proc(0, "\n".join(files) + "\n", "")
                    return proc(0, desktop.encode("utf-8"), b"")

                with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
                    result = self.module.op_install_menu_entry(self.payload())
                self.assertFalse(result["has_menu_entry"])
                self.assertEqual(result["desktop_paths"], [])
                self.assertEqual(result["icon_paths"], [])
                self.assertEqual(result["display_name"], "gimp")
                self.assertEqual(result["hints"], ["gimp"])
                self.assertEqual(
                    [name for name in os.listdir(self.app_dir)], []
                )
                icons_dir = os.path.join(self.data, "icons")
                if os.path.isdir(icons_dir):
                    self.assertEqual(os.listdir(icons_dir), [])

    def test_install_menu_entry_invalid_desktop_id_uses_entry_number(self):
        files = ["/usr/share/applications/mon app.desktop"]
        desktop = "[Desktop Entry]\nType=Application\nName=App\nExec=app\n"

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            return proc(0, desktop.encode("utf-8"), b"") if binary else proc(0, "", "")

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        self.assertEqual(
            result["desktop_paths"],
            [os.path.join(self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--entry1.desktop")],
        )

    def test_install_menu_entry_rejects_invalid_stable_run_path(self):
        for bad in ("deblauncher-run", "/opt/bin/deblauncher-run\nx"):
            with self.subTest(stable_run_path=bad):
                with mock.patch.object(self.module, "_require_owned") as require, \
                     mock.patch.object(self.module, "_enter") as enter:
                    error = self.assert_host_error(
                        "invalid_argument",
                        self.module.op_install_menu_entry,
                        self.payload(stable_run_path=bad),
                    )
                self.assertTrue(error.message)
                require.assert_not_called()
                enter.assert_not_called()

    def test_install_menu_entry_accepts_dot_slash_package_paths(self):
        desktop = b"[Desktop Entry]\nType=Application\nName=GIMP\nExec=gimp\n"
        cat_paths = []

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "./usr/share/applications/gimp.desktop\n", "")
            if args[0] == "cat":
                cat_paths.append(args[1])
                if args[1] == "/usr/share/applications/gimp.desktop":
                    return proc(0, desktop, b"") if binary else proc(0, "", "")
            return proc(1, b"", b"absent")

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            result = self.module.op_install_menu_entry(self.payload())
        target = os.path.join(
            self.app_dir, "io.github.kekeamd.DebLauncher.gimp_app--gimp.desktop"
        )
        self.assertTrue(result["has_menu_entry"])
        self.assertEqual(result["desktop_paths"], [target])
        self.assertIn("/usr/share/applications/gimp.desktop", cat_paths)
        self.assertNotIn("./usr/share/applications/gimp.desktop", cat_paths)
        self.assertTrue(os.path.isfile(target))

    def test_install_menu_entry_second_write_failure_removes_first(self):
        files = [
            "/usr/share/applications/a.desktop",
            "/usr/share/applications/b.desktop",
        ]
        contents = {
            "/usr/share/applications/a.desktop": b"[Desktop Entry]\nType=Application\nName=A\nExec=a\n",
            "/usr/share/applications/b.desktop": b"[Desktop Entry]\nType=Application\nName=B\nExec=b\n",
        }

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat" and args[1] in contents:
                return proc(0, contents[args[1]], b"") if binary else proc(0, "", "")
            return proc(1, b"", b"absent")

        original_write = self.module._atomic_write_bytes
        writes = []

        def write_or_fail(path, data, mode=0o644):
            if path.endswith(".desktop"):
                writes.append(path)
                if len(writes) == 2:
                    raise OSError("refus")
            return original_write(path, data, mode=mode)

        with mock.patch.object(self.module, "_enter", side_effect=fake_enter), \
             mock.patch.object(
                 self.module, "_atomic_write_bytes", side_effect=write_or_fail
             ):
            with self.assertRaises(self.module.HostError) as context:
                self.module.op_install_menu_entry(self.payload())
        self.assertEqual(context.exception.code, "menu_failed")
        self.assertEqual(len(writes), 2)
        self.assertEqual(
            [name for name in os.listdir(self.app_dir) if name.endswith(".desktop")],
            [],
        )


class TimerAndHelperTest(HostTestCase):
    def test_arm_idle_timer_clamps_and_errors(self):
        with mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/python3"), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            result = self.module.op_arm_idle_timer({"container": "deblauncher", "seconds": 5})
        self.assertEqual(result["seconds"], 30)
        self.assertTrue(result["armed"])
        self.assertTrue(
            result["unit"].startswith("deblauncher-idle-deblauncher--")
        )
        argv = run.call_args[0][0]
        self.assertEqual(argv[:2], ["systemd-run", "--user"])
        self.assertIn("--unit=" + result["unit"], argv)
        self.assertIn("--on-active=30s", argv)
        self.assertEqual(argv[-3:], [self.module.__file__, "idle-stop", "deblauncher"])
        with mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/python3"), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            result = self.module.op_arm_idle_timer({"container": "deblauncher", "seconds": 99999})
        self.assertEqual(result["seconds"], 3600)
        with mock.patch.dict(os.environ, {"DEBLAUNCHER_HOST_SCRIPT": "/opt/script"}), \
             mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/python3"), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            self.module.op_arm_idle_timer({"container": "deblauncher", "seconds": 45})
        self.assertEqual(run.call_args[0][0][-3], "/opt/script")
        with mock.patch.dict(os.environ, {"DEBLAUNCHER_HOST_SCRIPT": "relatif/script"}), \
             mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/python3"), \
             mock.patch.object(self.module, "_run", return_value=proc(0, "", "")) as run:
            self.module.op_arm_idle_timer({"container": "deblauncher", "seconds": 45})
        self.assertEqual(run.call_args[0][0][-3], self.module.__file__)
        for value in (True, "30", 30.5, None):
            with self.subTest(value=value), self.assertRaises(self.module.HostError) as context:
                self.module.op_arm_idle_timer({"container": "deblauncher", "seconds": value})
            self.assertEqual(context.exception.code, "invalid_argument")
        with mock.patch.object(self.module.shutil, "which", return_value="/usr/bin/python3"), \
             mock.patch.object(self.module, "_run", return_value=proc(1, "", "échec")):
            self.assert_host_error("timer_failed", self.module.op_arm_idle_timer, {"container": "deblauncher", "seconds": 30})

    def test_cancel_idle_timer_propagates_returncode(self):
        with mock.patch.object(self.module, "_run", return_value=proc(3, "", "")) as run:
            result = self.module.op_cancel_idle_timer({"container": "deblauncher"})
        self.assertEqual(result, {"cancelled": True, "returncode": 3})
        argv = run.call_args[0][0]
        self.assertEqual(
            argv,
            [
                "systemctl", "--user", "stop",
                "deblauncher-idle-deblauncher--*.timer",
            ],
        )

    def test_arm_idle_timer_uses_unique_units_and_safe_pattern(self):
        import fnmatch

        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/python3"
        ), mock.patch.object(
            self.module, "_run", return_value=proc(0, "", "")
        ) as run:
            first = self.module.op_arm_idle_timer(
                {"container": "deblauncher", "seconds": 45}
            )
            second = self.module.op_arm_idle_timer(
                {"container": "deblauncher", "seconds": 45}
            )
        self.assertNotEqual(first["unit"], second["unit"])
        pattern = self.module._timer_cancel_pattern("deblauncher")
        self.assertEqual(run.call_count, 4)
        self.assertEqual(
            run.call_args_list[0][0][0],
            ["systemctl", "--user", "stop", pattern],
        )
        arm_calls = [
            call[0][0]
            for call in run.call_args_list
            if call[0][0][:2] == ["systemd-run", "--user"]
        ]
        self.assertEqual(len(arm_calls), 2)
        self.assertIn("--unit=" + first["unit"], arm_calls[0])
        self.assertIn("--unit=" + second["unit"], arm_calls[1])
        self.assertTrue(
            fnmatch.fnmatch(first["unit"] + ".timer", pattern)
        )
        other = self.module._timer_unit("deblauncher-2") + ".timer"
        self.assertFalse(fnmatch.fnmatch(other, pattern))

    def test_arm_idle_timer_stops_pending_timers_first(self):
        pattern = self.module._timer_cancel_pattern("deblauncher")
        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/python3"
        ), mock.patch.object(
            self.module, "_run", return_value=proc(0, "", "")
        ) as run:
            result = self.module.op_arm_idle_timer(
                {"container": "deblauncher", "seconds": 30}
            )
        self.assertTrue(result["armed"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(
            run.call_args_list[0][0][0],
            ["systemctl", "--user", "stop", pattern],
        )
        self.assertEqual(run.call_args_list[0][1], {"timeout": 30})
        self.assertEqual(run.call_args_list[1][0][0][:2], ["systemd-run", "--user"])

    def test_arm_idle_timer_continues_when_stop_fails(self):
        results = [proc(1, "", "échec"), proc(0, "", "")]
        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/python3"
        ), mock.patch.object(
            self.module, "_run", side_effect=results
        ) as run:
            result = self.module.op_arm_idle_timer(
                {"container": "deblauncher", "seconds": 30}
            )
        self.assertTrue(result["armed"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0][0][0][:3], ["systemctl", "--user", "stop"])
        self.assertEqual(run.call_args_list[1][0][0][:2], ["systemd-run", "--user"])

    def test_idle_stop_rearm_uses_a_new_unit_name(self):
        calls = []

        def fake_run(argv, **_kwargs):
            calls.append(list(argv))
            return proc(0, "", "")

        with mock.patch.object(
            self.module.shutil, "which", return_value="/usr/bin/python3"
        ), mock.patch.object(
            self.module, "_run", side_effect=fake_run
        ):
            first = self.module.op_arm_idle_timer(
                {"container": "deblauncher", "seconds": 45}
            )
            with mock.patch.object(
                self.module, "_operation_locked", return_value=False
            ), mock.patch.object(
                self.module, "_active_references", return_value=[]
            ), mock.patch.object(
                self.module, "_container_has_processes", return_value=True
            ):
                result = self.module.op_idle_stop({"container": "deblauncher"})
        self.assertEqual(result, {"stopped": False, "reason": "processes"})
        units = [
            argv[2].split("=", 1)[1]
            for argv in calls
            if argv[:2] == ["systemd-run", "--user"]
            and argv[2].startswith("--unit=")
        ]
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0], first["unit"])
        self.assertNotEqual(units[0], units[1])
        self.assertTrue(
            units[1].startswith("deblauncher-idle-deblauncher--")
        )

    def test_idle_stop_reasons(self):
        with mock.patch.object(self.module, "_operation_locked", return_value=True):
            self.assertEqual(self.module.op_idle_stop({"container": "deblauncher"}), {"stopped": False, "reason": "operation"})
        with mock.patch.object(self.module, "_operation_locked", return_value=False), \
             mock.patch.object(self.module, "_active_references", return_value=[{"pid": 1}]):
            self.assertEqual(self.module.op_idle_stop({"container": "deblauncher"}), {"stopped": False, "reason": "references"})
        with mock.patch.object(self.module, "_operation_locked", return_value=False), \
             mock.patch.object(self.module, "_active_references", return_value=[]), \
             mock.patch.object(self.module, "_container_has_processes", return_value=True), \
             mock.patch.object(self.module, "_idle_seconds", return_value=90), \
             mock.patch.object(self.module, "op_arm_idle_timer") as arm:
            result = self.module.op_idle_stop({"container": "deblauncher"})
        self.assertEqual(result, {"stopped": False, "reason": "processes"})
        arm.assert_called_once_with({"container": "deblauncher", "seconds": 90})
        with mock.patch.object(self.module, "_operation_locked", return_value=False), \
             mock.patch.object(self.module, "_active_references", return_value=[]), \
             mock.patch.object(self.module, "_container_has_processes", return_value=False), \
             mock.patch.object(self.module, "op_stop_container", return_value={"name": "deblauncher", "running": False, "already_stopped": True}) as stop:
            result = self.module.op_idle_stop({"container": "deblauncher"})
        self.assertEqual(result, {"stopped": True, "reason": "stopped"})
        stop.assert_called_once_with({"name": "deblauncher"})
        with mock.patch.object(self.module, "_operation_locked", return_value=False), \
             mock.patch.object(self.module, "_active_references", return_value=[]), \
             mock.patch.object(self.module, "_container_has_processes", return_value=False), \
             mock.patch.object(self.module, "op_stop_container", side_effect=self.module.HostError("container_missing", "absent")):
            self.assert_host_error("container_missing", self.module.op_idle_stop, {"container": "deblauncher"})

    def test_idle_stop_waits_for_container_lock_held_by_launch(self):
        lock_path = os.path.join(
            self.module._locks_dir(),
            self.module.CONTAINER_LOCK_NAME % "deblauncher",
        )
        os.makedirs(os.path.dirname(lock_path), exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with mock.patch.object(self.module, "CONTAINER_LOCK_TIMEOUT", 0.0), \
                 mock.patch.object(self.module, "_operation_locked") as operation, \
                 mock.patch.object(self.module, "_active_references") as refs, \
                 mock.patch.object(self.module, "_container_has_processes") as processes, \
                 mock.patch.object(self.module, "op_stop_container") as stop, \
                 mock.patch.object(self.module, "op_arm_idle_timer") as arm, \
                 mock.patch.object(self.module, "_idle_seconds", return_value=90):
                result = self.module.op_idle_stop({"container": "deblauncher"})
            self.assertEqual(result, {"stopped": False, "reason": "locked"})
            self.assertFalse(operation.called)
            self.assertFalse(refs.called)
            self.assertFalse(processes.called)
            self.assertFalse(stop.called)
            arm.assert_called_once_with({"container": "deblauncher", "seconds": 90})
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        check = self.module._acquire_lock(lock_path, 0.0)
        self.assertIsNotNone(check)
        self.module._release_lock(check)

    def test_idle_stop_releases_container_lock_after_stop(self):
        with mock.patch.object(self.module, "_operation_locked", return_value=False), \
             mock.patch.object(self.module, "_active_references", return_value=[]), \
             mock.patch.object(self.module, "_container_has_processes", return_value=False), \
             mock.patch.object(self.module, "op_stop_container", return_value={"name": "deblauncher", "running": False, "already_stopped": False}):
            result = self.module.op_idle_stop({"container": "deblauncher"})
        self.assertEqual(result, {"stopped": True, "reason": "stopped"})
        lock_path = os.path.join(
            self.module._locks_dir(),
            self.module.CONTAINER_LOCK_NAME % "deblauncher",
        )
        check = self.module._acquire_lock(lock_path, 0.0)
        self.assertIsNotNone(check)
        self.module._release_lock(check)

    def _fake_proc_entry(self, proc_root, pid, comm, cgroup):
        folder = os.path.join(proc_root, str(pid))
        if cgroup is None:
            os.makedirs(folder)
            return
        os.makedirs(folder)
        with open(os.path.join(folder, "cgroup"), "w", encoding="utf-8") as handle:
            handle.write(cgroup)
        with open(os.path.join(folder, "comm"), "w", encoding="utf-8") as handle:
            handle.write(comm + "\n")

    def test_container_process_names_filters_by_cgroup_and_main_pid(self):
        container_id = "a" * 64
        with tempfile.TemporaryDirectory() as proc_root:
            self._fake_proc_entry(proc_root, 100, "gimp", "0::/libpod-%s.scope" % container_id)
            self._fake_proc_entry(proc_root, 101, "msedge", "0::/user.slice/autre.scope")
            self._fake_proc_entry(proc_root, 102, "init", "0::/libpod-%s.scope" % container_id)
            os.makedirs(os.path.join(proc_root, "self"))
            names = self.module._container_process_names(container_id, 102, proc_root)
        self.assertEqual(names, {"gimp"})

    def test_container_has_processes(self):
        container_id = "b" * 64
        running = {"exists": True, "running": True, "has_label": True, "created": "", "size": None}
        inspected = proc(0, "%s 100\n" % container_id, "")

        def run_case(entries, inspect=None):
            with tempfile.TemporaryDirectory() as proc_root:
                self._fake_proc_entry(
                    proc_root,
                    100,
                    "init",
                    "0::/libpod-%s.scope" % container_id if entries.get("main", True) else "0::/autre.scope",
                )
                for pid, comm in entries.get("processes", []):
                    self._fake_proc_entry(proc_root, pid, comm, "0::/libpod-%s.scope" % container_id)
                for pid, comm in entries.get("host", []):
                    self._fake_proc_entry(proc_root, pid, comm, "0::/autre.scope")
                result = inspect if inspect is not None else inspected
                with mock.patch.object(self.module, "_container_info", return_value=running), \
                     mock.patch.object(self.module, "_run", return_value=result) as run:
                    value = self.module._container_has_processes("deblauncher", proc_root)
                self.assertEqual(
                    run.call_args[0][0],
                    ["podman", "inspect", "--format", "{{.Id}} {{.State.Pid}}", "deblauncher"],
                )
                return value

        self.assertTrue(run_case({"processes": [(101, "gimp")], "host": [(201, "msedge")]}))
        self.assertFalse(run_case({"processes": [(101, "sleep"), (102, "entrypoint"), (103, "bash")]}))
        self.assertTrue(run_case({"main": False, "processes": [(101, "gimp")]}))
        self.assertTrue(run_case({"processes": [(101, "gimp")]}, proc(1, "", "échec")))
        self.assertTrue(run_case({"processes": [(101, "gimp")]}, proc(0, "sortie invalide", "")))
        with mock.patch.object(self.module, "_container_info", return_value=dict(running, running=False)), \
             mock.patch.object(self.module, "_run") as run:
            self.assertFalse(self.module._container_has_processes("deblauncher"))
        run.assert_not_called()

    def test_acquire_lock_retries_then_times_out(self):
        path = os.path.join(self.temp.name, "verrou.lock")
        first = self.module._acquire_lock(path, 0.0)
        self.assertIsNotNone(first)
        try:
            with mock.patch.object(
                self.module.time, "sleep", wraps=time.sleep
            ) as sleep:
                second = self.module._acquire_lock(path, 0.15)
            self.assertIsNone(second)
            self.assertGreaterEqual(sleep.call_count, 1)
        finally:
            self.module._release_lock(first)

    def test_acquire_lock_closes_fd_on_unexpected_flock_error(self):
        path = os.path.join(self.temp.name, "verrou.lock")
        error = OSError(errno.EBADF, "mauvais descripteur")
        with mock.patch.object(self.module.os, "open", return_value=4242), \
             mock.patch.object(self.module.fcntl, "flock", side_effect=error), \
             mock.patch.object(self.module.os, "close") as close:
            with self.assertRaises(OSError) as context:
                self.module._acquire_lock(path, 0.1)
        self.assertIs(context.exception, error)
        close.assert_called_once_with(4242)

    def test_container_has_processes_invalid_pid_and_missing_cgroup(self):
        container_id = "c" * 64
        running = {
            "exists": True,
            "running": True,
            "has_label": True,
            "created": "",
            "size": None,
        }

        def has_processes(proc_root, inspect_result):
            with mock.patch.object(self.module, "_container_info", return_value=running), \
                 mock.patch.object(self.module, "_run", return_value=inspect_result):
                return self.module._container_has_processes("deblauncher", proc_root)

        with tempfile.TemporaryDirectory() as proc_root:
            self.assertTrue(
                has_processes(proc_root, proc(0, "%s abc\n" % container_id, ""))
            )
            self.assertTrue(
                has_processes(proc_root, proc(0, "%s 0\n" % container_id, ""))
            )
            os.makedirs(os.path.join(proc_root, "999999"))
            self.assertTrue(
                has_processes(proc_root, proc(0, "%s 999999\n" % container_id, ""))
            )

        with tempfile.TemporaryDirectory() as proc_root:
            scope = "0::/libpod-%s.scope" % container_id
            self._fake_proc_entry(proc_root, 100, "gimp", scope)
            self._fake_proc_entry(proc_root, 101, "x", scope)
            os.unlink(os.path.join(proc_root, "101", "comm"))
            self._fake_proc_entry(proc_root, 102, "y", scope)
            os.unlink(os.path.join(proc_root, "102", "cgroup"))
            self.assertEqual(
                self.module._container_process_names(container_id, 103, proc_root),
                {"gimp"},
            )
            self.assertEqual(
                self.module._container_process_names(
                    container_id, 103, os.path.join(proc_root, "absent")
                ),
                set(),
            )

    def test_run_environment_and_errors(self):
        with mock.patch.object(self.module.subprocess, "run", return_value=proc(0, "ok", "")) as run:
            result = self.module._run(["echo", "x"], timeout=7, env={"EXTRA": "1"}, binary=True)
        self.assertEqual(result.stdout, "ok")
        kwargs = run.call_args[1]
        self.assertIs(kwargs["text"], False)
        self.assertEqual(kwargs["timeout"], 7)
        self.assertEqual(kwargs["env"]["LC_ALL"], "C")
        self.assertEqual(kwargs["env"]["LANG"], "C")
        self.assertEqual(kwargs["env"]["DEBIAN_FRONTEND"], "noninteractive")
        self.assertEqual(kwargs["env"]["EXTRA"], "1")
        with mock.patch.object(self.module.subprocess, "run", side_effect=FileNotFoundError("x")), \
             self.assertRaises(self.module.HostError) as context:
            self.module._run(["absent"])
        self.assertEqual(context.exception.code, "tool_missing")
        with mock.patch.object(self.module.subprocess, "run", side_effect=self.module.subprocess.TimeoutExpired(["x"], 1)), \
             self.assertRaises(self.module.HostError) as context:
            self.module._run(["lent"])
        self.assertEqual(context.exception.code, "timeout")

    def test_validate_work_path(self):
        valid = os.path.join(self.work, "a.deb")
        with open(valid, "wb") as handle:
            handle.write(b"x")
        self.assertEqual(self.module._validate_work_path(valid), os.path.realpath(valid))
        outside = os.path.join(self.temp.name, "outside.deb")
        with open(outside, "wb") as handle:
            handle.write(b"x")
        link = os.path.join(self.work, "lien.deb")
        os.symlink(outside, link)
        sibling = os.path.join(self.work + "-evil", "x.deb")
        for bad in ("relatif.deb", os.path.join(self.work, "../x.deb"), self.work, outside, link, sibling, valid + "\x00", None):
            with self.subTest(value=bad), self.assertRaises(self.module.HostError) as context:
                self.module._validate_work_path(bad)
            self.assertEqual(context.exception.code, "invalid_path")

    def test_atomic_write_cleans_temporary_on_failure(self):
        target = os.path.join(self.temp.name, "cible.bin")
        with mock.patch.object(self.module.os, "replace", side_effect=OSError("refus")):
            with self.assertRaises(OSError):
                self.module._atomic_write_bytes(target, b"data")
        leftovers = [name for name in os.listdir(self.temp.name) if name.endswith(".tmp")]
        self.assertEqual(leftovers, [])
        self.assertFalse(os.path.exists(target))

    def test_desktop_helpers_parse_and_rewrite(self):
        parsed = self.module._parse_desktop_keys("[Desktop Entry]\nName=A\nName=B\n[Autre]\nName=C\n")
        self.assertEqual(parsed, {"Name": "A"})
        self.assert_host_error("invalid_argument", self.module._parse_desktop_keys, None)
        self.assertEqual(self.module._quote_exec_arg(""), '""')
        self.assert_host_error("invalid_argument", self.module._quote_exec_arg, "a\x00b")
        self.assert_host_error("invalid_argument", self.module._quote_exec_arg, 3)
        rewritten = self.module._rewrite_desktop_entry("Name=A\n", {"Name": "B", "Exec": "x"})
        self.assertEqual(rewritten, "[Desktop Entry]\nName=B\nExec=x\n")
        preserved = self.module._rewrite_desktop_entry(
            "[Desktop Entry]\nName=A\nExec=old\n[Desktop Action new]\nExec=new\n",
            {"Exec": "new"},
        )
        self.assertIn("Exec=new\n[Desktop Action new]\nExec=new", preserved)
        stripped = self.module._strip_desktop_actions(
            "[Desktop Entry]\nName=A\nActions=new;\nExec=old\n"
            "[Desktop Action new]\nExec=new\n"
        )
        self.assertEqual(stripped, "[Desktop Entry]\nName=A\nExec=old\n")


class PackageStatusNotInstalledTest(HostTestCase):
    def test_not_installed_status(self):
        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(
                 self.module,
                 "_enter",
                 return_value=proc(0, "unknown ok not-installed\t\t\n", ""),
             ):
            result = self.module.op_package_status(
                {"container": "deblauncher", "package": "gimp"}
            )
        self.assertFalse(result["installed"])
        self.assertEqual(result["status"], "unknown ok not-installed")


if __name__ == "__main__":
    unittest.main()
