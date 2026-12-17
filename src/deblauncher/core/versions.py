# Fichier réalisé avec une assistance IA.
"""Validation et comparaison des paquets et versions Debian."""

from .constants import (
    ARCHITECTURE_RE,
    PACKAGE_NAME_RE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)


class VersionError(ValueError):
    """Version, nom de paquet ou architecture invalide."""


def validate_package_name(name):
    """Vérifie un nom de paquet Debian et le renvoie."""
    if (
        not isinstance(name, str)
        or PACKAGE_NAME_RE.fullmatch(name) is None
        or name.endswith(".")
    ):
        raise VersionError("Nom de paquet Debian invalide : %r" % (name,))
    return name


def validate_version(version):
    """Vérifie une version Debian et la renvoie."""
    if (
        not isinstance(version, str)
        or not version
        or any(character.isspace() or ord(character) < 32 for character in version)
    ):
        raise VersionError("Version Debian invalide : %r" % (version,))
    _split_version(version)
    return version


def validate_architecture(architecture):
    """Vérifie un nom d'architecture Debian et le renvoie."""
    if not isinstance(architecture, str) or ARCHITECTURE_RE.fullmatch(architecture) is None:
        raise VersionError("Architecture invalide : %r" % (architecture,))
    return architecture


def _split_version(version):
    """Sépare une version en epoch, version amont et révision Debian."""
    rest = version
    epoch = 0
    if ":" in rest:
        epoch_text, rest = rest.split(":", 1)
        if not epoch_text.isdigit():
            raise VersionError("Epoch Debian invalide : %r" % (version,))
        epoch = int(epoch_text)
    if "-" in rest:
        upstream, revision = rest.rsplit("-", 1)
        if not revision:
            raise VersionError("Révision Debian vide : %r" % (version,))
    else:
        upstream, revision = rest, ""
    if not upstream:
        raise VersionError("Version Debian invalide : %r" % (version,))
    return epoch, upstream, revision


def _order(character):
    """Valeur de tri d'un caractère selon l'algorithme de dpkg."""
    if character is None:
        return 0
    if character == "~":
        return -1
    if character.isalpha() and character.isascii():
        return ord(character)
    if character.isdigit() and character.isascii():
        return 0
    return ord(character) + 256


def _verrevcmp(left, right):
    """Compare deux fragments de version avec les règles de dpkg."""
    left_index = 0
    right_index = 0
    while left_index < len(left) or right_index < len(right):
        while True:
            left_char = left[left_index] if left_index < len(left) else None
            right_char = right[right_index] if right_index < len(right) else None
            left_non_digit = left_char is not None and not (
                left_char.isdigit() and left_char.isascii()
            )
            right_non_digit = right_char is not None and not (
                right_char.isdigit() and right_char.isascii()
            )
            if not left_non_digit and not right_non_digit:
                break
            differ = _order(left_char) - _order(right_char)
            if differ:
                return -1 if differ < 0 else 1
            if left_char is not None:
                left_index += 1
            if right_char is not None:
                right_index += 1

        while left_index < len(left) and left[left_index] == "0":
            left_index += 1
        while right_index < len(right) and right[right_index] == "0":
            right_index += 1

        first_differ = 0
        while (
            left_index < len(left)
            and right_index < len(right)
            and left[left_index].isdigit()
            and left[left_index].isascii()
            and right[right_index].isdigit()
            and right[right_index].isascii()
        ):
            if not first_differ:
                first_differ = ord(left[left_index]) - ord(right[right_index])
            left_index += 1
            right_index += 1

        if (
            left_index < len(left)
            and left[left_index].isdigit()
            and left[left_index].isascii()
        ):
            return 1
        if (
            right_index < len(right)
            and right[right_index].isdigit()
            and right[right_index].isascii()
        ):
            return -1
        if first_differ:
            return -1 if first_differ < 0 else 1
    return 0


def compare_versions(left, right):
    """Compare deux versions Debian : renvoie -1, 0 ou 1."""
    left_epoch, left_upstream, left_revision = _split_version(
        validate_version(left)
    )
    right_epoch, right_upstream, right_revision = _split_version(
        validate_version(right)
    )
    if left_epoch != right_epoch:
        return -1 if left_epoch < right_epoch else 1
    upstream = _verrevcmp(left_upstream, right_upstream)
    if upstream:
        return upstream
    return _verrevcmp(left_revision, right_revision)


def architecture_compatible(package_architecture, container_architecture):
    """Vérifie qu'un paquet correspond à l'architecture du conteneur."""
    validate_architecture(package_architecture)
    validate_architecture(container_architecture)
    return package_architecture in ("all", container_architecture)


def decide_update(installed_version, candidate_version, status):
    """Décide si un .deb permet une mise à jour ou une réinstallation.

    Renvoie "reinstall" pour une même version sur une application à réparer,
    "update" pour une version acceptée, et lève VersionError sinon.
    """
    validate_version(installed_version)
    validate_version(candidate_version)
    relation = compare_versions(candidate_version, installed_version)
    if status == STATUS_OK:
        if relation > 0:
            return "update"
        raise VersionError(
            "La version %s n'est pas plus récente que la version installée %s."
            % (candidate_version, installed_version)
        )
    if status == STATUS_NEEDS_REPAIR:
        if relation > 0:
            return "update"
        if relation == 0:
            return "reinstall"
        raise VersionError(
            "La version %s est plus ancienne que la version installée %s."
            % (candidate_version, installed_version)
        )
    raise VersionError("Statut d'application inconnu : %r" % (status,))
