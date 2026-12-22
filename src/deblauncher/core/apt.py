# Fichier réalisé avec une assistance IA.
"""Analyse des sorties d'APT et des simulations d'opérations."""

from dataclasses import dataclass, field
import re

INST_RE = re.compile(
    r"^Inst ([^\s]+)(?: \[([^\]]+)\])? "
    r"\(([^ ]+) ([^ )]+)(?: \[([^\]]+)\])?\)"
)
REMOVE_RE = re.compile(r"^(?:Remv|Purg) ([^\s]+)(?: \[([^\]]+)\])?")
# Choix assumé : on n'affiche que ce qui reste à télécharger. Dans « Need to get 18.8 MB/23.5 MB », le total (23.5 MB) compte aussi les fichiers déjà présents, comme le .deb fourni : on l'ignore volontairement.
NEED_TO_GET_RE = re.compile(r"^Need to get ([0-9][0-9.,]*\s*[kKMGT]?B)(?:/[0-9][0-9.,]*\s*[kKMGT]?B)? of archives")
DISK_SPACE_RE = re.compile(r"^After this operation, ([^ ]+(?: [^ ]+)?) ")
SIZE_RE = re.compile(r"^([0-9][0-9.,]*)\s*([kKMGT]?B)$")


class AptError(ValueError):
    """Sortie APT illisible."""


@dataclass(frozen=True)
class AptEntry:
    """Paquet touché par une opération APT simulée."""

    name: str
    version: str
    architecture: str
    old_version: str = ""
    size: str = ""


@dataclass
class AptPlan:
    """Résultat analysé d'une simulation APT."""

    installs: list = field(default_factory=list)
    removes: list = field(default_factory=list)
    download_size: str = ""
    disk_space: str = ""
    disk_space_freed: bool = False

    def dependencies(self, main_package):
        """Renvoie les paquets à installer autres que le paquet principal."""
        return [entry for entry in self.installs if entry.name != main_package]

    def upgrades(self):
        """Renvoie les paquets déjà installés qui seront mis à jour."""
        return [entry for entry in self.installs if entry.old_version]


def parse_size_bytes(text):
    """Convertit une taille APT (kB, MB, GB) en octets, ou None."""
    if not isinstance(text, str):
        return None
    match = SIZE_RE.match(text.strip())
    if match is None:
        return None
    try:
        number = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    unit = match.group(2).upper()
    factors = {
        "B": 1,
        "KB": 1000,
        "MB": 1000 ** 2,
        "GB": 1000 ** 3,
        "TB": 1000 ** 4,
    }
    return int(number * factors[unit])


def _parse_inst(line):
    match = INST_RE.match(line)
    if match is None:
        return None
    return AptEntry(
        name=match.group(1),
        version=match.group(3),
        architecture=match.group(4),
        old_version=match.group(2) or "",
        size=match.group(5) or "",
    )


def _parse_remove(line):
    match = REMOVE_RE.match(line)
    if match is None:
        return None
    return AptEntry(
        name=match.group(1),
        version="",
        architecture="",
        old_version=match.group(2) or "",
    )


def parse_plan(output):
    """Analyse la sortie texte d'une simulation apt-get."""
    plan = AptPlan()
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        entry = _parse_inst(line)
        if entry is not None:
            plan.installs.append(entry)
            continue
        entry = _parse_remove(line)
        if entry is not None:
            plan.removes.append(entry)
            continue
        if line.startswith("Need to get "):
            match = NEED_TO_GET_RE.match(line)
            if match:
                plan.download_size = match.group(1)
            continue
        if line.startswith("After this operation, "):
            match = DISK_SPACE_RE.match(line)
            if match:
                plan.disk_space = match.group(1)
                plan.disk_space_freed = line.endswith("will be freed.")
    return plan


def parse_sizes(output):
    """Extrait la taille du téléchargement et l'espace disque d'une sortie APT."""
    download_size = ""
    disk_space = ""
    freed = False
    for raw in (output or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        if not download_size:
            match = NEED_TO_GET_RE.match(line)
            if match:
                download_size = match.group(1)
                continue
        if not disk_space:
            match = DISK_SPACE_RE.match(line)
            if match:
                disk_space = match.group(1)
                freed = line.endswith("will be freed.")
    return download_size, disk_space, freed


def parse_uninstall_plan(output):
    """Analyse une simulation de désinstallation (remove + autoremove)."""
    plan = parse_plan(output)
    if not plan.removes:
        raise AptError("The uninstall simulation lists no package to remove.")
    return plan


def classify_apt_error(output):
    """Classe une erreur APT : "conflict" ou "fatal".

    Seul un conflit ou des dépendances non satisfaites peuvent être résolus
    par un autre conteneur. Toute autre erreur est indépendante du conteneur.
    """
    text = output.lower()
    fatal_markers = (
        "failed to fetch",
        "temporary failure resolving",
        "could not resolve",
        "unable to fetch",
        "network is unreachable",
        "no space left on device",
        "not enough free space",
        "you don't have enough free space",
        "could not get lock",
        "unable to acquire the dpkg frontend lock",
        "is another process using it",
        "is not a valid deb archive",
        "not a valid deb archive",
        "malformed",
        "could not open lock file",
        "read-only file system",
        "input/output error",
    )
    for marker in fatal_markers:
        if marker in text:
            return "fatal"
    conflict_markers = (
        "unmet dependencies",
        "unable to correct problems",
        "held broken packages",
        "conflicts:",
        "breaks:",
        "depends:",
        "dpkg: dependency problems prevent configuration",
        "trying to overwrite",
    )
    for marker in conflict_markers:
        if marker in text:
            return "conflict"
    return "fatal"


def has_desktop_entry(package_files):
    """Indique si la liste de fichiers d'un paquet contient un .desktop."""
    return bool(desktop_entries(package_files))


def desktop_entries(package_files):
    """Extrait les chemins .desktop d'une liste de fichiers de paquet."""
    entries = []
    for path in package_files:
        if not isinstance(path, str):
            continue
        normalized = path.strip()
        if (
            normalized.startswith(("/usr/share/applications/", "/usr/local/share/applications/"))
            and normalized.endswith(".desktop")
            and ".." not in normalized.split("/")
        ):
            entries.append(normalized)
    return entries
