# Fichier réalisé avec une assistance IA.
"""Messages de fin d'opération, sans dépendance à GTK."""

from gettext import gettext as _

from deblauncher.core.constants import APP_ID

UNINSTALL_COMMAND = "flatpak uninstall --delete-data " + APP_ID


def result_warnings(result):
    """Renvoie les avertissements d'un résultat d'opération."""
    if not isinstance(result, dict):
        return []
    warnings = result.get("warnings") or []
    return [str(item) for item in warnings]


def warning_messages(result):
    """Renvoie les messages d'avertissement d'une opération terminée."""
    if not isinstance(result, dict) or result.get("status") == "cancelled":
        return []
    warnings = result_warnings(result)
    if not warnings:
        return []
    return [(_("Operation completed with warnings"), "\n".join(warnings))]


def uninstall_messages(result):
    """Renvoie les messages affichés après une désinstallation."""
    if not isinstance(result, dict):
        return []
    messages = []
    errors = list(result.get("errors") or [])
    remaining = list(result.get("remaining_data_paths") or [])
    if result.get("status") == "partial" or errors or remaining:
        lines = [str(item) for item in errors]
        for path in remaining:
            lines.append(_("Data kept: %s") % path)
        messages.append(
            (
                _("Uninstall incomplete"),
                "\n".join(lines)
                or _("Some elements could not be removed."),
            )
        )
    messages.extend(warning_messages(result))
    return messages


def remove_all_messages(result):
    """Renvoie les messages affichés après une suppression totale."""
    if not isinstance(result, dict):
        return []
    messages = []
    errors = list(result.get("errors") or [])
    if result.get("status") == "partial" or errors:
        messages.append(
            (
                _("Removal incomplete"),
                "\n".join(str(item) for item in errors)
                or _("Some elements could not be removed."),
            )
        )
    else:
        messages.append(
            (
                _("DebLauncher"),
                _("Removal complete. To finish, uninstall DebLauncher with this command:"),
                UNINSTALL_COMMAND,
            )
        )
    messages.extend(warning_messages(result))
    return messages
