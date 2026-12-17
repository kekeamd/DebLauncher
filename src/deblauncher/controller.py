# Fichier réalisé avec une assistance IA.
"""Contrôleur de l'application DebLauncher, sans dépendance à GTK.

Le contrôleur orchestre le cœur métier, l'état local et l'assistant hôte.
L'interface appelle ses méthodes après `startup()`.

Pour les actions qui demandent l'accord de l'utilisateur, `install_deb` et
`update_app` reçoivent un objet `prompts` qui doit fournir :

- `confirm_create_container(container_name, image)` -> bool ;
- `confirm_install_plan(plan)` -> bool ;
- `confirm_no_menu_entry(package, version)` -> bool ;
- `confirm_update_plan(plan)` -> bool.

Les corps des méthodes ne sont pas encore écrits : chaque méthode lève
`NotImplementedError`. Les tests de `tests/test_controller.py` décrivent le
comportement attendu et échouent tant que les corps ne sont pas remplis.

Deux commandes hôte seront ajoutées pendant l'implémentation :
`read-desktop-entry` pour lire un `.desktop` avant de le réécrire, et
`set-deb-association` pour modifier l'association des fichiers `.deb`.
"""

from dataclasses import dataclass
from datetime import datetime, timezone

from deblauncher.core.apt import AptPlan


class ControllerError(RuntimeError):
    """Erreur connue du contrôleur, présentable à l'utilisateur."""

    def __init__(self, code, message, detail=""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


@dataclass
class StartupReport:
    """Résultat des vérifications faites à l'ouverture de l'application."""

    state_status: str
    readonly: bool
    apps: list
    orphan_containers: list
    resumed_operation: bool
    show_association_prompt: bool


@dataclass
class InstallPlan:
    """Plan d'installation affiché avant l'accord de l'utilisateur."""

    app_id: str
    package: str
    version: str
    architecture: str
    container: str
    apt_plan: AptPlan
    has_install_scripts: bool
    has_menu_entry: bool


@dataclass
class UpdatePlan:
    """Plan de mise à jour ou de réinstallation affiché avant accord."""

    app_id: str
    display_name: str
    package: str
    current_version: str
    new_version: str
    architecture: str
    container: str
    apt_plan: AptPlan
    has_install_scripts: bool
    reinstall: bool


@dataclass
class UninstallPlan:
    """Simulation et dossiers de données proposés avant désinstallation."""

    app_id: str
    display_name: str
    package: str
    container: str
    apt_plan: AptPlan
    data_folders: list


@dataclass
class RemoveAllPlan:
    """Résumé affiché avant de supprimer DebLauncher et tout ce qu'il a créé."""

    apps: list
    containers: list
    untracked_containers: list
    data_folders: list


class DebLauncherController:
    """Point d'entrée unique de l'interface vers le socle fonctionnel."""

    def __init__(self, store, host, data_dir=None, clock=None):
        # Initialisation minimale : les méthodes métier restent à écrire.
        self.store = store
        self.host = host
        self.data_dir = data_dir or store.data_dir
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.state = None
        self._ignored_orphans = set()

    def check_prerequisites(self):
        """Interroge l'hôte et renvoie le résultat de `check-prerequisites`."""
        raise NotImplementedError("check_prerequisites")

    def startup(self):
        """Charge l'état, reprend une opération interrompue et réconcilie l'état.

        Renvoie un `StartupReport`. Aucun conteneur n'est démarré.
        """
        raise NotImplementedError("startup")

    def list_apps(self):
        """Renvoie les applications suivies, après `startup()`."""
        raise NotImplementedError("list_apps")

    def list_orphan_containers(self):
        """Renvoie les conteneurs DebLauncher non suivis et non ignorés."""
        raise NotImplementedError("list_orphan_containers")

    def adopt_container(self, container_name):
        """Adopte un conteneur non suivi et reconstruit ses applications.

        Les applications reconstruites passent `needs_repair` avec la raison
        `recovered`. Renvoie `{"container": nom, "apps": [...]}`.
        """
        raise NotImplementedError("adopt_container")

    def ignore_container(self, container_name):
        """Retire un conteneur non suivi de la liste pour cette session."""
        raise NotImplementedError("ignore_container")

    def delete_orphan_container(self, container_name, confirmed=False):
        """Détruit un conteneur non suivi après confirmation explicite."""
        raise NotImplementedError("delete_orphan_container")

    def set_idle_timeout(self, seconds):
        """Borne et enregistre la durée d'inactivité, puis renvoie sa valeur."""
        raise NotImplementedError("set_idle_timeout")

    def set_deb_association(self, enabled):
        """Enregistre le choix d'association des `.deb` et l'applique sur l'hôte."""
        raise NotImplementedError("set_deb_association")

    def install_deb(self, source_path, prompts):
        """Installe un `.deb`, ou route vers la mise à jour s'il est suivi.

        Renvoie `{"status": "installed", "app": ...}`,
        `{"status": "updated", "app": ...}` ou `{"status": "cancelled"}`.
        En cas d'échec, lève `ControllerError` après l'annulation propre.
        """
        raise NotImplementedError("install_deb")

    def update_app(self, app_id, source_path, prompts):
        """Met à jour ou réinstalle une application avec un `.deb`.

        Renvoie `{"status": "updated", "app": ...}` ou
        `{"status": "cancelled"}`. En cas d'échec, lève `ControllerError`.
        """
        raise NotImplementedError("update_app")

    def prepare_uninstall(self, app_id):
        """Simule la désinstallation et cherche les dossiers de données.

        Renvoie un `UninstallPlan`, sans rien modifier.
        """
        raise NotImplementedError("prepare_uninstall")

    def uninstall_app(self, app_id, data_paths_to_delete):
        """Désinstalle une application et supprime les dossiers cochés.

        Renvoie `{"status": "uninstalled", "remaining_data_paths": [...],
        "errors": [...]}`. Le journal reste présent si des dossiers restent.
        """
        raise NotImplementedError("uninstall_app")

    def repair_launcher(self, app_id):
        """Régénère les `.desktop` d'une application `launcher_path_changed`.

        Renvoie `{"status": "repaired", "app": ...}`.
        """
        raise NotImplementedError("repair_launcher")

    def prepare_remove_all(self):
        """Prépare la suppression totale, sans rien supprimer.

        Renvoie un `RemoveAllPlan`.
        """
        raise NotImplementedError("prepare_remove_all")

    def remove_all(self, data_paths_to_delete, confirmed=False):
        """Supprime conteneurs, menu, icônes et données cochées.

        Renvoie `{"status": "removed" | "partial", "containers_left": [...],
        "data_paths_left": [...], "errors": [...]}`.
        """
        raise NotImplementedError("remove_all")
