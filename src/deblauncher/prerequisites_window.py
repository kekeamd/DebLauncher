# Fichier réalisé avec une assistance IA.
"""Écran des prérequis manquants : interface seule, sans fonctionnalités."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/prerequisites-window.ui")
class PrerequisitesWindow(Adw.ApplicationWindow):
    """Écran explicatif affiché quand un prérequis manque."""

    __gtype_name__ = "PrerequisitesWindow"
