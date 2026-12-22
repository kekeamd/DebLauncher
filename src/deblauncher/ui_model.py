# Fichier réalisé avec une assistance IA.
"""Modèles d'affichage de l'interface, sans dépendance à GTK.

Ce module transforme les données du contrôleur en lignes et en résumés
utilisables par les Blueprints et la fenêtre principale.
"""

from gettext import gettext as _
import time

from deblauncher.controller import ControllerError, DebLauncherController
from deblauncher.core.constants import (
    REPAIR_CONTAINER_MISSING,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_MENU_MISSING,
    REPAIR_RECOVERED,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridge, HostBridgeError
from deblauncher.error_texts import host_error_text, technical_detail
from deblauncher.core.state import StateStore




def create_controller(host=None, data_dir=None):
    """Construit le contrôleur avec le pont réel et l'état local par défaut."""
    store = StateStore(data_dir)
    bridge = host if host is not None else HostBridge()
    return DebLauncherController(store, bridge, data_dir=store.data_dir)


def bootstrap_controller(factory=None):
    """Prépare le contrôleur et renvoie l'écran à afficher après le démarrage."""
    if factory is None:
        factory = create_controller
    controller = factory()
    checks = controller.check_prerequisites()
    if not isinstance(checks, dict) or not checks.get("all_ok"):
        return {
            "kind": "prerequisites",
            "missing": missing_prerequisite_rows(checks),
        }
    report = controller.startup()
    return {"kind": "window", "controller": controller, "report": report}


def open_request(paths):
    """Choisit le paquet unique à ouvrir ou signale plusieurs fichiers."""
    cleaned = []
    for path in paths or []:
        if isinstance(path, str) and path:
            cleaned.append(path)
    if not cleaned:
        return {"path": None, "error": False}
    return {"path": cleaned[0], "error": len(cleaned) > 1}


def missing_prerequisite_rows(result):
    """Indique quelles lignes de prérequis doivent rester visibles."""
    checks = result.get("checks", {}) if isinstance(result, dict) else {}
    if not isinstance(checks, dict):
        checks = {}
    return {
        "distrobox": not (checks.get("distrobox") and checks.get("podman")),
        "systemd": not (
            checks.get("systemd_run_user") and checks.get("systemd_user_session")
        ),
        "python": not bool(checks.get("python3")),
    }


def action_label(action):
    """Renvoie le libellé traduit d'une action de ligne d'application."""
    labels = {
        "repair": _("_Regenerate launcher"),
        "reinstall": _("_Reinstall with a .deb…"),
        "update": _("_Update…"),
        "uninstall": _("U_ninstall…"),
    }
    return labels[action]


def repair_reason_text(reason):
    """Renvoie le texte explicatif affiché pour une raison de réparation."""
    labels = {
        REPAIR_LAUNCHER_PATH_CHANGED: _("Launcher path changed"),
        REPAIR_CONTAINER_MISSING: _("Container missing"),
        REPAIR_MENU_MISSING: _("No menu entry"),
        REPAIR_UPDATE_INCOMPLETE: _("Needs repair"),
        REPAIR_RECOVERED: _("Needs repair"),
    }
    return labels.get(reason, "")


def app_row_model(app):
    """Décrit une ligne d'application : titre, état et actions disponibles."""
    app = app if isinstance(app, dict) else {}
    package = str(app.get("package_name") or "")
    version = str(app.get("version") or "")
    container = str(app.get("container_name") or "")
    title = str(app.get("display_name") or package or app.get("id") or "")
    subtitle = " ".join(part for part in (package, version) if part)
    if container:
        subtitle = "%s — %s" % (subtitle, container) if subtitle else container
    status = app.get("status")
    reason = str(app.get("repair_reason") or "")
    if status == STATUS_OK:
        if app.get("desktop_entry_paths"):
            status_text = _("OK")
        else:
            status_text = _("No menu entry")
        icon_name = "application-x-executable-symbolic"
        status_tooltip = ""
        actions = ("update", "uninstall")
    elif status == STATUS_NEEDS_REPAIR:
        status_text = _("Needs repair")
        status_tooltip = repair_reason_text(reason)
        icon_name = "dialog-warning-symbolic"
        if reason == REPAIR_LAUNCHER_PATH_CHANGED:
            actions = ("repair", "uninstall")
        else:
            actions = ("reinstall", "uninstall")
    else:
        status_text = _("Needs repair")
        status_tooltip = reason
        icon_name = "dialog-warning-symbolic"
        actions = ("reinstall", "uninstall")
    return {
        "id": app.get("id", ""),
        "title": title,
        "subtitle": subtitle,
        "status_text": status_text,
        "status_tooltip": status_tooltip,
        "icon_name": icon_name,
        "actions": actions,
    }


def format_size(size_bytes):
    """Formate une taille en octets avec une unité lisible."""
    try:
        value = float(size_bytes)
    except (TypeError, ValueError):
        return _("Unknown")
    if value < 0:
        return _("Unknown")
    units = ("B", "kB", "MB", "GB", "TB")
    for unit in units[:-1]:
        if value < 1000:
            if unit == "B":
                return "%d %s" % (int(value), unit)
            return "%.1f %s" % (value, unit)
        value /= 1000
    return "%.1f %s" % (value, units[-1])


def format_date(timestamp):
    """Formate une date epoch au format jour/mois/année."""
    try:
        value = int(timestamp)
    except (TypeError, ValueError):
        return _("Unknown")
    try:
        return time.strftime("%d/%m/%Y", time.localtime(value))
    except (OverflowError, OSError, ValueError):
        return _("Unknown")


def folder_subtitle(folder):
    """Décrit un dossier de données avec sa taille et sa date."""
    folder = folder if isinstance(folder, dict) else {}
    size = format_size(folder.get("size_bytes"))
    date = format_date(folder.get("mtime"))
    return "%s — %s %s" % (size, _("last modified on"), date)


def data_folder_models(folders):
    """Décrit les dossiers de données proposés dans une confirmation."""
    models = []
    for folder in folders or []:
        if not isinstance(folder, dict):
            continue
        path = folder.get("path")
        if not isinstance(path, str) or not path:
            continue
        match = folder.get("match")
        if match not in ("name", "new"):
            match = "name"
        models.append(
            {
                "path": path,
                "subtitle": folder_subtitle(folder),
                "match": match,
            }
        )
    return models


def _entry_subtitle(entry):
    parts = []
    if getattr(entry, "old_version", ""):
        parts.append("%s → %s" % (entry.old_version, entry.version))
    elif getattr(entry, "version", ""):
        parts.append(entry.version)
    if getattr(entry, "size", ""):
        parts.append(entry.size)
    return " — ".join(parts)


def _change_rows(apt_plan):
    rows = []
    for entry in getattr(apt_plan, "installs", []) or []:
        if getattr(entry, "old_version", ""):
            rows.append({"title": entry.name, "subtitle": _entry_subtitle(entry)})
    for entry in getattr(apt_plan, "removes", []) or []:
        rows.append({"title": entry.name, "subtitle": _("Removed")})
    return rows


def _dependency_rows(apt_plan, package):
    rows = []
    for entry in apt_plan.dependencies(package):
        rows.append({"title": entry.name, "subtitle": _entry_subtitle(entry)})
    return rows


def _disk_space_label(apt_plan):
    if getattr(apt_plan, "disk_space_freed", False):
        return _("Disk space freed")
    return _("Disk space used")


def install_plan_model(plan):
    """Prépare les données affichées dans le plan d'installation."""
    rows = [
        (_("Name"), plan.package),
        (_("Version"), plan.version),
        (_("Architecture"), plan.architecture),
        (_("Container"), plan.container),
        (_("Download size"), plan.apt_plan.download_size or _("Unknown")),
        (_disk_space_label(plan.apt_plan), plan.apt_plan.disk_space or _("Unknown")),
    ]
    return {
        "package_rows": rows,
        "dependencies": _dependency_rows(plan.apt_plan, plan.package),
        "changes": _change_rows(plan.apt_plan),
        "scripts": _("Present") if plan.has_install_scripts else _("None"),
        "menu": _("Present") if plan.has_menu_entry else _("No menu entry"),
    }


def update_plan_model(plan):
    """Prépare les données affichées dans le plan de mise à jour."""
    if getattr(plan, "reinstall", False):
        rows = [
            (_("Application"), plan.display_name),
            (_("Package"), plan.package),
            (_("Version"), plan.new_version),
            (_("Container"), plan.container),
        ]
        title = _("Reinstall plan")
        description = _("Review the reinstall. The same package version is installed again in the same container, and the application data is kept.")
        confirm_label = _("_Reinstall")
    else:
        rows = [
            (_("Application"), plan.display_name),
            (_("Package"), plan.package),
            (_("Current version"), plan.current_version),
            (_("New version"), plan.new_version),
            (_("Container"), plan.container),
        ]
        title = _("Update plan")
        description = _("Review the update. The new package is installed in the same container, and the previous version is kept if the installation fails.")
        confirm_label = _("_Update")
    rows.append((_("Download size"), plan.apt_plan.download_size or _("Unknown")))
    rows.append((_disk_space_label(plan.apt_plan), plan.apt_plan.disk_space or _("Unknown")))
    return {
        "application_rows": rows,
        "dependencies": _dependency_rows(plan.apt_plan, plan.package),
        "changes": _change_rows(plan.apt_plan),
        "scripts": _("Present") if plan.has_install_scripts else _("None"),
        "data": _("Kept"),
        "window_title": title,
        "description": description,
        "confirm_label": confirm_label,
    }


def uninstall_plan_model(plan):
    """Prépare les paquets retirés et les dossiers de données proposés."""
    removals = list(getattr(plan.apt_plan, "removes", []) or [])
    packages = []
    main_found = False
    for entry in removals:
        name = getattr(entry, "name", "")
        if not name:
            continue
        if name == plan.package:
            main_found = True
            label = _("Application")
        else:
            label = _("Dependency")
        packages.append({"title": name, "subtitle": label})
    if not main_found:
        packages.insert(0, {"title": plan.package, "subtitle": _("Application")})
    folders = data_folder_models(plan.data_folders)
    return {
        "packages": packages,
        "folders": folders,
        "name_folders": [
            folder for folder in folders if folder["match"] != "new"
        ],
        "new_folders": [
            folder for folder in folders if folder["match"] == "new"
        ],
    }


def remove_all_plan_model(plan):
    """Prépare le résumé affiché avant la suppression totale."""
    container_names = [
        item.get("name", "")
        for item in plan.containers or []
        if isinstance(item, dict) and item.get("name")
    ]
    untracked_names = [
        item.get("name", "")
        for item in plan.untracked_containers or []
        if isinstance(item, dict) and item.get("name")
    ]
    all_names = container_names + untracked_names
    if untracked_names:
        containers_text = "%s — %s" % (
            ", ".join(all_names),
            _("%d untracked") % len(untracked_names),
        )
    else:
        containers_text = ", ".join(all_names) if all_names else _("None")
    managed_count = 0
    for app in plan.apps or []:
        if not isinstance(app, dict):
            continue
        managed_count += len(app.get("desktop_entry_paths") or [])
        managed_count += len(app.get("icon_paths") or [])
    return {
        "summary_rows": [
            (_("Applications"), str(len(plan.apps or []))),
            (_("Containers"), containers_text),
            (_("Menu entries and icons"), str(managed_count)),
        ],
        "folders": data_folder_models(plan.data_folders),
    }


def startup_notices(report):
    """Renvoie les messages à afficher après le démarrage du contrôleur."""
    notices = []
    status = getattr(report, "state_status", "")
    if status == "restored_backup":
        notices.append(
            {
                "heading": _("Local state restored"),
                "body": _("The local state was unreadable. DebLauncher restored the backup copy."),
            }
        )
    elif status == "empty_lost":
        notices.append(
            {
                "heading": _("Local state lost"),
                "body": _("The local state is unreadable. DebLauncher starts with an empty state and searches for existing containers."),
            }
        )
    unresolved = getattr(report, "unresolved_operation", None)
    if isinstance(unresolved, dict) and unresolved.get("message"):
        notices.append(
            {
                "heading": _("Interrupted operation"),
                "body": str(unresolved["message"]),
            }
        )
    elif getattr(report, "resumed_operation", False):
        notices.append(
            {
                "heading": _("Interrupted operation"),
                "body": _("DebLauncher resumed the interrupted operation."),
            }
        )
    return notices


def error_message(error):
    """Prépare un message d'erreur explicite pour l'utilisateur."""
    heading = _("Operation failed")
    if isinstance(error, ControllerError):
        message = getattr(error, "message", None) or _("An unexpected error occurred.")
        detail = getattr(error, "detail", "")
    elif isinstance(error, HostBridgeError):
        message = host_error_text(getattr(error, "code", ""))
        detail = technical_detail(error)
    else:
        message = _("An unexpected error occurred.")
        detail = type(error).__name__
    body = str(message)
    if isinstance(detail, str) and detail.strip():
        body = "%s\n\n%s\n%s" % (
            body,
            _("Technical details:"),
            detail.strip(),
        )
    return heading, body
