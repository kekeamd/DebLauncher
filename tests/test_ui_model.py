# Fichier réalisé avec une assistance IA.
"""Tests du modèle d'affichage de l'interface, sans dépendance à GTK."""

from datetime import datetime, timezone
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from deblauncher import ui_messages  # noqa: E402
from deblauncher import ui_model  # noqa: E402
from deblauncher.controller import (  # noqa: E402
    ControllerError,
    InstallPlan,
    RemoveAllPlan,
    StartupReport,
    UninstallPlan,
    UpdatePlan,
)
from deblauncher.core.apt import AptEntry, AptPlan  # noqa: E402
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)


class FakeHost:
    """Faux hôte minimal pour vérifier la construction du contrôleur."""

    def __init__(self):
        self.calls = []

    def call(self, command, payload=None):
        self.calls.append((command, payload))
        return {}


class FakeController:
    """Contrôleur minimal pour vérifier l'ordre de démarrage."""

    def __init__(self, checks, report=None):
        self.checks = checks
        self.report = report
        self.calls = []

    def check_prerequisites(self):
        self.calls.append("check_prerequisites")
        return self.checks

    def startup(self):
        self.calls.append("startup")
        return self.report


def sample_app(**overrides):
    app = {
        "id": "gimp",
        "display_name": "GIMP",
        "package_name": "gimp",
        "version": "2.10.36-2",
        "container_name": "deblauncher",
        "status": STATUS_OK,
        "repair_reason": "",
        "desktop_entry_paths": ["/home/user/.local/share/applications/gimp.desktop"],
        "icon_paths": [],
    }
    app.update(overrides)
    return app


class UiModelTest(unittest.TestCase):
    def test_create_controller_uses_given_host_and_data_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            host = FakeHost()
            controller = ui_model.create_controller(host=host, data_dir=temp)
            self.assertIs(controller.host, host)
            self.assertEqual(controller.data_dir, os.path.abspath(temp))
            self.assertIsNone(controller.state)

    def test_bootstrap_controller_stops_on_missing_prerequisites(self):
        controller = FakeController(
            {
                "checks": {
                    "distrobox": False,
                    "podman": True,
                    "systemd_run_user": True,
                    "systemd_user_session": True,
                    "python3": True,
                },
                "all_ok": False,
            }
        )
        outcome = ui_model.bootstrap_controller(factory=lambda: controller)
        self.assertEqual(outcome["kind"], "prerequisites")
        self.assertEqual(
            outcome["missing"],
            {"distrobox": True, "systemd": False, "python": False},
        )
        self.assertEqual(controller.calls, ["check_prerequisites"])

    def test_bootstrap_controller_returns_window_after_startup(self):
        report = StartupReport(
            state_status="ok",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=False,
            show_association_prompt=False,
        )
        controller = FakeController(
            {
                "checks": {
                    "distrobox": True,
                    "podman": True,
                    "systemd_run_user": True,
                    "systemd_user_session": True,
                    "python3": True,
                },
                "all_ok": True,
            },
            report=report,
        )
        outcome = ui_model.bootstrap_controller(factory=lambda: controller)
        self.assertEqual(outcome["kind"], "window")
        self.assertIs(outcome["controller"], controller)
        self.assertIs(outcome["report"], report)
        self.assertEqual(controller.calls, ["check_prerequisites", "startup"])

    def test_open_request_accepts_one_path(self):
        self.assertEqual(
            ui_model.open_request(["/tmp/gimp.deb"]),
            {"path": "/tmp/gimp.deb", "error": False},
        )
        self.assertEqual(
            ui_model.open_request([]),
            {"path": None, "error": False},
        )

    def test_open_request_warns_and_keeps_first_for_multiple_paths(self):
        self.assertEqual(
            ui_model.open_request(["/tmp/a.deb", "/tmp/b.deb"]),
            {"path": "/tmp/a.deb", "error": True},
        )

    def test_desktop_entry_handles_deb_files(self):
        path = os.path.join(
            ROOT, "data", "io.github.kekeamd.DebLauncher.desktop"
        )
        with open(path, encoding="utf-8") as handle:
            desktop = handle.read()
        self.assertIn("Exec=io.github.kekeamd.DebLauncher %f", desktop)
        self.assertIn(
            "MimeType=application/vnd.debian.binary-package;", desktop
        )

    def test_missing_prerequisite_rows(self):
        all_ok = {
            "checks": {
                "distrobox": True,
                "podman": True,
                "systemd_run_user": True,
                "systemd_user_session": True,
                "python3": True,
            },
            "all_ok": True,
        }
        self.assertEqual(
            ui_model.missing_prerequisite_rows(all_ok),
            {"distrobox": False, "systemd": False, "python": False},
        )
        broken = {
            "checks": {
                "distrobox": True,
                "podman": False,
                "systemd_run_user": True,
                "systemd_user_session": False,
                "python3": False,
            },
            "all_ok": False,
        }
        self.assertEqual(
            ui_model.missing_prerequisite_rows(broken),
            {"distrobox": True, "systemd": True, "python": True},
        )
        self.assertEqual(
            ui_model.missing_prerequisite_rows(None),
            {"distrobox": True, "systemd": True, "python": True},
        )

    def test_app_row_model_for_ok_and_no_menu_entry(self):
        model = ui_model.app_row_model(sample_app())
        self.assertEqual(model["title"], "GIMP")
        self.assertEqual(model["subtitle"], "gimp 2.10.36-2 — deblauncher")
        self.assertEqual(model["status_text"], "OK")
        self.assertEqual(model["status_tooltip"], "")
        self.assertEqual(model["actions"], ("update", "uninstall"))
        no_menu = ui_model.app_row_model(sample_app(desktop_entry_paths=[]))
        self.assertEqual(no_menu["status_text"], "No menu entry")
        self.assertEqual(no_menu["actions"], ("update", "uninstall"))

    def test_app_row_model_for_repair_reasons(self):
        launcher = ui_model.app_row_model(
            sample_app(
                status=STATUS_NEEDS_REPAIR,
                repair_reason=REPAIR_LAUNCHER_PATH_CHANGED,
            )
        )
        self.assertEqual(launcher["status_text"], "Needs repair")
        self.assertEqual(launcher["status_tooltip"], "Launcher path changed")
        self.assertEqual(launcher["icon_name"], "dialog-warning-symbolic")
        self.assertEqual(launcher["actions"], ("repair", "uninstall"))
        other = ui_model.app_row_model(
            sample_app(
                status=STATUS_NEEDS_REPAIR,
                repair_reason=REPAIR_UPDATE_INCOMPLETE,
            )
        )
        self.assertEqual(other["actions"], ("reinstall", "uninstall"))
        self.assertEqual(other["status_tooltip"], "Needs repair")
        self.assertEqual(
            ui_model.app_row_model(None)["actions"],
            ("reinstall", "uninstall"),
        )

    def test_action_labels_cover_all_actions(self):
        for action in ("repair", "reinstall", "update", "uninstall"):
            label = ui_model.action_label(action)
            self.assertIsInstance(label, str)
            self.assertTrue(label)

    def test_size_date_and_folder_formatting(self):
        self.assertEqual(ui_model.format_size(0), "0 B")
        self.assertEqual(ui_model.format_size(1536), "1.5 kB")
        self.assertEqual(ui_model.format_size(1200000000), "1.2 GB")
        self.assertEqual(ui_model.format_size(None), "Unknown")
        self.assertEqual(ui_model.format_date(None), "Unknown")
        stamp = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc).timestamp()
        self.assertRegex(ui_model.format_date(stamp), r"^\d{2}/\d{2}/2026$")
        folders = ui_model.data_folder_models(
            [
                {"path": "/home/user/.config/gimp", "size_bytes": 1200000, "mtime": stamp},
                {"path": "", "size_bytes": 1, "mtime": 0},
                "not-a-dict",
            ]
        )
        self.assertEqual(len(folders), 1)
        self.assertEqual(folders[0]["path"], "/home/user/.config/gimp")
        self.assertIn("1.2 MB", folders[0]["subtitle"])
        self.assertIn("last modified on", folders[0]["subtitle"])

    def test_install_plan_model(self):
        apt_plan = AptPlan(
            installs=[
                AptEntry("gimp", "2.10.36-2", "amd64", size="121.5 MB"),
                AptEntry("libgimp2.0", "2.10.36-2", "amd64", size="5.8 MB"),
            ],
            removes=[AptEntry("oldpkg", "", "")],
            download_size="127.3 MB",
            disk_space="300 MB",
        )
        plan = InstallPlan(
            app_id="gimp",
            package="gimp",
            version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=apt_plan,
            has_install_scripts=True,
            has_menu_entry=True,
        )
        model = ui_model.install_plan_model(plan)
        self.assertIn(("Name", "gimp"), model["package_rows"])
        self.assertIn(("Download size", "127.3 MB"), model["package_rows"])
        self.assertIn(("Disk space used", "300 MB"), model["package_rows"])
        self.assertNotIn("Size", [label for label, _value in model["package_rows"]])
        empty = InstallPlan(
            app_id="gimp",
            package="gimp",
            version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=AptPlan(),
            has_install_scripts=False,
            has_menu_entry=False,
        )
        empty_model = ui_model.install_plan_model(empty)
        self.assertIn(("Download size", "Unknown"), empty_model["package_rows"])
        self.assertIn(("Disk space used", "Unknown"), empty_model["package_rows"])
        freed = InstallPlan(
            app_id="gimp",
            package="gimp",
            version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=AptPlan(disk_space="42 MB", disk_space_freed=True),
            has_install_scripts=False,
            has_menu_entry=False,
        )
        freed_model = ui_model.install_plan_model(freed)
        self.assertIn(("Disk space freed", "42 MB"), freed_model["package_rows"])
        self.assertNotIn(
            "Disk space used", [label for label, _value in freed_model["package_rows"]]
        )
        self.assertEqual(model["dependencies"][0]["title"], "libgimp2.0")
        self.assertEqual(model["changes"][0]["title"], "oldpkg")
        self.assertEqual(model["scripts"], "Present")
        self.assertEqual(model["menu"], "Present")

    def test_update_plan_model(self):
        plan = UpdatePlan(
            app_id="gimp",
            display_name="GIMP",
            package="gimp",
            current_version="2.10.34-1",
            new_version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=AptPlan(
                installs=[AptEntry("gimp", "2.10.36-2", "amd64", "2.10.34-1")],
                download_size="5 MB",
                disk_space="12 MB",
            ),
            has_install_scripts=False,
            reinstall=False,
        )
        model = ui_model.update_plan_model(plan)
        self.assertIn(("Current version", "2.10.34-1"), model["application_rows"])
        self.assertIn(("New version", "2.10.36-2"), model["application_rows"])
        self.assertIn(("Download size", "5 MB"), model["application_rows"])
        self.assertIn(("Disk space used", "12 MB"), model["application_rows"])
        self.assertEqual(model["changes"][0]["title"], "gimp")
        self.assertEqual(model["scripts"], "None")
        self.assertEqual(model["data"], "Kept")
        self.assertEqual(model["window_title"], "Update plan")
        self.assertEqual(model["confirm_label"], "_Update")
        reinstall = UpdatePlan(
            app_id="gimp",
            display_name="GIMP",
            package="gimp",
            current_version="2.10.36-2",
            new_version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=AptPlan(
                installs=[AptEntry("gimp", "2.10.36-2", "amd64", "2.10.36-2")]
            ),
            has_install_scripts=False,
            reinstall=True,
        )
        model = ui_model.update_plan_model(reinstall)
        self.assertEqual(model["window_title"], "Reinstall plan")
        self.assertEqual(model["confirm_label"], "_Reinstall")
        self.assertIn(("Version", "2.10.36-2"), model["application_rows"])
        self.assertNotIn(
            ("New version", "2.10.36-2"), model["application_rows"]
        )
        self.assertIn(("Download size", "Unknown"), model["application_rows"])
        self.assertIn(("Disk space used", "Unknown"), model["application_rows"])
        freed_reinstall = UpdatePlan(
            app_id="gimp",
            display_name="GIMP",
            package="gimp",
            current_version="2.10.36-2",
            new_version="2.10.36-2",
            architecture="amd64",
            container="deblauncher",
            apt_plan=AptPlan(disk_space="42 MB", disk_space_freed=True),
            has_install_scripts=False,
            reinstall=True,
        )
        freed_model = ui_model.update_plan_model(freed_reinstall)
        self.assertIn(("Disk space freed", "42 MB"), freed_model["application_rows"])
        self.assertNotIn(
            "Disk space used",
            [label for label, _value in freed_model["application_rows"]],
        )

    def test_uninstall_and_remove_all_plan_models(self):
        uninstall = UninstallPlan(
            app_id="gimp",
            display_name="GIMP",
            package="gimp",
            container="deblauncher",
            apt_plan=AptPlan(
                removes=[AptEntry("gimp", "", ""), AptEntry("gimp-data", "", "")]
            ),
            data_folders=[
                {"path": "/home/user/.config/gimp", "size_bytes": 10, "mtime": 0}
            ],
        )
        model = ui_model.uninstall_plan_model(uninstall)
        self.assertEqual(model["packages"][0], {"title": "gimp", "subtitle": "Application"})
        self.assertEqual(model["packages"][1]["subtitle"], "Dependency")
        self.assertEqual(len(model["folders"]), 1)
        self.assertNotIn("name_folders", model)
        self.assertNotIn("new_folders", model)
        empty_model = ui_model.uninstall_plan_model(
            UninstallPlan(
                app_id="gimp",
                display_name="GIMP",
                package="gimp",
                container="deblauncher",
                apt_plan=AptPlan(),
                data_folders=[],
            )
        )
        self.assertEqual(empty_model["folders"], [])
        self.assertNotIn("name_folders", empty_model)
        self.assertNotIn("new_folders", empty_model)
        remove_all = RemoveAllPlan(
            apps=[
                sample_app(
                    desktop_entry_paths=["/a.desktop"],
                    icon_paths=["/a.png"],
                )
            ],
            containers=[{"name": "deblauncher", "primary": True}],
            untracked_containers=[{"name": "deblauncher-2"}],
            data_folders=[
                {"path": "/home/user/.config/gimp", "size_bytes": 10, "mtime": 0}
            ],
        )
        summary = ui_model.remove_all_plan_model(remove_all)
        self.assertIn(("Applications", "1"), summary["summary_rows"])
        containers = dict(summary["summary_rows"])["Containers"]
        self.assertIn("deblauncher", containers)
        self.assertIn("deblauncher-2", containers)
        self.assertIn("1 untracked", containers)
        self.assertIn(("Menu entries and icons", "2"), summary["summary_rows"])
        self.assertEqual(len(summary["folders"]), 1)

    def test_warning_messages(self):
        self.assertEqual(ui_messages.warning_messages(None), [])
        self.assertEqual(
            ui_messages.warning_messages({"status": "cancelled", "warnings": ["x"]}),
            [],
        )
        self.assertEqual(ui_messages.warning_messages({"status": "installed"}), [])
        self.assertEqual(
            ui_messages.warning_messages(
                {"status": "installed", "warnings": ["Un", "Deux"]}
            ),
            [("Operation completed with warnings", "Un\nDeux")],
        )

    def test_uninstall_messages(self):
        self.assertEqual(ui_messages.uninstall_messages(None), [])
        self.assertEqual(ui_messages.uninstall_messages({"status": "uninstalled"}), [])
        partial = ui_messages.uninstall_messages(
            {
                "status": "partial",
                "errors": ["Erreur"],
                "remaining_data_paths": ["/home/user/.config/gimp"],
            }
        )
        self.assertEqual(len(partial), 1)
        self.assertEqual(partial[0][0], "Uninstall incomplete")
        self.assertIn("Erreur", partial[0][1])
        self.assertIn("Data kept: /home/user/.config/gimp", partial[0][1])
        with_warnings = ui_messages.uninstall_messages(
            {"status": "uninstalled", "warnings": ["Avertissement"]}
        )
        self.assertEqual(
            with_warnings,
            [("Operation completed with warnings", "Avertissement")],
        )
        self.assertEqual(
            ui_messages.uninstall_messages({"status": "partial"}),
            [("Uninstall incomplete", "Some elements could not be removed.")],
        )

    def test_remove_all_messages_on_success(self):
        messages = ui_messages.remove_all_messages({"status": "removed"})
        self.assertEqual(len(messages), 1)
        heading, body, command = messages[0]
        self.assertEqual(heading, "DebLauncher")
        self.assertIn("Removal complete", body)
        self.assertEqual(
            command,
            "flatpak uninstall --delete-data io.github.kekeamd.DebLauncher",
        )
        self.assertNotIn("flatpak uninstall", body)

    def test_remove_all_messages_on_partial_and_warnings(self):
        messages = ui_messages.remove_all_messages(
            {
                "status": "partial",
                "errors": ["Refus de suppression"],
                "warnings": ["Avertissement"],
            }
        )
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[0][0], "Removal incomplete")
        self.assertIn("Refus de suppression", messages[0][1])
        self.assertEqual(
            messages[1],
            ("Operation completed with warnings", "Avertissement"),
        )
        self.assertEqual(ui_messages.remove_all_messages(None), [])

    def test_startup_notices(self):
        base = StartupReport(
            state_status="ok",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=False,
            show_association_prompt=False,
        )
        self.assertEqual(ui_model.startup_notices(base), [])
        restored = StartupReport(
            state_status="restored_backup",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=False,
            show_association_prompt=False,
        )
        notices = ui_model.startup_notices(restored)
        self.assertEqual(notices[0]["heading"], "Local state restored")
        lost = StartupReport(
            state_status="empty_lost",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=False,
            show_association_prompt=False,
        )
        self.assertEqual(ui_model.startup_notices(lost)[0]["heading"], "Local state lost")
        unresolved = StartupReport(
            state_status="ok",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=True,
            show_association_prompt=False,
            unresolved_operation={"message": "Reste à terminer."},
        )
        notices = ui_model.startup_notices(unresolved)
        self.assertEqual(notices[0]["heading"], "Interrupted operation")
        self.assertIn("Reste à terminer.", notices[0]["body"])
        resumed = StartupReport(
            state_status="ok",
            readonly=False,
            apps=[],
            orphan_containers=[],
            resumed_operation=True,
            show_association_prompt=False,
        )
        notices = ui_model.startup_notices(resumed)
        self.assertEqual(len(notices), 1)
        self.assertEqual(notices[0]["heading"], "Interrupted operation")
        self.assertIn("resumed", notices[0]["body"])

    def test_error_message_includes_detail(self):
        heading, body = ui_model.error_message(
            ControllerError("code", "Message clair", "Détail technique")
        )
        self.assertEqual(heading, "Operation failed")
        self.assertIn("Message clair", body)
        self.assertIn("Détail technique", body)
        self.assertIn("Technical details:", body)
        host = ui_model.error_message(
            HostBridgeError("flatpak_active_missing", "Erreur brute", "détail")
        )
        self.assertEqual(host[0], "Operation failed")
        self.assertIn(
            "The stable Flatpak link is missing or invalid.", host[1]
        )
        self.assertNotIn("Erreur brute", host[1])
        self.assertIn("Technical details:", host[1])
        self.assertIn("détail", host[1].split("Technical details:")[1])
        other = ui_model.error_message(RuntimeError("simple"))
        self.assertEqual(other[0], "Operation failed")
        self.assertIn("An unexpected error occurred.", other[1])
        self.assertIn("Technical details:", other[1])
        self.assertIn("RuntimeError", other[1])
        self.assertNotIn("simple", other[1])


if __name__ == "__main__":
    unittest.main()
