# Fichier réalisé avec une assistance IA.
"""Tests de non-régression des commandes hôte : métadonnées et icônes."""

import os
import unittest
from unittest import mock

from test_host_commands import HostTestCase, RUN, proc


class HostFixesTest(HostTestCase):
    def setUp(self):
        super().setUp()
        os.makedirs(self.app_dir, exist_ok=True)
        patcher = mock.patch.object(self.module, "_require_owned")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_read_deb_metadata_rejects_invalid_versions(self):
        deb = os.path.join(self.work, "a.deb")
        with open(deb, "wb") as handle:
            handle.write(b"deb")
        for version in ("abc:1.0", ":1.0", "1.0-"):
            with self.subTest(version=version):
                fields = (
                    "Package: gimp\nVersion: %s\nArchitecture: amd64\n"
                    % version
                )
                with mock.patch.object(
                    self.module,
                    "_enter",
                    return_value=proc(0, fields, ""),
                ):
                    self.assert_host_error(
                        "invalid_deb",
                        self.module.op_read_deb_metadata,
                        {"container": "deblauncher", "path": deb},
                    )

    def payload(self):
        return {
            "container": "deblauncher",
            "package": "gimp",
            "version": "2.10",
            "app_id": "gimp_app",
            "stable_run_path": RUN,
        }

    def icon_result(self, files):
        desktop = "[Desktop Entry]\nName=GIMP\nIcon=gimp\nExec=gimp\n"
        desktop_path = "/usr/share/applications/gimp-file.desktop"

        def fake_enter(container, args, timeout=300, binary=False):
            if args[:2] == ["dpkg", "-L"]:
                return proc(0, "\n".join(files) + "\n", "")
            if args[0] == "cat":
                if args[1] == desktop_path:
                    return proc(0, desktop.encode("utf-8"), b"")
                return proc(0, b"ICON", b"")
            return proc(1, "", "inattendu")

        with mock.patch.object(self.module, "_require_owned"), \
             mock.patch.object(self.module, "_enter", side_effect=fake_enter):
            return self.module.op_install_menu_entry(self.payload())

    def test_install_menu_entry_keeps_existing_icon_files(self):
        icons = os.path.join(self.data, "icons")
        os.makedirs(icons, exist_ok=True)
        old_icon = os.path.join(icons, "gimp_app.png")
        with open(old_icon, "wb") as handle:
            handle.write(b"OLD")
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.svg",
        ]
        result = self.icon_result(files)
        new_icon = os.path.join(icons, "gimp_app--gimp-file.svg")
        self.assertEqual(result["icon_paths"], [new_icon])
        self.assertTrue(os.path.exists(old_icon))
        with open(old_icon, "rb") as handle:
            self.assertEqual(handle.read(), b"OLD")
        with open(new_icon, "rb") as handle:
            self.assertEqual(handle.read(), b"ICON")

    def test_install_menu_entry_desktop_write_failure_removes_written_icon(self):
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.png",
        ]
        original_write = self.module._atomic_write_bytes

        def write_or_fail(path, data, mode=0o644):
            if path.endswith(".desktop"):
                raise OSError("refus")
            return original_write(path, data, mode=mode)

        with mock.patch.object(
            self.module, "_atomic_write_bytes", side_effect=write_or_fail
        ):
            with self.assertRaises(self.module.HostError) as context:
                self.icon_result(files)
        self.assertEqual(context.exception.code, "menu_failed")
        self.assertFalse(
            os.path.exists(os.path.join(self.data, "icons", "gimp_app--gimp-file.png"))
        )
        applications_dir = os.path.join(
            self.home, ".local", "share", "applications"
        )
        self.assertFalse(
            os.path.exists(
                os.path.join(
                    applications_dir,
                    "io.github.kekeamd.DebLauncher.gimp_app--gimp-file.desktop",
                )
            )
        )

    def test_install_menu_entry_icon_write_failure_leaves_nothing(self):
        files = [
            "/usr/share/applications/gimp-file.desktop",
            "/usr/share/icons/hicolor/48x48/apps/gimp.png",
        ]
        with mock.patch.object(
            self.module, "_atomic_write_bytes", side_effect=OSError("refus icône")
        ):
            with self.assertRaises(self.module.HostError) as context:
                self.icon_result(files)
        self.assertEqual(context.exception.code, "menu_failed")
        applications_dir = os.path.join(
            self.home, ".local", "share", "applications"
        )
        self.assertFalse(
            os.path.exists(
                os.path.join(
                    applications_dir,
                    "io.github.kekeamd.DebLauncher.gimp_app--gimp-file.desktop",
                )
            )
        )
        self.assertFalse(
            os.path.exists(os.path.join(self.data, "icons", "gimp_app--gimp-file.png"))
        )


if __name__ == "__main__":
    unittest.main()
