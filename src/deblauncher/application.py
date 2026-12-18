# Fichier réalisé avec une assistance IA.
"""Application GTK4 et Libadwaita de DebLauncher."""

from gettext import gettext as _
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher import ui_model  # noqa: E402
from deblauncher.dialogs import MessageDialog  # noqa: E402
from deblauncher.prerequisites_window import PrerequisitesWindow  # noqa: E402
from deblauncher.window import DebLauncherWindow  # noqa: E402


class DebLauncherApplication(Adw.Application):
    """Application principale reliée au contrôleur et au pont vers l'hôte."""

    def __init__(self):
        super().__init__(
            application_id=config.APP_ID,
            flags=(
                Gio.ApplicationFlags.DEFAULT_FLAGS
                | Gio.ApplicationFlags.HANDLES_OPEN
            ),
            resource_base_path=config.RESOURCE_BASE_PATH,
        )
        self.controller = None
        self._startup_started = False
        self._startup_done = False
        self._waiting_window = None
        self._pending_open_path = None

    def _present_error(self, error):
        heading, body = ui_model.error_message(error)
        window = PrerequisitesWindow(
            application=self, error=(heading, body)
        )
        window.present()
        return window

    def _build_waiting_window(self):
        """Construit la fenêtre affichée pendant la préparation du démarrage."""
        window = Adw.ApplicationWindow(application=self, title=_("DebLauncher"))
        window.set_default_size(420, 320)
        page = Adw.StatusPage()
        page.set_title(_("Starting DebLauncher…"))
        spinner = Gtk.Spinner()
        spinner.set_size_request(32, 32)
        spinner.set_halign(Gtk.Align.CENTER)
        spinner.set_valign(Gtk.Align.CENTER)
        spinner.start()
        page.set_child(spinner)
        window.set_content(page)
        return window

    def _begin_startup(self):
        """Affiche l'attente puis prépare le contrôleur dans un fil séparé."""
        self._startup_started = True
        self._startup_done = False
        waiting = self._build_waiting_window()
        self._waiting_window = waiting
        waiting.present()

        def worker():
            try:
                outcome = ui_model.bootstrap_controller()
            except Exception as error:
                outcome = {"kind": "error", "error": error}
            GLib.idle_add(self._finish_startup, waiting, outcome)

        threading.Thread(target=worker, daemon=True).start()

    def _finish_startup(self, waiting, outcome):
        """Remplace la fenêtre d'attente par l'écran obtenu."""
        self._startup_started = False
        self._startup_done = True
        if self._waiting_window is waiting:
            self._waiting_window = None
        kind = outcome.get("kind") if isinstance(outcome, dict) else None
        if kind == "window":
            controller = outcome.get("controller")
            report = outcome.get("report")
            self.controller = controller
            window = DebLauncherWindow(
                application=self,
                controller=controller,
                report=report,
            )
            window.present()
            self._consume_pending_open(window)
            GLib.idle_add(window.present_startup_followups, report)
        elif kind == "prerequisites":
            window = PrerequisitesWindow(
                application=self, missing=outcome.get("missing")
            )
            window.present()
        else:
            error = outcome.get("error") if isinstance(outcome, dict) else None
            window = self._present_error(
                error or RuntimeError(_("Operation failed"))
            )
        if waiting is not None and waiting is not window:
            waiting.close()
        return False

    def _consume_pending_open(self, window):
        path = self._pending_open_path
        if not path:
            return
        self._pending_open_path = None
        if getattr(window, "_busy", False):
            MessageDialog(
                _("DebLauncher"),
                _("An operation is in progress, please wait."),
            ).present(window)
            return
        window._start_install(path)

    def do_open(self, files, n_files, hint):
        """Installe le paquet .deb transmis par le gestionnaire de fichiers."""
        paths = []
        for item in files or []:
            try:
                path = item.get_path()
            except Exception:
                path = None
            if path:
                paths.append(path)
        request = ui_model.open_request(paths)
        if request["error"]:
            if not self._startup_started and not self._startup_done:
                self._begin_startup()
            parent = self.get_active_window() or self._waiting_window
            if parent is not None:
                MessageDialog(
                    _("DebLauncher"), _("Only one package at a time")
                ).present(parent)
        if request["path"]:
            self._pending_open_path = request["path"]
        if self._startup_done and self.controller is not None:
            window = self.get_active_window()
            if not isinstance(window, DebLauncherWindow):
                window = DebLauncherWindow(
                    application=self,
                    controller=self.controller,
                    report=None,
                )
                window.present()
            self._consume_pending_open(window)
        elif not self._startup_started:
            self._begin_startup()

    def do_activate(self):
        """Affiche la fenêtre d'attente ou reprend une fenêtre déjà ouverte."""
        window = self.get_active_window()
        if window is not None:
            window.present()
            return
        if self._startup_started:
            return
        if self._startup_done and self.controller is not None:
            window = DebLauncherWindow(
                application=self,
                controller=self.controller,
                report=None,
            )
            window.present()
            return
        self._begin_startup()
