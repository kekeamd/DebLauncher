# Fichier réalisé avec une assistance IA.
"""Contrôleur de l'application DebLauncher, sans dépendance à GTK.

Le point d'entrée public expose notamment `check-prerequisites` aux
commandes de l'assistant hôte.
"""

from deblauncher.controller_apps import AppsMixin
from deblauncher.controller_common import (
    ControllerBase,
    ControllerError,
    InstallPlan,
    RemoveAllPlan,
    StartupReport,
    UninstallPlan,
    UpdatePlan,
)
from deblauncher.controller_install import InstallMixin


class DebLauncherController(AppsMixin, InstallMixin, ControllerBase):
    """Point d'entrée unique de l'interface vers le socle fonctionnel."""
