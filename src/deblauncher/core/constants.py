# Fichier réalisé avec une assistance IA.
"""Constantes partagées par le cœur métier et les scripts."""

import re

APP_ID = "io.github.kekeamd.DebLauncher"
APP_DATA_RELATIVE = ".var/app/io.github.kekeamd.DebLauncher"
WORK_DIR_NAME = "work"
LOCKS_DIR_NAME = "locks"
REFS_DIR_NAME = "refs"
ICONS_DIR_NAME = "icons"

CONTAINER_LABEL = "io.github.kekeamd.DebLauncher"
CONTAINER_LABEL_FILTER = CONTAINER_LABEL + "=1"
PRIMARY_CONTAINER = "deblauncher"
DEBIAN_IMAGE = "debian:stable"

# Noms autorisés : deblauncher, ou deblauncher-2, deblauncher-3, etc.
CONTAINER_NAME_RE = re.compile(r"^deblauncher(?:-(?:[2-9]|[1-9][0-9]+))?$")
PACKAGE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]+$")
ARCHITECTURE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

STATE_SCHEMA_VERSION = 1

MIN_IDLE_SECONDS = 30
MAX_IDLE_SECONDS = 3600
DEFAULT_IDLE_SECONDS = 120

# Espace libre minimal avant de créer un conteneur : 2 Gio.
MIN_FREE_DISK_BYTES = 2 * 1024 * 1024 * 1024

STATUS_OK = "ok"
STATUS_NEEDS_REPAIR = "needs_repair"
STATUSES = (STATUS_OK, STATUS_NEEDS_REPAIR)

REPAIR_CONTAINER_MISSING = "container_missing"
REPAIR_MENU_MISSING = "menu_missing"
REPAIR_LAUNCHER_PATH_CHANGED = "launcher_path_changed"
REPAIR_UPDATE_INCOMPLETE = "update_incomplete"
REPAIR_RECOVERED = "recovered"
REPAIR_REASONS = (
    REPAIR_CONTAINER_MISSING,
    REPAIR_MENU_MISSING,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_UPDATE_INCOMPLETE,
    REPAIR_RECOVERED,
)

OP_INSTALL = "install"
OP_UPDATE = "update"
OP_UNINSTALL = "uninstall"
OP_REPAIR_LAUNCHER = "repair_launcher"
OP_REMOVE_ALL = "remove_all"
OPERATION_TYPES = (
    OP_INSTALL,
    OP_UPDATE,
    OP_UNINSTALL,
    OP_REPAIR_LAUNCHER,
    OP_REMOVE_ALL,
)

# Dossiers XDG où chercher les dossiers de données d'une application.
XDG_DATA_ROOTS = (
    (".config",),
    (".cache",),
    (".local", "share"),
    (".local", "state"),
)

DESKTOP_KEYS = (
    "X-DebLauncher-Container",
    "X-DebLauncher-Package",
    "X-DebLauncher-Version",
)


def is_valid_container_name(name):
    """Retourne vrai si le nom est deblauncher ou deblauncher-N (N >= 2)."""
    return isinstance(name, str) and CONTAINER_NAME_RE.fullmatch(name) is not None


def is_primary_container(name):
    """Retourne vrai pour le conteneur principal deblauncher."""
    return name == PRIMARY_CONTAINER
