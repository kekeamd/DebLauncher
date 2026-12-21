# Fichier réalisé avec une assistance IA.
"""Textes d'erreur traduits et détails techniques bruts.

Les phrases écrites par l'assistant hôte ou par le pont ne sont jamais
montrées telles quelles. Seule la sortie brute d'un outil (`detail`) peut
apparaître, sous « Technical details: ».
"""

from gettext import gettext as _


def host_error_text(code):
    """Renvoie une phrase traduite pour un code d'erreur de l'hôte ou du pont."""
    messages = {
        "tool_missing": _("A required tool is missing on the host."),
        "timeout": _("A host command took too long."),
        "invalid_argument": _("The request is invalid."),
        "invalid_container": _("The container name is invalid."),
        "invalid_package": _("The package name is invalid."),
        "invalid_version": _("The package revision is invalid."),
        "invalid_path": _("The file path is invalid."),
        "invalid_command": _("The host command is invalid."),
        "invalid_payload": _("The request sent to the host is invalid."),
        "podman_invalid": _("Podman returned an unreadable response."),
        "podman_failed": _("Podman could not list the containers."),
        "container_missing": _("The container does not exist."),
        "container_not_owned": _("The container is not managed by DebLauncher."),
        "container_exists": _("The container already exists."),
        "create_failed": _("The container could not be created."),
        "start_failed": _("The container could not be started."),
        "stop_failed": _("The container could not be stopped."),
        "container_busy": _("The container is still in use."),
        "destroy_failed": _("The container could not be removed."),
        "architecture_failed": _("The container architecture could not be read."),
        "invalid_deb": _("The .deb package is invalid or incomplete."),
        "package_files_failed": _("The package files could not be listed."),
        "disk_check_failed": _("The free disk space could not be read."),
        "delete_failed": _("The data folder could not be removed."),
        "association_failed": _("The .deb association could not be updated."),
        "not_owned": _("The file is not managed by DebLauncher."),
        "menu_failed": _("The desktop entry could not be created."),
        "timer_failed": _("The automatic stop could not be scheduled."),
        "internal_error": _("The host helper hit an unexpected error."),
        "host_error": _("The host helper failed."),
        "flatpak_info_missing": _("The Flatpak application information is missing."),
        "flatpak_app_path_missing": _("The Flatpak application path is missing."),
        "flatpak_active_missing": _("The stable Flatpak link is missing or invalid."),
        "flatpak_active_mismatch": _("The stable Flatpak link does not point to the current commit."),
        "flatpak_stable_files_missing": _("The stable Flatpak files folder is invalid."),
        "stable_script_missing": _("A DebLauncher script is missing or not executable."),
        "flatpak_spawn_missing": _("flatpak-spawn is missing."),
        "host_timeout": _("The host helper did not answer in time."),
        "host_invalid_response": _("The host helper returned an unreadable response."),
    }
    return messages.get(code, _("The host helper reported an error."))


def technical_detail(error):
    """Renvoie seulement la sortie brute d'un outil, nettoyée et limitée à 500 caractères."""
    detail = getattr(error, "detail", "")
    if not isinstance(detail, str):
        return ""
    cleaned = detail.replace("\x00", "").strip()
    if len(cleaned) > 500:
        cleaned = cleaned[-500:].strip()
    return cleaned


def item_error_text(item, message):
    """Préfixe un message traduit par l'élément concerné."""
    return _("%(item)s: %(message)s") % {"item": item, "message": message}


def host_error_item_text(item, error):
    """Renvoie l'erreur de l'hôte préfixée, avec son détail brut éventuel."""
    message = item_error_text(item, host_error_text(getattr(error, "code", "")))
    detail = technical_detail(error)
    if detail:
        message = "%s\n%s\n%s" % (message, _("Technical details:"), detail)
    return message
