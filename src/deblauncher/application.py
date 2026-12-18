# Fichier réalisé avec une assistance IA.
"""Application GTK4 et Libadwaita de DebLauncher."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher import ui_model  # noqa: E402
from deblauncher.prerequisites_window import PrerequisitesWindow  # noqa: E402
from deblauncher.window import DebLauncherWindow  # noqa: E402


class DebLauncherApplication(Adw.Application):
    """Application principale reliée au contrôleur et au pont vers l'hôte."""

    def __init__(self):
        super().__init__(
            application_id=config.APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
            resource_base_path=config.RESOURCE_BASE_PATH,
        )
        self.controller = None
        self._pending_report = None

    def _present_error(self, error):
        heading, body = ui_model.error_message(error)
        window = PrerequisitesWindow(
            application=self, error=(heading, body)
        )
        window.present()

    def do_activate(self):
        """Vérifie les prérequis, démarre le contrôleur puis affiche la fenêtre."""
        window = self.get_active_window()
        if window is None and self.controller is None:
            try:
                controller = ui_model.create_controller()
                checks = controller.check_prerequisites()
                if not isinstance(checks, dict) or not checks.get("all_ok"):
                    window = PrerequisitesWindow(
                        application=self,
                        missing=ui_model.missing_prerequisite_rows(checks),
                    )
                    window.present()
                    return
                report = controller.startup()
            except Exception as error:
                self._present_error(error)
                return
            self.controller = controller
            self._pending_report = report
            window = DebLauncherWindow(
                application=self,
                controller=controller,
                report=report,
            )
        elif window is None:
            window = DebLauncherWindow(
                application=self,
                controller=self.controller,
                report=None,
            )
        window.present()
        if self._pending_report is not None:
            report = self._pending_report
            self._pending_report = None
            GLib.idle_add(window.present_startup_followups, report)
