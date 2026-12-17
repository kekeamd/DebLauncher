# Fichier réalisé avec une assistance IA.
"""Fenêtre principale de DebLauncher : interface de démonstration, sans fonctionnalités."""

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher.dialogs import (  # noqa: E402
    AssociationDialog,
    CreateContainerDialog,
    InstallPlanDialog,
    MessageDialog,
    NoMenuEntryDialog,
    OrphanContainersDialog,
    RemoveAllDialog,
    SettingsDialog,
    UninstallDialog,
    UpdatePlanDialog,
)
from deblauncher.prerequisites_window import PrerequisitesWindow  # noqa: E402


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/window.ui")
class DebLauncherWindow(Adw.ApplicationWindow):
    """Fenêtre principale. Les données affichées sont des exemples statiques."""

    __gtype_name__ = "DebLauncherWindow"

    readonly_banner = Gtk.Template.Child()
    operation_banner = Gtk.Template.Child()
    list_page = Gtk.Template.Child()
    empty_page = Gtk.Template.Child()

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._install_window_actions()

    def _install_window_actions(self):
        """Déclare les actions du menu principal (navigation de démonstration)."""
        actions = {
            "settings": self._on_settings,
            "remove_all": self._on_remove_all,
            "demo_empty": self._on_demo_empty,
            "demo_prerequisites": self._on_demo_prerequisites,
            "demo_orphans": self._on_demo_orphans,
            "demo_association": self._on_demo_association,
            "demo_no_menu_entry": self._on_demo_no_menu_entry,
            "demo_create_container": self._on_demo_create_container,
            "demo_error": self._on_demo_error,
            "demo_readonly": self._on_demo_readonly,
            "demo_operation": self._on_demo_operation,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

    # Navigation de démonstration : chaque bouton ouvre l'écran prévu, avec des exemples.
    # Aucune fonctionnalité réelle n'est reliée pour le moment.

    def on_install_clicked(self, _button):
        """Ouvre le plan d'installation d'exemple."""
        InstallPlanDialog().present(self)

    def on_reinstall_clicked(self, _button):
        """Ouvre le plan d'installation d'exemple pour une réinstallation."""
        InstallPlanDialog().present(self)

    def on_update_clicked(self, _button):
        """Ouvre le plan de mise à jour d'exemple."""
        UpdatePlanDialog().present(self)

    def on_uninstall_clicked(self, _button):
        """Ouvre la confirmation de désinstallation d'exemple."""
        UninstallDialog().present(self)

    def _on_settings(self, _action, _parameter):
        SettingsDialog().present(self)

    def _on_remove_all(self, _action, _parameter):
        RemoveAllDialog().present(self)

    def _on_demo_empty(self, _action, _parameter):
        showing_empty_page = self.empty_page.get_visible()
        self.empty_page.set_visible(not showing_empty_page)
        self.list_page.set_visible(showing_empty_page)

    def _on_demo_prerequisites(self, _action, _parameter):
        PrerequisitesWindow(application=self.get_application()).present()

    def _on_demo_orphans(self, _action, _parameter):
        OrphanContainersDialog().present(self)

    def _on_demo_association(self, _action, _parameter):
        AssociationDialog().present(self)

    def _on_demo_no_menu_entry(self, _action, _parameter):
        NoMenuEntryDialog().present(self)

    def _on_demo_create_container(self, _action, _parameter):
        CreateContainerDialog().present(self)

    def _on_demo_error(self, _action, _parameter):
        MessageDialog().present(self)

    def _on_demo_readonly(self, _action, _parameter):
        banner = self.readonly_banner
        banner.set_revealed(not banner.get_revealed())

    def _on_demo_operation(self, _action, _parameter):
        banner = self.operation_banner
        banner.set_revealed(not banner.get_revealed())
