# Fichier réalisé avec une assistance IA.
"""Application GTK4 et Libadwaita de DebLauncher."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher.window import DebLauncherWindow  # noqa: E402


class DebLauncherApplication(Adw.Application):
    """Application principale. L'interface est seule : aucune fonctionnalité n'est reliée."""

    def __init__(self):
        super().__init__(
            application_id=config.APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
            resource_base_path=config.RESOURCE_BASE_PATH,
        )

    def do_activate(self):
        """Affiche la fenêtre principale."""
        window = self.get_active_window()
        if window is None:
            window = DebLauncherWindow(application=self)
        window.present()
