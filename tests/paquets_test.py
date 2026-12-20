#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Générateur de paquets .deb de test pour DebLauncher.

Le module n'utilise que la bibliothèque standard et n'appelle pas dpkg-deb.
Il produit des archives reproductibles avec un contenu fixe.
"""

import gzip
import io
import os
from pathlib import Path
import sys
import tarfile

DATE_FIXE = 0
MAINTENEUR = "DebLauncher tests <tests@invalid>"
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64">'
    '<rect width="64" height="64" fill="#3584e4"/>'
    "</svg>\n"
)


def _membre_ar(nom, contenu):
    entete = (
        "%-16s%-12s%-6s%-6s%-8s%-10s`\n"
        % (nom, DATE_FIXE, 0, 0, "100644", len(contenu))
    ).encode("ascii")
    if len(entete) != 60:
        raise ValueError("En-tête ar invalide pour %s" % nom)
    morceaux = [entete, contenu]
    if len(contenu) % 2:
        morceaux.append(b"\n")
    return b"".join(morceaux)


def _archive_ar(membres):
    """Assemble une archive ar à partir d'une liste (nom, contenu)."""
    morceaux = [b"!<arch>\n"]
    for nom, contenu in membres:
        morceaux.append(_membre_ar(nom, contenu))
    return b"".join(morceaux)


def _ajouter_dossier(archive, chemin, mode=0o755):
    info = tarfile.TarInfo(chemin.rstrip("/") + "/")
    info.type = tarfile.DIRTYPE
    info.mode = mode
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    info.mtime = DATE_FIXE
    archive.addfile(info)


def _ajouter_fichier(archive, chemin, donnees, mode=0o644):
    if isinstance(donnees, str):
        donnees = donnees.encode("utf-8")
    info = tarfile.TarInfo(chemin)
    info.type = tarfile.REGTYPE
    info.mode = mode
    info.uid = 0
    info.gid = 0
    info.uname = "root"
    info.gname = "root"
    info.mtime = DATE_FIXE
    info.size = len(donnees)
    archive.addfile(info, io.BytesIO(donnees))


def _archive_tar_gz(entrees):
    """Construit un tar.gz reproductible.

    `entrees` est une liste de tuples (chemin, contenu, mode), où un contenu
    None désigne un dossier. Les dossiers parents sont ajoutés une fois.
    """
    vus = set()
    buffer = io.BytesIO()
    with tarfile.open(
        fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT
    ) as archive:
        for chemin, contenu, mode in entrees:
            parties = chemin.strip("/").split("/")
            if contenu is None:
                parties = parties or []
                profondeur = len(parties)
            else:
                profondeur = len(parties) - 1
            for index in range(1, profondeur + 1):
                dossier = "./" + "/".join(parties[:index]) + "/"
                if dossier not in vus:
                    vus.add(dossier)
                    _ajouter_dossier(archive, dossier)
            if contenu is None:
                nom = "./" + "/".join(parties) + "/" if parties else "./"
                if nom not in vus:
                    vus.add(nom)
                    _ajouter_dossier(archive, nom, mode)
            else:
                _ajouter_fichier(archive, "./" + "/".join(parties), contenu, mode)
    return gzip.compress(buffer.getvalue(), compresslevel=9, mtime=0)


def _control(paquet, version, description, depends=None, conflicts=None):
    lignes = [
        "Package: %s" % paquet,
        "Version: %s" % version,
        "Architecture: all",
        "Maintainer: %s" % MAINTENEUR,
    ]
    if depends:
        lignes.append("Depends: %s" % depends)
    if conflicts:
        lignes.append("Conflicts: %s" % conflicts)
    lignes.append("Description: %s" % description)
    return "\n".join(lignes) + "\n"


def _script_fenetre(paquet, version, titre):
    return """#!/bin/sh
mkdir -p "$HOME/.config/{paquet}"
printf '%s %s\\n' "$(date +'%Y-%m-%d %H:%M:%S')" '{version}' >> "$HOME/.config/{paquet}/lancement.txt"
exec xterm -T "{titre}" -e sh -c 'echo "{titre} : fermez cette fenêtre pour quitter."; sleep 3600'
""".format(paquet=paquet, version=version, titre=titre)


def _script_multi(version):
    return """#!/bin/sh
argument="${1:-un}"
mkdir -p "$HOME/.config/dl-test-multi"
printf '%s %s\\n' "$(date +'%Y-%m-%d %H:%M:%S')" 'VERSION' >> "$HOME/.config/dl-test-multi/lancement.txt"
exec xterm -T "DL Test Multi $argument" -e sh -c 'echo "DL Test Multi $1 : fermez cette fenêtre pour quitter."; sleep 3600' sh "$argument"
""".replace("VERSION", version)


def _script_cli():
    return """#!/bin/sh
echo "DL Test CLI : paquet sans entree de menu."
"""


def _desktop(nom, exec_commande, icone, no_display=False):
    lignes = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=%s" % nom,
        "Exec=%s" % exec_commande,
        "Icon=%s" % icone,
        "Terminal=false",
    ]
    if no_display:
        lignes.append("NoDisplay=true")
    return "\n".join(lignes) + "\n"


def _paquet(dossier, fichier, paquet, version, description,
            entrees_data, preinst=None, depends=None, conflicts=None):
    entrees_control = [
        ("control", _control(
            paquet, version, description, depends=depends, conflicts=conflicts
        ), 0o644),
    ]
    if preinst is not None:
        entrees_control.append(("preinst", preinst, 0o755))
    ar = _archive_ar([
        ("debian-binary", b"2.0\n"),
        ("control.tar.gz", _archive_tar_gz(entrees_control)),
        ("data.tar.gz", _archive_tar_gz(entrees_data)),
    ])
    chemin = Path(dossier) / fichier
    chemin.write_bytes(ar)
    return str(chemin)


def _entrees_application(paquet, version, nom, titre, avec_menu=True,
                         no_display=False, depends="xterm"):
    entrees = [
        ("usr/bin/%s" % paquet, _script_fenetre(paquet, version, titre), 0o755),
        (
            "usr/share/icons/hicolor/scalable/apps/%s.svg" % paquet,
            SVG,
            0o644,
        ),
    ]
    if avec_menu:
        entrees.append((
            "usr/share/applications/%s.desktop" % paquet,
            _desktop(nom, paquet, paquet, no_display=no_display),
            0o644,
        ))
    return entrees


def _paquet_application(dossier, paquet, version, nom, titre,
                        fichier=None, no_display=False, conflicts=None,
                        preinst=None, depends="xterm"):
    fichier = fichier or "%s_%s_all.deb" % (paquet, version)
    return _paquet(
        dossier,
        fichier,
        paquet,
        version,
        "Application de test DebLauncher (%s)." % paquet,
        _entrees_application(
            paquet, version, nom, titre, no_display=no_display
        ),
        preinst=preinst,
        depends=depends,
        conflicts=conflicts,
    )


def generer_tous(dossier):
    """Écrit tous les paquets de test dans `dossier` et renvoie leurs chemins."""
    cible = Path(dossier)
    cible.mkdir(parents=True, exist_ok=True)
    chemins = []
    for version, suffixe in (("1.0", "1.0"), ("2.0", "2.0"), ("0.9", "0.9")):
        chemins.append(_paquet_application(
            cible,
            "dl-test-app",
            version,
            "DL Test App",
            "DL Test App %s" % version,
            fichier="dl-test-app_%s_all.deb" % suffixe,
            depends="xterm, figlet",
        ))
    chemins.append(_paquet_application(
        cible,
        "dl-test-app",
        "3.0-casse",
        "DL Test App",
        "DL Test App 3.0-casse",
        fichier="dl-test-app_3.0-casse_all.deb",
        preinst="#!/bin/sh\nexit 1\n",
        depends="xterm, figlet",
    ))
    chemins.append(_paquet_application(
        cible,
        "dl-test-conflit",
        "1.0",
        "DL Test Conflit",
        "DL Test Conflit 1.0",
        conflicts="dl-test-app",
    ))
    chemins.append(_paquet(
        cible,
        "dl-test-multi_1.0_all.deb",
        "dl-test-multi",
        "1.0",
        "Application de test avec plusieurs entrées de menu.",
        [
            ("usr/bin/dl-test-multi", _script_multi("1.0"), 0o755),
            (
                "usr/share/applications/dl-test-multi-un.desktop",
                _desktop("DL Test Multi Un", "dl-test-multi un", "dl-test-multi"),
                0o644,
            ),
            (
                "usr/share/applications/dl-test-multi-deux.desktop",
                _desktop(
                    "DL Test Multi Deux", "dl-test-multi deux", "dl-test-multi"
                ),
                0o644,
            ),
            (
                "usr/share/applications/dl-test-multi-cache.desktop",
                _desktop(
                    "DL Test Multi Caché",
                    "dl-test-multi trois",
                    "dl-test-multi",
                    no_display=True,
                ),
                0o644,
            ),
            (
                "usr/share/icons/hicolor/scalable/apps/dl-test-multi.svg",
                SVG,
                0o644,
            ),
        ],
        depends="xterm",
    ))
    chemins.append(_paquet_application(
        cible,
        "dl-test-cache",
        "1.0",
        "DL Test Caché",
        "DL Test Caché 1.0",
        no_display=True,
    ))
    chemins.append(_paquet(
        cible,
        "dl-test-cli_1.0_all.deb",
        "dl-test-cli",
        "1.0",
        "Outil en ligne de commande sans entrée de menu.",
        [("usr/bin/dl-test-cli", _script_cli(), 0o755)],
    ))
    return chemins


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage : python3 tests/paquets_test.py <dossier>", file=sys.stderr)
        return 2
    for chemin in generer_tous(argv[0]):
        print(chemin)
    return 0


if __name__ == "__main__":
    sys.exit(main())
