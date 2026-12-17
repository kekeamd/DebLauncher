# Fichier réalisé avec une assistance IA.
"""Boîtes de dialogue de DebLauncher : interface de démonstration, sans fonctionnalités."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/install-plan-dialog.ui")
class InstallPlanDialog(Adw.Dialog):
    """Plan affiché avant une installation."""

    __gtype_name__ = "InstallPlanDialog"

    def on_cancel_clicked(self, _button):
        """Ferme la boîte de dialogue sans rien changer (démonstration)."""
        self.close()

    def on_confirm_clicked(self, _button):
        """Ferme la boîte de dialogue (démonstration, aucune action réelle)."""
        self.close()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/update-plan-dialog.ui")
class UpdatePlanDialog(Adw.Dialog):
    """Plan affiché avant une mise à jour ou une réparation."""

    __gtype_name__ = "UpdatePlanDialog"

    def on_cancel_clicked(self, _button):
        """Ferme la boîte de dialogue sans rien changer (démonstration)."""
        self.close()

    def on_confirm_clicked(self, _button):
        """Ferme la boîte de dialogue (démonstration, aucune action réelle)."""
        self.close()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/uninstall-dialog.ui")
class UninstallDialog(Adw.Dialog):
    """Confirmation affichée avant une désinstallation."""

    __gtype_name__ = "UninstallDialog"

    def on_cancel_clicked(self, _button):
        """Ferme la boîte de dialogue sans rien changer (démonstration)."""
        self.close()

    def on_confirm_clicked(self, _button):
        """Ferme la boîte de dialogue (démonstration, aucune action réelle)."""
        self.close()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/remove-all-dialog.ui")
class RemoveAllDialog(Adw.Dialog):
    """Confirmation affichée avant la suppression totale."""

    __gtype_name__ = "RemoveAllDialog"

    def on_cancel_clicked(self, _button):
        """Ferme la boîte de dialogue sans rien changer (démonstration)."""
        self.close()

    def on_confirm_clicked(self, _button):
        """Ferme la boîte de dialogue (démonstration, aucune action réelle)."""
        self.close()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/orphan-containers-dialog.ui")
class OrphanContainersDialog(Adw.Dialog):
    """Choix affichés pour les conteneurs DebLauncher non suivis."""

    __gtype_name__ = "OrphanContainersDialog"

    def on_close_clicked(self, _button):
        """Ferme la boîte de dialogue (démonstration)."""
        self.close()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/settings-dialog.ui")
class SettingsDialog(Adw.PreferencesDialog):
    """Réglages de l'application."""

    __gtype_name__ = "SettingsDialog"


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/create-container-dialog.ui")
class CreateContainerDialog(Adw.AlertDialog):
    """Demande d'accord avant de créer un conteneur."""

    __gtype_name__ = "CreateContainerDialog"


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/association-dialog.ui")
class AssociationDialog(Adw.AlertDialog):
    """Proposition d'associer les fichiers .deb à DebLauncher."""

    __gtype_name__ = "AssociationDialog"


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/no-menu-entry-dialog.ui")
class NoMenuEntryDialog(Adw.AlertDialog):
    """Avertissement pour un paquet sans entrée de menu."""

    __gtype_name__ = "NoMenuEntryDialog"


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/message-dialog.ui")
class MessageDialog(Adw.AlertDialog):
    """Message d'erreur explicite."""

    __gtype_name__ = "MessageDialog"
