# Fichier réalisé avec une assistance IA.
"""Génération et réparation des fichiers .desktop des applications."""

import os
import re

from .constants import DESKTOP_KEYS, is_valid_container_name
from .versions import VersionError, validate_architecture, validate_package_name, validate_version

APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_SAFE_ARG_RE = re.compile(r"^[A-Za-z0-9_./:@+,=-]+$")


class DesktopError(ValueError):
    """Fichier .desktop ou chemin de lanceur invalide."""


def quote_exec_arg(argument):
    """Cite un argument pour la clé Exec d'un fichier .desktop."""
    if not isinstance(argument, str) or "\n" in argument or "\x00" in argument:
        raise DesktopError("Argument Exec invalide.")
    if argument and _SAFE_ARG_RE.fullmatch(argument):
        return argument
    escaped = (
        argument.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    return '"%s"' % escaped


def validate_stable_run_path(path):
    """Vérifie qu'un chemin de lanceur est absolu et sans caractère de contrôle."""
    if (
        not isinstance(path, str)
        or not os.path.isabs(path)
        or "\n" in path
        or "\x00" in path
    ):
        raise DesktopError("Chemin de lanceur invalide : %r" % (path,))
    return path


def desktop_filename(app_id):
    """Nom de fichier .desktop créé dans le dossier du menu."""
    if not isinstance(app_id, str) or APP_ID_RE.fullmatch(app_id) is None:
        raise DesktopError("Identifiant d'application invalide : %r" % (app_id,))
    return "io.github.kekeamd.DebLauncher.%s.desktop" % app_id


def parse_desktop_keys(text):
    """Lit les clés de la section [Desktop Entry] d'un fichier .desktop."""
    if not isinstance(text, str):
        raise DesktopError("Contenu .desktop invalide.")
    keys = {}
    in_entry = True
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if not in_entry or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key not in keys:
            keys[key] = value.strip()
    return keys


def _rewrite_desktop_entry(text, replacements):
    """Remplace des clés dans [Desktop Entry], en conservant le reste."""
    lines = text.splitlines()
    output = []
    in_entry = False
    found_entry = False
    written = set()

    def flush_missing():
        for key, value in replacements.items():
            if key not in written:
                output.append("%s=%s" % (key, value))
                written.add(key)

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_entry:
                flush_missing()
            in_entry = stripped == "[Desktop Entry]"
            if in_entry:
                found_entry = True
            output.append(line)
            continue
        if in_entry and "=" in stripped and not stripped.startswith("#"):
            key = stripped.split("=", 1)[0].strip()
            if key in replacements:
                if key not in written:
                    output.append("%s=%s" % (key, replacements[key]))
                    written.add(key)
                continue
        output.append(line)

    if in_entry:
        flush_missing()
    if not found_entry:
        output = ["[Desktop Entry]"] + [
            "%s=%s" % item for item in replacements.items()
        ]

    return "\n".join(output).rstrip("\n") + "\n"


def build_launcher_desktop(
    original_text,
    container,
    package,
    version,
    app_id,
    stable_run_path,
    icon_path=None,
):
    """Construit un .desktop marqué DebLauncher à partir de celui du paquet."""
    if not is_valid_container_name(container):
        raise DesktopError("Nom de conteneur invalide.")
    try:
        validate_package_name(package)
        validate_version(version)
    except VersionError as error:
        raise DesktopError(str(error)) from error
    if APP_ID_RE.fullmatch(app_id or "") is None:
        raise DesktopError("Identifiant d'application invalide.")
    validate_stable_run_path(stable_run_path)
    keys = parse_desktop_keys(original_text)
    original_exec = keys.get("Exec", "").strip()
    if not original_exec or "\n" in original_exec or "\x00" in original_exec:
        raise DesktopError("Le fichier .desktop du paquet n'a pas de commande Exec valide.")
    exec_value = " ".join(
        [
            quote_exec_arg(stable_run_path),
            "--container",
            quote_exec_arg(container),
            "--app-id",
            quote_exec_arg(app_id),
            "--",
            original_exec,
        ]
    )
    replacements = {
        "TryExec": stable_run_path,
        "Exec": exec_value,
        "X-DebLauncher-Container": container,
        "X-DebLauncher-Package": package,
        "X-DebLauncher-Version": version,
    }
    if icon_path:
        validate_stable_run_path(icon_path)
        replacements["Icon"] = icon_path
    return _rewrite_desktop_entry(original_text, replacements)


def rewrite_launcher_desktop(existing_text, stable_run_path):
    """Remplace le chemin stable des clés TryExec et Exec d'un lanceur."""
    validate_stable_run_path(stable_run_path)
    keys = parse_desktop_keys(existing_text)
    for key in DESKTOP_KEYS:
        if not keys.get(key):
            raise DesktopError("Le fichier .desktop n'est pas marqué DebLauncher (%s)." % key)
    old_exec = keys.get("Exec", "").strip()
    if " -- " not in old_exec:
        raise DesktopError("La commande Exec du lanceur n'a pas le format attendu.")
    prefix, original_exec = old_exec.split(" -- ", 1)
    match = re.fullmatch(
        r".+?\s+--container\s+(\S+)\s+--app-id\s+(\S+)", prefix
    )
    if match is None:
        raise DesktopError("La commande Exec du lanceur est incomplète.")
    container = match.group(1).strip('"')
    app_id_value = match.group(2).strip('"')
    if not is_valid_container_name(container):
        raise DesktopError("Conteneur invalide dans le lanceur.")
    if keys.get("X-DebLauncher-Container") != container:
        raise DesktopError("Le conteneur du lanceur ne correspond pas à ses clés.")
    exec_value = " ".join(
        [
            quote_exec_arg(stable_run_path),
            "--container",
            quote_exec_arg(container),
            "--app-id",
            quote_exec_arg(app_id_value),
            "--",
            original_exec,
        ]
    )
    replacements = {
        "TryExec": stable_run_path,
        "Exec": exec_value,
    }
    return _rewrite_desktop_entry(existing_text, replacements)
