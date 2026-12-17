# Fichier réalisé avec une assistance IA.
"""Point d'entrée de DebLauncher."""

import gettext
import locale
import os
import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gio  # noqa: E402

from deblauncher import config  # noqa: E402

GETTEXT_DOMAIN = "deblauncher"


def _setup_translations():
    """Prépare les traductions de l'interface selon la langue du système."""
    # La locale C de la libc doit être choisie depuis l'environnement pour que
    # gettext (utilisé par GtkBuilder) trouve la langue demandée.
    try:
        locale.setlocale(locale.LC_ALL, "")
    except locale.Error:
        pass
    locale.bindtextdomain(GETTEXT_DOMAIN, config.LOCALEDIR)
    gettext.bindtextdomain(GETTEXT_DOMAIN, config.LOCALEDIR)
    gettext.textdomain(GETTEXT_DOMAIN)
    locale.textdomain(GETTEXT_DOMAIN)


def _load_resources():
    """Charge les ressources compilées : interfaces Blueprint."""
    resource_path = os.path.join(config.PKGDATADIR, "deblauncher.gresource")
    Gio.resources_register(Gio.Resource.load(resource_path))


def main():
    """Démarre l'application et renvoie son code de sortie."""
    _setup_translations()
    _load_resources()
    # Import après le chargement des ressources : les classes de l'interface
    # vérifient l'existence de leurs fichiers .ui dès leur définition.
    from deblauncher.application import DebLauncherApplication

    application = DebLauncherApplication()
    return application.run(sys.argv)
