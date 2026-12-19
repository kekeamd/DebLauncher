# Fichier réalisé avec une assistance IA.
"""Écran des prérequis manquants ou d'une erreur de démarrage."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/prerequisites-window.ui")
class PrerequisitesWindow(Adw.ApplicationWindow):
    """Écran explicatif affiché quand un prérequis manque ou qu'un démarrage échoue."""

    __gtype_name__ = "PrerequisitesWindow"

    prerequisites_page = Gtk.Template.Child()
    requirements_group = Gtk.Template.Child()
    distrobox_row = Gtk.Template.Child()
    systemd_row = Gtk.Template.Child()
    python_row = Gtk.Template.Child()

    def __init__(self, missing=None, error=None, **kwargs):
        super().__init__(**kwargs)
        if error is not None:
            heading, body = error
            self.set_title(heading)
            self.prerequisites_page.set_title(heading)
            self.prerequisites_page.set_description(body)
            self.requirements_group.set_visible(False)
            return
        missing = missing or {}
        self.distrobox_row.set_visible(bool(missing.get("distrobox")))
        self.systemd_row.set_visible(bool(missing.get("systemd")))
        self.python_row.set_visible(bool(missing.get("python")))
