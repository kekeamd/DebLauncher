#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Outil guidé pour les tests H1 (suite), H3, H4 et H5 de DebLauncher.

L'outil affiche les actions à faire dans l'interface, vérifie l'état de la
machine, pose des questions oui/non et écrit un rapport après chaque étape.
"""

import argparse
import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

import paquets_test

APP_ID = "io.github.kekeamd.DebLauncher"
LABEL = APP_ID
DATA_DIR = Path.home() / ".var" / "app" / APP_ID
STATE_PATH = DATA_DIR / "state.json"
LOCKS_DIR = DATA_DIR / "locks"
REFS_DIR = LOCKS_DIR / "refs"
ICONS_DIR = DATA_DIR / "icons"
APPLICATIONS_DIR = Path.home() / ".local" / "share" / "applications"
CACHE_DIR = Path.home() / ".cache" / "deblauncher-tests"
DEBS_DIR = CACHE_DIR / "debs"
REPORT_PATH = CACHE_DIR / "rapport-parcours.md"
REPORT_LINK_PATH = Path(__file__).resolve().parent / "rapport-parcours.md"
REPORT_DATA_PATH = CACHE_DIR / "rapport-parcours.json"
STATE_BACKUP_PATH = CACHE_DIR / "state-sauvegarde.json"
STATE_BAK_PATH = STATE_PATH.with_name("state.json.bak")
STATE_BAK_BACKUP_PATH = CACHE_DIR / "state-sauvegarde.json.bak"
DESKTOP_BACKUP_NAME = "desktop-sauvegarde.desktop"
DESKTOP_META_NAME = "desktop-sauvegarde.json"
TIMER_PATTERN = re.compile(r"deblauncher-idle-[A-Za-z0-9_.:@-]+\.timer")
DESKTOP_PATTERN = "io.github.kekeamd.DebLauncher.*.desktop"
ANCIEN_CHEMIN_LANCEUR = "/ancien/chemin/deblauncher-run"
FICHIERS_DEB = {
    "app1": "dl-test-app_1.0_all.deb",
    "app2": "dl-test-app_2.0_all.deb",
    "app09": "dl-test-app_0.9_all.deb",
    "app3casse": "dl-test-app_3.0-casse_all.deb",
    "conflit": "dl-test-conflit_1.0_all.deb",
    "multi": "dl-test-multi_1.0_all.deb",
    "cache": "dl-test-cache_1.0_all.deb",
    "cli": "dl-test-cli_1.0_all.deb",
}

TITRES_ATTENDUS = [
    "H1.1", "H3.1",
    "H4.1", "H4.2", "H4.3", "H4.4", "H4.5", "H4.6", "H4.7", "H4.8",
    "H4.9", "H4.10", "H4.11", "H4.12", "H4.13", "H4.14", "H4.15",
    "H4.16", "H4.17",
    "H5.1", "H5.2", "H5.3", "H5.4", "H5.5", "H5.6", "H5.7",
    "H4.18",
]


# ---------------------------------------------------------------------------
# Utilitaires généraux


def _commande(argv, timeout=60):
    try:
        return subprocess.run(
            argv,
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def _confirmer(question):
    while True:
        try:
            reponse = input("%s [o/n] " % question).strip().lower()
        except EOFError:
            return False
        if reponse in ("o", "oui"):
            return True
        if reponse in ("n", "non"):
            return False
        print("Répondez o ou n.")


def _question_visuelle(question):
    while True:
        try:
            reponse = input("%s [o/n] " % question).strip().lower()
        except EOFError:
            print()
            return False
        if reponse in ("o", "oui"):
            return True
        if reponse in ("n", "non"):
            return False
        print("Répondez o ou n.")


def _commentaire():
    try:
        return input("Commentaire (une ligne, Entrée pour aucun) : ").strip()
    except EOFError:
        print()
        return ""


def _attendre_action():
    while True:
        try:
            reponse = input(
                "Appuyez sur Entrée quand c'est fait "
                "(ou « p » pour passer, « q » pour quitter)."
            ).strip().lower()
        except EOFError:
            print()
            return "q"
        if reponse == "":
            return "entree"
        if reponse in ("p", "q"):
            return reponse
        print("Réponse inconnue. Entrée, p ou q.")


def _attendre_entree(message):
    try:
        input(message)
    except EOFError:
        print()


def _indenter(texte, indent):
    return "\n".join(
        indent + ligne if ligne else ligne
        for ligne in texte.splitlines()
    )


def _v(label, ok, detail=""):
    return {"label": label, "ok": bool(ok), "detail": str(detail or "")}


# ---------------------------------------------------------------------------
# Lecture de l'état et des fichiers


def lire_etat():
    """Lit state.json, sans le modifier. Renvoie le dictionnaire ou None."""
    try:
        donnees = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return donnees if isinstance(donnees, dict) else None


def _apps(state):
    if not isinstance(state, dict):
        return []
    apps = state.get("apps")
    if not isinstance(apps, list):
        return []
    return [app for app in apps if isinstance(app, dict)]


def app_par_paquet(state, paquet):
    for app in _apps(state):
        if app.get("package_name") == paquet or app.get("id") == paquet:
            return app
    return None


def _apps_paquet(state, paquet):
    return [
        app for app in _apps(state)
        if app.get("package_name") == paquet or app.get("id") == paquet
    ]


def _statut_ok(app):
    return bool(app) and app.get("status") in ("ok", "installed") and not app.get(
        "repair_reason"
    )


def _pending_vide(state):
    return isinstance(state, dict) and not state.get("pending_operation")


def conteneurs_deblauncher():
    """Liste les conteneurs étiquetés DebLauncher, ou None si podman échoue."""
    resultat = _commande(
        [
            "podman", "ps", "-a",
            "--filter", "label=%s=1" % LABEL,
            "--format", "{{.Names}}\t{{.State}}",
        ],
        timeout=30,
    )
    if resultat is None or resultat.returncode != 0:
        return None
    conteneurs = []
    for ligne in (resultat.stdout or "").splitlines():
        morceaux = ligne.split("\t")
        if len(morceaux) < 2:
            morceaux = ligne.split()
        if len(morceaux) < 2:
            continue
        nom = morceaux[0].strip()
        if nom:
            conteneurs.append(
                {"name": nom, "state": morceaux[1].strip().lower()}
            )
    return conteneurs


def _etat_conteneur(nom, conteneurs=None):
    if conteneurs is None:
        conteneurs = conteneurs_deblauncher()
    if conteneurs is None:
        return None
    for conteneur in conteneurs:
        if conteneur["name"] == nom:
            return conteneur["state"]
    return None


def _version_paquet(conteneur, paquet):
    """Renvoie (requete_ok, version). Une version vide signifie absent.

    Si le conteneur est arrêté, le démarrer le temps de la requête puis
    le remettre dans son état d'origine.
    """
    conteneurs = conteneurs_deblauncher()
    if conteneurs is None:
        return False, "podman indisponible"
    etat = _etat_conteneur(conteneur, conteneurs)
    if etat is None:
        return False, "conteneur %s absent" % conteneur
    redemarre = False
    if etat != "running":
        demarrage = _commande(["podman", "start", conteneur], timeout=60)
        if demarrage is None:
            return False, "conteneur arrêté, démarrage impossible : podman indisponible"
        if demarrage.returncode != 0:
            detail = (
                (demarrage.stderr or demarrage.stdout or "").strip()[-300:]
                or "code %s" % demarrage.returncode
            )
            return (
                False,
                "conteneur arrêté, démarrage impossible : %s" % detail,
            )
        redemarre = True
    try:
        resultat = _commande(
            [
                "podman", "exec", conteneur,
                "dpkg-query", "-W", "-f", "${Version}", paquet,
            ],
            timeout=30,
        )
        if resultat is None:
            return False, "podman indisponible"
        if resultat.returncode == 0:
            return True, (resultat.stdout or "").strip()
        sortie = ((resultat.stderr or "") + "\n" + (resultat.stdout or "")).lower()
        if "no packages found" in sortie or "is not installed" in sortie:
            return True, ""
        detail = (resultat.stderr or resultat.stdout or "").strip()[-300:]
        return False, detail or ("code %s" % resultat.returncode)
    finally:
        if redemarre:
            _commande(["podman", "stop", conteneur], timeout=90)


def instruction_h417(state):
    """Texte de l'opération à faire en H4.17 selon l'état de DL Test App."""
    app = app_par_paquet(state, "dl-test-app")
    if app is None:
        return "Installez dl-test-app_1.0_all.deb"
    if _statut_ok(app):
        return "Mettez-la à jour avec dl-test-app_2.0_all.deb"
    version = str(app.get("version") or "1.0")
    return "« Réinstaller » avec dl-test-app_%s_all.deb" % version


def _minuteries():
    """Noms des unités .timer deblauncher-idle-*, ou None si systemctl échoue."""
    resultat = _commande(
        [
            "systemctl", "--user", "list-timers", "--all", "--no-pager",
            "deblauncher-idle-*",
        ],
        timeout=30,
    )
    if resultat is None or resultat.returncode != 0:
        return None
    unites = sorted(set(TIMER_PATTERN.findall(resultat.stdout or "")))
    return unites


def _cles_desktop(texte):
    cles = {}
    dans_entree = False
    for brute in texte.splitlines():
        ligne = brute.strip()
        if not ligne or ligne.startswith("#"):
            continue
        if ligne.startswith("[") and ligne.endswith("]"):
            dans_entree = ligne == "[Desktop Entry]"
            continue
        if dans_entree and "=" in ligne:
            cle, valeur = ligne.split("=", 1)
            cles[cle.strip()] = valeur.strip()
    return cles


def entrees_desktop():
    entrees = []
    try:
        chemins = sorted(APPLICATIONS_DIR.glob(DESKTOP_PATTERN))
    except OSError:
        chemins = []
    for chemin in chemins:
        try:
            texte = chemin.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        cles = _cles_desktop(texte)
        entrees.append({
            "path": str(chemin),
            "name": cles.get("Name", ""),
            "package": cles.get("X-DebLauncher-Package", ""),
            "container": cles.get("X-DebLauncher-Container", ""),
            "version": cles.get("X-DebLauncher-Version", ""),
            "try_exec": cles.get("TryExec", ""),
            "exec": cles.get("Exec", ""),
            "no_display": cles.get("NoDisplay", "").strip().lower() == "true",
        })
    return entrees


def entrees_paquet(paquet):
    return [e for e in entrees_desktop() if e["package"] == paquet]


def _try_exec_executable(entree):
    chemin = entree.get("try_exec") or ""
    return bool(chemin) and os.path.isfile(chemin) and os.access(chemin, os.X_OK)


def _exec_valide(entree, conteneur, app_id):
    try:
        jetons = shlex.split(entree.get("exec") or "")
    except ValueError:
        return False
    for index, jeton in enumerate(jetons):
        if not jeton.endswith("deblauncher-run"):
            continue
        suite = jetons[index + 1:index + 5]
        return suite == ["--container", conteneur, "--app-id", app_id]
    return False


def _icones(app, exiger=True):
    if not app:
        return False, "application absente"
    chemins = [p for p in (app.get("icon_paths") or []) if isinstance(p, str)]
    if not chemins:
        return not exiger, "aucune icône listée"
    absentes = [p for p in chemins if not os.path.isfile(p)]
    return not absentes, "icône absente : %s" % absentes[0] if absentes else ""


def _fichier_lancement(paquet):
    return Path.home() / ".config" / paquet / "lancement.txt"


def _derniere_ligne_lancement(paquet):
    try:
        lignes = [
            ligne.strip()
            for ligne in _fichier_lancement(paquet).read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
            if ligne.strip()
        ]
    except OSError:
        return None
    return lignes[-1] if lignes else None


def _refs_lancement(conteneur):
    try:
        fichiers = sorted(REFS_DIR.glob("*.json"))
    except OSError:
        return []
    refs = []
    for chemin in fichiers:
        try:
            donnees = json.loads(chemin.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(donnees, dict) and donnees.get("container") == conteneur:
            refs.append(donnees)
    return refs


def _icones_restantes():
    if not ICONS_DIR.is_dir():
        return []
    fichiers = []
    for chemin in ICONS_DIR.rglob("*"):
        if chemin.is_file():
            fichiers.append(str(chemin))
    return fichiers


def _flatpak_installe():
    resultat = _commande(["flatpak", "info", APP_ID], timeout=30)
    return resultat is not None and resultat.returncode == 0


def _flatpak_en_cours():
    resultat = _commande(
        ["flatpak", "ps", "--columns=application"], timeout=30
    )
    if resultat is None or resultat.returncode != 0:
        return None
    lignes = [ligne.strip() for ligne in (resultat.stdout or "").splitlines()]
    return APP_ID in lignes


# ---------------------------------------------------------------------------
# Réécriture et sauvegarde du lanceur (H4.10)


def reecrire_lanceur(texte, ancien, nouveau):
    """Remplace `ancien` par `nouveau` dans TryExec et Exec seulement."""
    morceaux = []
    for ligne in texte.splitlines(keepends=True):
        contenu = ligne.rstrip("\r\n")
        fin = ligne[len(contenu):]
        if (
            (contenu.startswith("TryExec=") or contenu.startswith("Exec="))
            and ancien
        ):
            contenu = contenu.replace(ancien, nouveau)
        morceaux.append(contenu + fin)
    return "".join(morceaux)


def sauvegarder_lanceur(chemin, dossier=CACHE_DIR):
    """Sauvegarde un .desktop tel quel et le chemin d'origine."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    donnees = Path(chemin).read_bytes()
    (dossier / DESKTOP_BACKUP_NAME).write_bytes(donnees)
    (dossier / DESKTOP_META_NAME).write_text(
        json.dumps({"chemin": str(chemin)}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return dossier / DESKTOP_BACKUP_NAME


def restaurer_lanceur(dossier=CACHE_DIR):
    """Restaure le .desktop sauvegardé à l'octet près. Renvoie son chemin."""
    dossier = Path(dossier)
    meta = json.loads(
        (dossier / DESKTOP_META_NAME).read_text(encoding="utf-8")
    )
    chemin = Path(meta["chemin"])
    donnees = (dossier / DESKTOP_BACKUP_NAME).read_bytes()
    chemin.write_bytes(donnees)
    return chemin


# ---------------------------------------------------------------------------
# Rapport


def generer_rapport(resultats, date_texte=None):
    date_texte = date_texte or time.strftime("%Y-%m-%d %H:%M:%S")
    lignes = [
        "# Rapport du parcours guidé DebLauncher",
        "",
        "Date : %s" % date_texte,
        "",
    ]
    for resultat in resultats:
        lignes.append(
            "## %s — %s" % (resultat.get("id", "?"), resultat.get("titre", ""))
        )
        lignes.append("")
        statut = resultat.get("statut", "echec")
        libelles = {"ok": "OK", "echec": "ÉCHEC", "passe": "PASSÉE"}
        lignes.append("Statut : %s" % libelles.get(statut, statut))
        lignes.append("")
        verifications = resultat.get("verifications") or []
        if verifications:
            lignes.append("Vérifications automatiques :")
            for verification in verifications:
                marque = "[OK]" if verification.get("ok") else "[ÉCHEC]"
                detail = verification.get("detail") or ""
                suffixe = " — %s" % detail if detail else ""
                lignes.append(
                    "- %s %s%s"
                    % (marque, verification.get("label", ""), suffixe)
                )
            lignes.append("")
        else:
            lignes.append("Aucune vérification automatique.")
            lignes.append("")
        questions = resultat.get("questions") or []
        if questions:
            lignes.append("Questions visuelles :")
            for question in questions:
                reponse = "o" if question.get("oui") else "n"
                lignes.append(
                    "- [%s] %s" % (reponse, question.get("question", ""))
                )
                commentaire = question.get("commentaire") or ""
                if commentaire:
                    lignes.append("  Commentaire : %s" % commentaire)
            lignes.append("")
        else:
            lignes.append("Aucune question visuelle.")
            lignes.append("")
    return "\n".join(lignes).rstrip("\n") + "\n"


def ecrire_rapport(chemin, resultats, date_texte=None):
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    texte = generer_rapport(resultats, date_texte=date_texte)
    chemin.write_text(texte, encoding="utf-8")
    return texte


def creer_raccourci_rapport(lien=REPORT_LINK_PATH, cible=REPORT_PATH):
    """Crée un lien symbolique vers le rapport, sans rien casser."""
    lien = Path(lien)
    cible = Path(cible)
    try:
        if lien.is_symlink():
            actuelle = Path(os.readlink(lien))
            if not actuelle.is_absolute():
                actuelle = lien.parent / actuelle
            if actuelle.resolve() == cible.resolve():
                return
            lien.unlink()
        elif lien.exists():
            print(
                "Avertissement : %s existe et n'est pas un lien symbolique. "
                "Le raccourci n'est pas créé." % lien
            )
            return
        os.symlink(cible, lien)
    except OSError as erreur:
        print(
            "Avertissement : impossible de créer le raccourci %s : %s"
            % (lien, erreur)
        )


def _charger_resultats():
    try:
        donnees = json.loads(REPORT_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(donnees, dict):
        return {}
    return {
        cle: valeur for cle, valeur in donnees.items()
        if isinstance(valeur, dict)
    }


def _sauver_resultats(resultats_par_id):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DATA_PATH.write_text(
        json.dumps(resultats_par_id, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    ordre = [etape["id"] for etape in ETAPES]
    resultats = [
        resultats_par_id[identifiant]
        for identifiant in ordre
        if identifiant in resultats_par_id
    ]
    for identifiant in resultats_par_id:
        if identifiant not in ordre:
            resultats.append(resultats_par_id[identifiant])
    ecrire_rapport(REPORT_PATH, resultats)
    creer_raccourci_rapport()


# ---------------------------------------------------------------------------
# Vérifications automatiques


def verif_h11(_ctx):
    state = lire_etat()
    conteneurs = conteneurs_deblauncher()
    return [
        _v(
            "state.json existe",
            STATE_PATH.is_file() and state is not None,
            str(STATE_PATH),
        ),
        _v(
            "liste d'applications vide",
            state is not None and len(_apps(state)) == 0,
            "%d application(s)" % len(_apps(state)) if state else "état illisible",
        ),
        _v(
            "aucun conteneur DebLauncher démarré",
            conteneurs is not None
            and not any(c["state"] == "running" for c in conteneurs),
            "podman indisponible" if conteneurs is None
            else ", ".join(
                "%s=%s" % (c["name"], c["state"]) for c in conteneurs
            ) or "aucun conteneur",
        ),
    ]


def verif_h31(_ctx):
    conteneurs = conteneurs_deblauncher()
    return [
        _v(
            "aucun conteneur DebLauncher en état running",
            conteneurs is not None
            and not any(c["state"] == "running" for c in conteneurs),
            "podman indisponible" if conteneurs is None
            else ", ".join(
                "%s=%s" % (c["name"], c["state"]) for c in conteneurs
            ) or "aucun conteneur",
        ),
    ]


def _verif_bibliotheques_audio():
    """Vérifie que libpulse0 et un paquet libasound2* sont installés."""
    ok_pulse, pulse = _version_paquet("deblauncher", "libpulse0")
    ok_asound, asound = _version_paquet("deblauncher", "libasound2t64")
    if ok_asound and not asound:
        ok_asound, asound = _version_paquet("deblauncher", "libasound2")
    etat_pulse = pulse if ok_pulse and pulse else (
        "absent" if ok_pulse else "requête impossible"
    )
    etat_asound = asound if ok_asound and asound else (
        "absent" if ok_asound else "requête impossible"
    )
    detail = "libpulse0=%s, libasound2*=%s" % (etat_pulse, etat_asound)
    return _v(
        "bibliothèques audio de base installées dans deblauncher",
        ok_pulse and bool(pulse) and ok_asound and bool(asound),
        detail,
    )


def verif_h41(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    entrees = entrees_paquet("dl-test-app")
    conteneurs = conteneurs_deblauncher()
    icone_ok, icone_detail = _icones(app)
    requete_ok, version = _version_paquet("deblauncher", "dl-test-app")
    requete_figlet_ok, figlet = _version_paquet("deblauncher", "figlet")
    return [
        _v(
            "conteneur deblauncher existe",
            conteneurs is not None
            and any(c["name"] == "deblauncher" for c in conteneurs),
            "podman indisponible" if conteneurs is None else "",
        ),
        _v(
            "application dl-test-app 1.0 installée dans deblauncher",
            app is not None
            and app.get("version") == "1.0"
            and app.get("container_name") == "deblauncher"
            and _statut_ok(app),
            "version=%s, statut=%s, conteneur=%s"
            % (
                app.get("version") if app else "absente",
                app.get("status") if app else "-",
                app.get("container_name") if app else "-",
            ),
        ),
        _v(
            "une entrée de menu",
            len(entrees) == 1,
            "%d entrée(s)" % len(entrees),
        ),
        _v(
            "TryExec exécutable",
            len(entrees) == 1 and _try_exec_executable(entrees[0]),
            entrees[0]["try_exec"] if len(entrees) == 1 else "",
        ),
        _v("icône présente", icone_ok, icone_detail),
        _v(
            "dpkg-query renvoie 1.0 dans deblauncher",
            requete_ok and version == "1.0",
            version or ("requête impossible" if not requete_ok else "absent"),
        ),
        _v(
            "figlet installé dans deblauncher",
            requete_figlet_ok and bool(figlet),
            figlet or ("requête impossible" if not requete_figlet_ok else "absent"),
        ),
        _verif_bibliotheques_audio(),
    ]


def verif_h42(_ctx):
    ligne = _derniere_ligne_lancement("dl-test-app")
    return [
        _v(
            "lancement.txt contient 1.0",
            ligne is not None and ligne.endswith("1.0"),
            "dernière ligne : %s" % (ligne or "aucune"),
        ),
    ]


def verif_h43(_ctx):
    state = lire_etat()
    entrees = entrees_paquet("dl-test-multi")
    noms = sorted(e["name"] for e in entrees)
    return [
        _v(
            "application dl-test-multi installée",
            _statut_ok(app_par_paquet(state, "dl-test-multi")),
        ),
        _v(
            "deux entrées de menu pour dl-test-multi",
            len(entrees) == 2,
            "%d entrée(s) : %s" % (len(entrees), ", ".join(noms) or "aucune"),
        ),
        _v(
            "aucune entrée NoDisplay créée",
            len(entrees) == 2 and not any(e["no_display"] for e in entrees),
        ),
        _v(
            "noms des entrées",
            noms == sorted(["DL Test Multi Un", "DL Test Multi Deux"]),
            ", ".join(noms),
        ),
    ]


def verif_h44(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-cache")
    entrees = entrees_paquet("dl-test-cache")
    return [
        _v("application dl-test-cache installée", _statut_ok(app)),
        _v(
            "aucune entrée de menu",
            len(entrees) == 0,
            "%d entrée(s)" % len(entrees),
        ),
    ]


def verif_h45(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-cli")
    entrees = entrees_paquet("dl-test-cli")
    return [
        _v("application dl-test-cli installée", _statut_ok(app)),
        _v(
            "aucune entrée de menu",
            len(entrees) == 0,
            "%d entrée(s)" % len(entrees),
        ),
    ]


def verif_h46(_ctx):
    state = lire_etat()
    conteneurs = conteneurs_deblauncher()
    requete_ok, version_conflit = _version_paquet(
        "deblauncher-2", "dl-test-conflit"
    )
    requete_app_ok, version_app = _version_paquet(
        "deblauncher", "dl-test-app"
    )
    app_conflit = app_par_paquet(state, "dl-test-conflit")
    app = app_par_paquet(state, "dl-test-app")
    return [
        _v(
            "conteneur deblauncher-2 existe",
            conteneurs is not None
            and any(c["name"] == "deblauncher-2" for c in conteneurs),
            "podman indisponible" if conteneurs is None else "",
        ),
        _v(
            "dl-test-conflit est dans deblauncher-2",
            requete_ok
            and version_conflit == "1.0"
            and app_conflit is not None
            and app_conflit.get("container_name") == "deblauncher-2",
            "dpkg=%s, état=%s"
            % (
                version_conflit or "absent",
                app_conflit.get("container_name") if app_conflit else "absent",
            ),
        ),
        _v(
            "dl-test-app est toujours dans deblauncher",
            requete_app_ok
            and version_app == "1.0"
            and app is not None
            and app.get("container_name") == "deblauncher",
            "dpkg=%s, état=%s"
            % (
                version_app or "absent",
                app.get("container_name") if app else "absent",
            ),
        ),
    ]


def verif_h47(_ctx):
    state = lire_etat()
    apps = _apps_paquet(state, "dl-test-app")
    app = apps[0] if apps else None
    entrees = entrees_paquet("dl-test-app")
    requete_ok, version = _version_paquet("deblauncher", "dl-test-app")
    return [
        _v(
            "version 2.0 dans state.json",
            len(apps) == 1 and app.get("version") == "2.0",
            "version=%s, occurrences=%d"
            % (app.get("version") if app else "absente", len(apps)),
        ),
        _v(
            "version 2.0 dans le conteneur",
            requete_ok and version == "2.0",
            version or ("requête impossible" if not requete_ok else "absent"),
        ),
        _v(
            "une seule entrée de menu, sans doublon",
            len(entrees) == 1,
            "%d entrée(s)" % len(entrees),
        ),
        _v(
            "entrée de menu valide",
            len(entrees) == 1
            and _try_exec_executable(entrees[0])
            and _exec_valide(entrees[0], "deblauncher", "dl-test-app"),
        ),
    ]


def verif_h48(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    entrees = entrees_paquet("dl-test-app")
    requete_ok, version = _version_paquet("deblauncher", "dl-test-app")
    return [
        _v(
            "version toujours 2.0 dans le conteneur",
            requete_ok and version == "2.0",
            version or ("requête impossible" if not requete_ok else "absent"),
        ),
        _v(
            "statut installed, sans réparation",
            _statut_ok(app),
            app.get("status") if app else "application absente",
        ),
        _v(
            "entrée de menu toujours valide",
            len(entrees) == 1
            and _try_exec_executable(entrees[0])
            and _exec_valide(entrees[0], "deblauncher", "dl-test-app"),
            "%d entrée(s)" % len(entrees),
        ),
        _v(
            "pending_operation vide",
            _pending_vide(state),
            str(state.get("pending_operation")) if state else "état illisible",
        ),
    ]


def verif_h49(_ctx):
    state = lire_etat()
    apps = _apps_paquet(state, "dl-test-app")
    app = apps[0] if apps else None
    requete_ok, version = _version_paquet("deblauncher", "dl-test-app")
    return [
        _v(
            "version toujours 2.0 dans le conteneur",
            requete_ok and version == "2.0",
            version or ("requête impossible" if not requete_ok else "absent"),
        ),
        _v(
            "version toujours 2.0 dans state.json",
            len(apps) == 1 and app.get("version") == "2.0",
            app.get("version") if app else "absente",
        ),
    ]


def verif_h410(ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    entree = next(
        (e for e in entrees_paquet("dl-test-app")), None
    )
    chemin_attendu = ctx.get("lanceur_ancien") or ""
    chemin_observe = entree["try_exec"] if entree else ""
    return [
        _v(
            "chemin d'origine revenu dans TryExec",
            bool(chemin_attendu)
            and chemin_observe == chemin_attendu
            and _try_exec_executable(entree) if entree else False,
            "attendu=%s, observé=%s"
            % (chemin_attendu or "?", chemin_observe or "?"),
        ),
        _v(
            "Exec contient de nouveau le chemin d'origine",
            entree is not None and chemin_attendu in (entree["exec"] or ""),
        ),
        _v(
            "statut installed",
            _statut_ok(app),
            app.get("status") if app else "application absente",
        ),
    ]


def verif_h411(_ctx):
    state = lire_etat()
    entrees = entrees_paquet("dl-test-multi")
    requete_ok, version = _version_paquet("deblauncher", "dl-test-multi")
    dossier = Path.home() / ".config" / "dl-test-multi"
    icones = sorted(
        str(chemin) for chemin in ICONS_DIR.glob("dl-test-multi*")
    ) if ICONS_DIR.is_dir() else []
    return [
        _v(
            "application retirée de state.json",
            app_par_paquet(state, "dl-test-multi") is None,
        ),
        _v(
            "plus d'entrée de menu dl-test-multi",
            len(entrees) == 0,
            "%d entrée(s)" % len(entrees),
        ),
        _v(
            "aucune icône dl-test-multi restante",
            len(icones) == 0,
            ", ".join(icones) or "aucune",
        ),
        _v(
            "paquet absent du conteneur",
            requete_ok and version == "",
            version or ("requête impossible" if not requete_ok else "absent"),
        ),
        _v("dossier ~/.config/dl-test-multi toujours là", dossier.is_dir()),
        _v(
            "opération terminée dans state.json",
            _pending_vide(state),
            str(state.get("pending_operation")) if state else "état illisible",
        ),
    ]


def verif_h412(_ctx):
    state = lire_etat()
    resultats = []
    for paquet in ("dl-test-app", "dl-test-conflit"):
        apps = _apps_paquet(state, paquet)
        app = apps[0] if apps else None
        resultats.append(_v(
            "%s présent une seule fois" % paquet,
            len(apps) == 1,
            "%d occurrence(s)" % len(apps),
        ))
        resultats.append(_v(
            "%s est needs_repair, raison recovered" % paquet,
            app is not None
            and app.get("status") == "needs_repair"
            and app.get("repair_reason") == "recovered",
            "statut=%s, raison=%s"
            % (
                app.get("status") if app else "absent",
                app.get("repair_reason") if app else "-",
            ),
        ))
    containers = state.get("containers") if isinstance(state, dict) else None
    noms = {
        item.get("name")
        for item in (containers or [])
        if isinstance(item, dict)
    }
    resultats.append(_v(
        "conteneurs deblauncher et deblauncher-2 suivis",
        state is not None
        and "deblauncher" in noms
        and "deblauncher-2" in noms,
        ", ".join(sorted(str(nom) for nom in noms)) or "aucun",
    ))
    for paquet in ("dl-test-cache", "dl-test-cli"):
        resultats.append(_v(
            "%s absente de state.json" % paquet,
            app_par_paquet(state, paquet) is None,
        ))
    return resultats


def verif_h413_reinstalle(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    entrees = entrees_paquet("dl-test-app")
    icone_ok, icone_detail = _icones(app)
    return [
        _v(
            "application dl-test-app 2.0 installée",
            app is not None
            and app.get("version") == "2.0"
            and _statut_ok(app),
            "version=%s, statut=%s"
            % (
                app.get("version") if app else "absente",
                app.get("status") if app else "-",
            ),
        ),
        _v(
            "entrée de menu valide",
            len(entrees) == 1
            and _try_exec_executable(entrees[0])
            and _exec_valide(entrees[0], "deblauncher", "dl-test-app"),
            "%d entrée(s)" % len(entrees),
        ),
        _v("icône présente", icone_ok, icone_detail),
    ]


def verif_h414(_ctx):
    state = lire_etat()
    conteneurs = conteneurs_deblauncher()
    dossier = Path.home() / ".config" / "dl-test-app"
    dossier_variante = Path.home() / ".config" / "dl-test-app-desktop"
    requete_figlet_ok, figlet = _version_paquet("deblauncher", "figlet")
    requete_xterm_ok, xterm = _version_paquet("deblauncher", "xterm")
    return [
        _v(
            "application retirée de state.json",
            app_par_paquet(state, "dl-test-app") is None,
        ),
        _v("dossier de données supprimé", not dossier.exists(), str(dossier)),
        _v(
            "dossier de données variante supprimé",
            not dossier_variante.exists(),
            str(dossier_variante),
        ),
        _v(
            "conteneur deblauncher toujours là",
            conteneurs is not None
            and any(c["name"] == "deblauncher" for c in conteneurs),
            "podman indisponible" if conteneurs is None else "",
        ),
        _v(
            "figlet retiré de deblauncher",
            requete_figlet_ok and figlet == "",
            figlet or ("requête impossible" if not requete_figlet_ok else "absent"),
        ),
        _v(
            "xterm toujours présent dans deblauncher, utilisé par dl-test-cache",
            requete_xterm_ok and bool(xterm),
            xterm or ("requête impossible" if not requete_xterm_ok else "absent"),
        ),
    ]


def verif_h415(_ctx):
    conteneurs = conteneurs_deblauncher()
    state = lire_etat()
    dans_etat = any(
        isinstance(item, dict) and item.get("name") == "deblauncher-2"
        for item in (state.get("containers") or [])
    ) if state else False
    return [
        _v(
            "conteneur deblauncher-2 supprimé",
            conteneurs is not None
            and not any(c["name"] == "deblauncher-2" for c in conteneurs)
            and not dans_etat,
            "podman indisponible" if conteneurs is None else "",
        ),
    ]


def verif_h416(_ctx):
    state = lire_etat()
    apps = _apps_paquet(state, "dl-test-app")
    app = apps[0] if apps else None
    entrees = entrees_paquet("dl-test-app")
    requete_ok, version = _version_paquet("deblauncher", "dl-test-app")
    entree_valide = (
        len(entrees) == 1
        and _try_exec_executable(entrees[0])
        and _exec_valide(entrees[0], "deblauncher", "dl-test-app")
    )
    if app is not None:
        coherent = (
            _statut_ok(app)
            and requete_ok
            and version != ""
            and entree_valide
        )
        detail = (
            "app présente : statut=%s, paquet=%s, entrées=%d"
            % (
                app.get("status"),
                version if requete_ok else "requête impossible",
                len(entrees),
            )
        )
    else:
        coherent = requete_ok and version == "" and len(entrees) == 0
        detail = (
            "app absente : paquet=%s, entrées=%d"
            % (
                (version if requete_ok else "requête impossible")
                or "absent",
                len(entrees),
            )
        )
    return [
        _v(
            "pending_operation vide après relancement",
            _pending_vide(state),
            str(state.get("pending_operation")) if state else "état illisible",
        ),
        _v(
            "pas de doublon de dl-test-app",
            len(apps) <= 1,
            "%d occurrence(s)" % len(apps),
        ),
        _v(
            "pas d'entrée de menu en double",
            len(entrees) <= 1,
            "%d entrée(s)" % len(entrees),
        ),
        _v("état cohérent", coherent, detail),
    ]


def verif_h417(_ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    entrees = entrees_paquet("dl-test-app")
    return [
        _v(
            "application dl-test-app installée",
            _statut_ok(app),
            "statut=%s" % (app.get("status") if app else "absente"),
        ),
        _v(
            "une entrée de menu valide",
            len(entrees) == 1
            and _try_exec_executable(entrees[0])
            and _exec_valide(entrees[0], "deblauncher", "dl-test-app"),
            "%d entrée(s)" % len(entrees),
        ),
        _v(
            "pending_operation vide",
            _pending_vide(state),
            str(state.get("pending_operation")) if state else "état illisible",
        ),
    ]


def verif_h51(_ctx):
    state = lire_etat()
    settings = state.get("settings") if isinstance(state, dict) else None
    valeur = settings.get("container_idle_stop_seconds") if isinstance(
        settings, dict
    ) else None
    return [
        _v(
            "settings.container_idle_stop_seconds vaut 30",
            valeur == 30,
            "valeur=%s" % valeur,
        ),
    ]


def verif_h52(_ctx):
    conteneurs = conteneurs_deblauncher()
    etat = _etat_conteneur("deblauncher", conteneurs)
    refs = _refs_lancement("deblauncher")
    return [
        _v(
            "conteneur deblauncher en état running",
            etat == "running",
            "podman indisponible" if conteneurs is None else "état=%s" % etat,
        ),
        _v(
            "au moins une référence de lancement",
            len(refs) >= 1,
            "%d référence(s)" % len(refs),
        ),
    ]


def _minuterie_pour(conteneur_unites, conteneur):
    prefixe = "deblauncher-idle-%s--" % conteneur
    return any(unite.startswith(prefixe) for unite in conteneur_unites)


def verif_h53(_ctx):
    print("Compte à rebours de 60 s, vérification toutes les 5 s...")
    sys.stdout.flush()
    minuterie_vue = False
    etat_final = None
    arret = False
    podman_ok = True
    for index in range(13):
        unites = _minuteries()
        if unites is not None and _minuterie_pour(unites, "deblauncher"):
            minuterie_vue = True
        conteneurs = conteneurs_deblauncher()
        if conteneurs is None:
            podman_ok = False
            etat_final = None
        else:
            etat_final = _etat_conteneur("deblauncher", conteneurs)
            if etat_final in ("exited", "stopped", "created"):
                arret = True
                break
        restant = 60 - index * 5
        print("  %d s restantes — minuterie=%s, conteneur=%s"
              % (restant, "oui" if minuterie_vue else "non", etat_final))
        sys.stdout.flush()
        if index < 12:
            time.sleep(5)
    return [
        _v(
            "une minuterie deblauncher-idle-deblauncher--* apparaît",
            minuterie_vue,
            "",
        ),
        _v(
            "le conteneur deblauncher est arrêté",
            arret,
            "podman indisponible" if not podman_ok
            else "état=%s" % etat_final,
        ),
    ]


def verif_h54(_ctx):
    unites = _minuteries()
    if unites is not None and _minuterie_pour(unites, "deblauncher"):
        print("Attente de l'annulation de la minuterie (5 s max)...")
        sys.stdout.flush()
        for _ in range(10):
            time.sleep(0.5)
            unites = _minuteries()
            if unites is None or not _minuterie_pour(unites, "deblauncher"):
                break
    pas_de_minuterie = (
        unites is not None and not _minuterie_pour(unites, "deblauncher")
    )
    print("Attente de 40 s pour vérifier que le conteneur reste démarré...")
    sys.stdout.flush()
    demarre = True
    etat = None
    for index in range(8):
        time.sleep(5)
        conteneurs = conteneurs_deblauncher()
        etat = _etat_conteneur("deblauncher", conteneurs)
        if etat != "running":
            demarre = False
            break
        print("  %d s écoulées — conteneur=%s" % ((index + 1) * 5, etat))
        sys.stdout.flush()
    print("Vous pouvez fermer la fenêtre xterm.")
    return [
        _v(
            "la minuterie a disparu",
            pas_de_minuterie,
            "systemctl indisponible" if unites is None
            else ", ".join(
                u for u in unites
                if _minuterie_pour([u], "deblauncher")
            ) or "aucune",
        ),
        _v(
            "le conteneur tourne toujours 40 s après",
            demarre and etat == "running",
            "état=%s" % etat,
        ),
    ]


def verif_h55(ctx):
    if ctx.get("verrou_pris"):
        return [_v("le verrou du conteneur est pris", True, "")]
    return [
        _v(
            "le verrou du conteneur est pris",
            False,
            ctx.get("verrou_erreur", "verrou indisponible"),
        )
    ]


def verif_h56(_ctx):
    conteneurs = conteneurs_deblauncher()
    unites = _minuteries()
    return [
        _v(
            "aucun conteneur DebLauncher en état running",
            conteneurs is not None
            and not any(c["state"] == "running" for c in conteneurs),
            "podman indisponible" if conteneurs is None
            else ", ".join(
                "%s=%s" % (c["name"], c["state"]) for c in conteneurs
            ) or "aucun conteneur",
        ),
        _v(
            "aucune minuterie restante",
            unites is not None and len(unites) == 0,
            "systemctl indisponible" if unites is None
            else ", ".join(unites) or "aucune",
        ),
    ]


def verif_h57(_ctx):
    state = lire_etat()
    chemins = []
    for app in _apps(state):
        for chemin in (app.get("desktop_entry_paths") or []):
            if isinstance(chemin, str):
                chemins.append(chemin)
    presentes = [p for p in chemins if os.path.isfile(p)]
    executables = []
    for chemin in presentes:
        try:
            cles = _cles_desktop(
                Path(chemin).read_text(encoding="utf-8", errors="replace")
            )
        except OSError:
            continue
        try_exec = cles.get("TryExec", "")
        if try_exec and os.path.isfile(try_exec) and os.access(
            try_exec, os.X_OK
        ):
            executables.append(chemin)
    return [
        _v(
            "entrées de menu toujours présentes",
            len(chemins) > 0 and len(presentes) == len(chemins),
            "%d présente(s) sur %d" % (len(presentes), len(chemins)),
        ),
        _v(
            "TryExec toujours exécutable",
            len(presentes) > 0 and len(executables) == len(presentes),
            "%d exécutable(s) sur %d" % (len(executables), len(presentes)),
        ),
    ]


def verif_h418(_ctx):
    conteneurs = conteneurs_deblauncher()
    fichiers_desktop = sorted(APPLICATIONS_DIR.glob(DESKTOP_PATTERN))
    icones = _icones_restantes()
    unites = _minuteries()
    return [
        _v(
            "aucun conteneur étiqueté DebLauncher",
            conteneurs is not None and len(conteneurs) == 0,
            "podman indisponible" if conteneurs is None
            else ", ".join(
                "%s=%s" % (c["name"], c["state"]) for c in conteneurs
            ) or "aucun",
        ),
        _v(
            "aucune entrée io.github.kekeamd.DebLauncher.*.desktop",
            len(fichiers_desktop) == 0,
            ", ".join(p.name for p in fichiers_desktop),
        ),
        _v(
            "aucune icône de DebLauncher",
            len(icones) == 0,
            ", ".join(icones),
        ),
        _v(
            "aucune minuterie",
            unites is not None and len(unites) == 0,
            "systemctl indisponible" if unites is None
            else ", ".join(unites) or "aucune",
        ),
    ]


# ---------------------------------------------------------------------------
# Actions faites par l'outil


def action_h410(ctx):
    state = lire_etat()
    app = app_par_paquet(state, "dl-test-app")
    chemins = list((app or {}).get("desktop_entry_paths") or [])
    entree = next((e for e in entrees_paquet("dl-test-app")), None)
    chemin = entree["path"] if entree else (chemins[0] if chemins else None)
    if not chemin or not os.path.isfile(chemin):
        print("Entrée de menu introuvable : impossible de modifier le lanceur.")
        return
    ancien = entree["try_exec"]
    if not ancien:
        print("TryExec absent : impossible de modifier le lanceur.")
        return
    sauvegarder_lanceur(chemin)
    texte = Path(chemin).read_bytes().decode("utf-8")
    nouveau_texte = reecrire_lanceur(texte, ancien, ANCIEN_CHEMIN_LANCEUR)
    Path(chemin).write_bytes(nouveau_texte.encode("utf-8"))
    ctx["lanceur_ancien"] = ancien
    ctx["lanceur_chemin"] = chemin
    print("Entrée de menu sauvegardée et chemin remplacé par %s."
          % ANCIEN_CHEMIN_LANCEUR)
    _attendre_entree(
        "Relancez DebLauncher, utilisez l'action pour régénérer le lanceur "
        "de « DL Test App », puis appuyez sur Entrée."
    )


def apres_h410(_ctx, reponses):
    if reponses and not reponses[0].get("oui"):
        try:
            chemin = restaurer_lanceur()
            print("Fichier de lanceur restauré : %s" % chemin)
        except (OSError, ValueError) as erreur:
            print("Restauration impossible du lanceur : %s" % erreur)


def action_h412(_ctx):
    if _flatpak_en_cours():
        print(
            "DebLauncher est encore ouvert : state.json n'a pas été déplacé. "
            "Fermez complètement DebLauncher, puis relancez cette étape avec "
            "« --depuis H4.12 »."
        )
        return
    deplaces = 0
    for source, destination in (
        (STATE_PATH, STATE_BACKUP_PATH),
        (STATE_BAK_PATH, STATE_BAK_BACKUP_PATH),
    ):
        if not source.is_file():
            continue
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(destination))
        print("%s déplacé vers %s" % (source.name, destination))
        deplaces += 1
    if deplaces == 0:
        print("state.json et sa copie .bak sont déjà absents : rien à déplacer.")
    _attendre_entree(
        "Relancez DebLauncher, choisissez « Adopter » pour les deux "
        "conteneurs deblauncher et deblauncher-2, puis appuyez sur Entrée."
    )


def action_avant_h414(_ctx):
    dossier = Path.home() / ".config" / "dl-test-app-desktop"
    try:
        dossier.mkdir(parents=True, exist_ok=True)
    except OSError as erreur:
        print("Création impossible de %s : %s" % (dossier, erreur))


def action_h416(_ctx):
    resultat = _commande(["flatpak", "kill", APP_ID], timeout=30)
    if resultat is None:
        print("Impossible de lancer « flatpak kill ».")
    elif resultat.returncode == 0:
        print("DebLauncher arrêté par flatpak kill.")
    else:
        detail = (resultat.stderr or resultat.stdout or "").strip()
        print(
            "flatpak kill a échoué (code %s)%s"
            % (resultat.returncode, " : " + detail if detail else "")
        )
    _attendre_entree(
        "Relancez DebLauncher, attendez la fin de la reprise, "
        "puis appuyez sur Entrée."
    )


def action_avant_h417(_ctx):
    state = lire_etat()
    print("Action à faire : %s" % instruction_h417(state))
    print(
        "Pendant l'opération, essayez de fermer la fenêtre de DebLauncher, "
        "puis attendez la fin de l'opération."
    )


def action_avant_h52(_ctx):
    if _confirmer("Arrêter le conteneur deblauncher maintenant pour le test"):
        resultat = _commande(["podman", "stop", "deblauncher"], timeout=90)
        if resultat is None:
            print("Impossible de lancer podman stop.")
        elif resultat.returncode == 0:
            print("Conteneur deblauncher arrêté.")
        else:
            detail = (resultat.stderr or resultat.stdout or "").strip()
            print(
                "podman stop a échoué (code %s)%s"
                % (resultat.returncode, " : " + detail if detail else "")
            )
    else:
        print("Le conteneur n'a pas été arrêté par l'outil.")


def prendre_verrou(chemin=None, delai=10.0):
    """Prend le verrou du conteneur, en réessayant pendant delai secondes."""
    if chemin is None:
        chemin = LOCKS_DIR / "container-deblauncher.lock"
    chemin = Path(chemin)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(chemin), os.O_RDWR | os.O_CREAT, 0o600)
    fin = time.monotonic() + max(0.0, delai)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except OSError as erreur:
            if erreur.errno not in (errno.EACCES, errno.EAGAIN):
                os.close(fd)
                raise
            reste = fin - time.monotonic()
            if reste <= 0:
                os.close(fd)
                return None
            time.sleep(min(0.25, reste))


def liberer_verrou(ctx):
    """Libère le verrou gardé dans ctx et ferme son descripteur."""
    fd = ctx.get("verrou_fd")
    if fd is None:
        return False
    ctx["verrou_fd"] = None
    with contextlib.suppress(OSError):
        fcntl.flock(fd, fcntl.LOCK_UN)
    with contextlib.suppress(OSError):
        os.close(fd)
    ctx["verrou_libere"] = True
    return True


def entree_h55(ctx):
    ctx["verrou_pris"] = False
    ctx["verrou_libere"] = False
    ctx.pop("verrou_fd", None)
    ctx.pop("verrou_erreur", None)
    try:
        fd = prendre_verrou()
        if fd is None:
            ctx["verrou_erreur"] = (
                "Verrou indisponible : une opération DebLauncher est peut-être "
                "en cours. Choisissez « q », attendez la fin de l'opération, "
                "puis relancez avec « --depuis H5.5 »."
            )
            print(ctx["verrou_erreur"])
            sys.stdout.flush()
            return
        ctx["verrou_fd"] = fd
        ctx["verrou_pris"] = True
        print(
            "Verrou pris pour 25 s. Lancez maintenant « DL Test App » depuis "
            "le menu (dans les 10 secondes)."
        )
        sys.stdout.flush()
        fin = time.monotonic() + 25
        while True:
            restant = fin - time.monotonic()
            if restant <= 0:
                break
            print("Verrou encore tenu : %d s" % int(restant + 0.999))
            sys.stdout.flush()
            time.sleep(min(5.0, restant))
        liberer_verrou(ctx)
        print(
            "Verrou libéré : la fenêtre doit s'ouvrir dans les secondes qui "
            "viennent."
        )
        sys.stdout.flush()
        time.sleep(8)
    finally:
        liberer_verrou(ctx)


def apres_h55(ctx, _reponses):
    if liberer_verrou(ctx):
        print("Verrou libéré (filet de sécurité).")


# ---------------------------------------------------------------------------
# Définition des étapes


def _etape(identifiant, titre, faire, auto=None, questions=(),
           notes=(), notes_apres=(), avant=None, entree=None, apres=None):
    return {
        "id": identifiant,
        "titre": titre,
        "faire": faire,
        "auto": auto,
        "questions": list(questions),
        "notes": list(notes),
        "notes_apres": list(notes_apres),
        "avant": avant,
        "entree": entree,
        "apres": apres,
    }


def _chemin_deb(cle):
    return str(DEBS_DIR / FICHIERS_DEB[cle])


ETAPES = [
    _etape(
        "H1.1",
        "Premier lancement",
        "Lancez DebLauncher depuis le menu du bureau.",
        auto=verif_h11,
        questions=[
            "La fenêtre principale s'ouvre-t-elle sans message d'erreur ?",
            "La page « aucune application » est-elle affichée ?",
        ],
        notes=[
            "Le cas « lien active cassé » n'est pas testé ici (Flatpak "
            "lui-même en dépend) ; il est couvert par les tests automatiques.",
        ],
    ),
    _etape(
        "H3.1",
        "Aucun conteneur au démarrage",
        "Lancez DebLauncher s'il n'est pas déjà ouvert.",
        auto=verif_h31,
        notes=[
            "L'écran des prérequis manquants est déjà vérifié par H7 "
            "(aide_test_interface.py) ; masquer Distrobox sur un système "
            "immuable n'est pas fait ici.",
        ],
    ),
    _etape(
        "H4.1",
        "Installer une première application",
        "1. Cliquez sur « Installer un .deb… ».\n"
        "2. Choisissez %s\n"
        "3. Acceptez la création du conteneur deblauncher, puis le plan "
        "d'installation (xterm et figlet doivent apparaître dans les "
        "dépendances)."
        % _chemin_deb("app1"),
        auto=verif_h41,
        questions=[
            "Le plan affichait-il xterm et figlet ?",
            "L'application DL Test App apparaît-elle dans la liste ?",
        ],
    ),
    _etape(
        "H4.2",
        "Lancement depuis le menu",
        "1. Lancez « DL Test App » depuis le menu du bureau "
        "(si elle n'apparaît pas : kbuildsycoca6).\n"
        "2. Fermez la fenêtre xterm.",
        auto=verif_h42,
        questions=[
            "L'icône est-elle visible dans le menu ?",
            "Une fenêtre « DL Test App 1.0 » s'est-elle ouverte ?",
        ],
    ),
    _etape(
        "H4.3",
        "Plusieurs entrées",
        "1. Installez %s\n"
        "2. Lancez « DL Test Multi Un », puis « DL Test Multi Deux » "
        "depuis le menu, et fermez chaque fenêtre."
        % _chemin_deb("multi"),
        auto=verif_h43,
        questions=[
            "Voyez-vous « DL Test Multi Un » et « DL Test Multi Deux » "
            "dans le menu ?",
            "Chacune ouvre-t-elle la bonne fenêtre ?",
        ],
    ),
    _etape(
        "H4.4",
        "Entrée cachée seulement",
        "Installez %s" % _chemin_deb("cache"),
        auto=verif_h44,
        questions=[
            "DebLauncher a-t-il affiché l'avertissement « ce paquet n'a pas "
            "d'entrée de menu visible » ?",
        ],
    ),
    _etape(
        "H4.5",
        "Paquet sans entrée de menu",
        "1. Installez %s\n"
        "2. Acceptez l'installation d'un paquet sans entrée de menu."
        % _chemin_deb("cli"),
        auto=verif_h45,
        questions=[
            "DebLauncher a-t-il demandé de confirmer l'installation d'un "
            "paquet sans entrée de menu ?",
        ],
    ),
    _etape(
        "H4.6",
        "Conflit vers un deuxième conteneur",
        "1. Installez %s\n"
        "2. Acceptez le nouveau conteneur proposé à cause du conflit."
        % _chemin_deb("conflit"),
        auto=verif_h46,
        questions=[
            "DebLauncher a-t-il proposé un nouveau conteneur à cause du "
            "conflit ?",
        ],
    ),
    _etape(
        "H4.7",
        "Mise à jour",
        "1. Sur la ligne « DL Test App », cliquez sur « Mettre à jour ».\n"
        "2. Choisissez %s\n"
        "3. Acceptez le plan.\n"
        "4. Lancez ensuite « DL Test App » depuis le menu, vérifiez le "
        "titre, puis fermez la fenêtre."
        % _chemin_deb("app2"),
        auto=verif_h47,
        questions=[
            "En lançant depuis le menu, le titre affiche-t-il 2.0 ?",
        ],
    ),
    _etape(
        "H4.8",
        "Mise à jour qui échoue",
        "Mettez à jour « DL Test App » avec %s"
        % _chemin_deb("app3casse"),
        auto=verif_h48,
        questions=[
            "Un message d'erreur clair s'est-il affiché ?",
            "L'application se lance-t-elle toujours ?",
        ],
    ),
    _etape(
        "H4.9",
        "Même version et version plus ancienne refusées",
        "1. Mettez à jour « DL Test App » avec %s (même version).\n"
        "2. Essayez ensuite avec %s (version plus ancienne)."
        % (_chemin_deb("app2"), _chemin_deb("app09")),
        auto=verif_h49,
        questions=[
            "La 2.0 (même version) a-t-elle été refusée avec un message ?",
            "La 0.9 a-t-elle été refusée avec un message ?",
        ],
    ),
    _etape(
        "H4.10",
        "Lanceur déplacé",
        "1. Fermez DebLauncher.\n"
        "2. Appuyez sur Entrée : l'outil sauvegarde l'entrée de menu et "
        "remplace le chemin de deblauncher-run par %s\n"
        "3. Relancez DebLauncher.\n"
        "4. « DL Test App » doit être marquée « à réparer » : utilisez "
        "l'action pour régénérer le lanceur." % ANCIEN_CHEMIN_LANCEUR,
        auto=verif_h410,
        questions=[
            "« DL Test App » est-elle marquée « à réparer » avec une action "
            "pour régénérer le lanceur, et l'avez-vous utilisée ?",
        ],
        entree=action_h410,
        apres=apres_h410,
    ),
    _etape(
        "H4.11",
        "Désinstaller en gardant les données",
        "Désinstallez « DL Test Multi » sans cocher de dossier de données.",
        auto=verif_h411,
    ),
    _etape(
        "H4.12",
        "Conteneurs orphelins",
        "1. Fermez DebLauncher.\n"
        "2. Appuyez sur Entrée : l'outil déplace state.json et sa copie "
        "state.json.bak vers %s\n"
        "3. Relancez DebLauncher et choisissez « Adopter » pour les deux "
        "conteneurs deblauncher et deblauncher-2." % STATE_BACKUP_PATH,
        auto=verif_h412,
        questions=[
            "La fenêtre des conteneurs orphelins montrait-elle les deux "
            "conteneurs ?",
        ],
        notes=[
            "dl-test-cache et dl-test-cli n'ont pas d'entrée de menu : "
            "l'adoption ne peut pas les retrouver. C'est une limite connue "
            "(voir ROADMAP, Reprise d'un état perdu).",
        ],
        entree=action_h412,
    ),
    _etape(
        "H4.13",
        "Réinstaller une application récupérée",
        "1. Sur la ligne « DL Test App » (marquée à réparer), cliquez sur "
        "« Réinstaller ».\n"
        "2. Choisissez %s\n"
        "3. Acceptez." % _chemin_deb("app2"),
        auto=verif_h413_reinstalle,
        questions=[
            "Le plan proposé était-il bien une réinstallation de la même "
            "version ?",
        ],
    ),
    _etape(
        "H4.14",
        "Désinstaller avec les données",
        "Désinstallez « DL Test App » en cochant "
        "~/.config/dl-test-app et ~/.config/dl-test-app-desktop dans "
        "« Données de l'application ».\n"
        "Dans la fenêtre de désinstallation, regardez la liste des paquets "
        "qui seront retirés avant de confirmer.",
        auto=verif_h414,
        questions=[
            "Le dossier ~/.config/dl-test-app-desktop apparaissait-il dans "
            "« Données de l'application », et l'avez-vous coché ?",
            "La liste des paquets retirés montrait-elle dl-test-app et "
            "figlet, mais pas xterm ?",
            "En bas de la fenêtre, l'avertissement était-il présent, et "
            "\"Emplacements à vérifier\" s'ouvrait-il en listant les 6 "
            "emplacements ?",
        ],
        avant=action_avant_h414,
    ),
    _etape(
        "H4.15",
        "Dernière application d'un conteneur",
        "Désinstallez « DL Test Conflit ».",
        auto=verif_h415,
    ),
    _etape(
        "H4.16",
        "Interruption pendant une installation",
        "1. Cliquez sur « Installer un .deb… » et choisissez %s\n"
        "2. Quand le plan d'installation s'affiche, cliquez sur le bouton "
        "qui confirme l'installation, puis appuyez tout de suite sur Entrée "
        "ici : l'outil coupe DebLauncher.\n"
        "3. Relancez DebLauncher et attendez la fin de la reprise."
        % _chemin_deb("app1"),
        auto=verif_h416,
        questions=[
            "DebLauncher a-t-il signalé la reprise de l'opération "
            "interrompue ?",
        ],
        notes_apres=[
            "Si l'installation s'est terminée avant la coupure, l'essai ne "
            "prouve rien : recommencez l'étape (désinstallez DL Test App "
            "d'abord).",
        ],
        entree=action_h416,
    ),
    _etape(
        "H4.17",
        "Fermeture pendant une opération",
        "Lancez l'opération indiquée ci-dessus, essayez de fermer la "
        "fenêtre pendant qu'elle tourne, puis attendez la fin de "
        "l'opération.",
        auto=verif_h417,
        questions=[
            "La fermeture a-t-elle été refusée tant que l'opération "
            "n'était pas finie ?",
        ],
        avant=action_avant_h417,
    ),
    _etape(
        "H5.1",
        "Délai court",
        "Dans les Préférences, réglez le délai d'arrêt à 30 s (le minimum).",
        auto=verif_h51,
    ),
    _etape(
        "H5.2",
        "Démarrage par le menu",
        "Lancez « DL Test App » depuis le menu du bureau, puis laissez la "
        "fenêtre xterm ouverte.",
        auto=verif_h52,
        questions=[
            "La fenêtre s'est-elle ouverte (le premier démarrage peut "
            "prendre un peu de temps) ?",
        ],
        avant=action_avant_h52,
    ),
    _etape(
        "H5.3",
        "Arrêt après fermeture",
        "Fermez la fenêtre xterm, puis appuyez sur Entrée tout de suite. "
        "L'outil affiche un compte à rebours de 60 s.",
        auto=verif_h53,
    ),
    _etape(
        "H5.4",
        "Relance avant le délai",
        "1. Dans DebLauncher, lancez « DL Test App » depuis le menu du "
        "bureau, attendez l'ouverture de la fenêtre xterm, puis fermez "
        "cette fenêtre. Le délai d'arrêt de 30 s commence.\n"
        "2. Avant la fin des 30 s, relancez « DL Test App » depuis le "
        "menu du bureau. Laissez la nouvelle fenêtre xterm ouverte.\n"
        "3. Revenez dans ce terminal et appuyez sur Entrée tout de suite "
        "après la relance. L'outil vérifie que la minuterie est annulée, "
        "puis attend 40 s en vérifiant que le conteneur reste démarré.\n"
        "4. Pendant ces 40 s, ne fermez pas la fenêtre xterm. À la fin de "
        "l'attente, l'outil affiche « Vous pouvez fermer la fenêtre "
        "xterm. » : fermez-la à ce moment.",
        auto=verif_h54,
        notes=[
            "Les 30 s sont comptées à partir de la fermeture de la première "
            "fenêtre xterm. Si le conteneur s'est arrêté avant la relance, "
            "l'étape échoue : relancez l'outil avec « --depuis H5.4 » pour "
            "la refaire.",
        ],
    ),
    _etape(
        "H5.5",
        "Verrou occupé",
        "1. Fermez la fenêtre de DL Test App si elle est ouverte, et "
        "préparez le menu du bureau.\n"
        "2. Appuyez sur Entrée : l'outil prend le verrou du conteneur "
        "pendant 25 s.\n"
        "3. Dès que l'outil affiche « Verrou pris », lancez « DL Test App » "
        "depuis le menu.\n"
        "4. La fenêtre ne doit PAS s'ouvrir avant « Verrou libéré ».",
        auto=verif_h55,
        questions=[
            "Une notification indiquant que l'application démarrera ensuite "
            "est-elle apparue pendant l'attente ?",
            "La fenêtre est-elle restée fermée jusqu'à « Verrou libéré » ?",
            "S'est-elle ouverte après « Verrou libéré », sans message "
            "d'erreur ?",
        ],
        entree=entree_h55,
        apres=apres_h55,
    ),
    _etape(
        "H5.6",
        "Déconnexion",
        "Fermez la session puis reconnectez-vous. Relancez ensuite l'outil "
        "avec --depuis H5.6.",
        auto=verif_h56,
    ),
    _etape(
        "H5.7",
        "Mise à jour de DebLauncher",
        "Recompilez et réinstallez le Flatpak avec la commande de "
        "HOWTOCOMPILE.md, sans --delete-data.\n"
        "Commande : dbus-run-session -- sh -c "
        "'DBUS_SYSTEM_BUS_ADDRESS=\"$DBUS_SESSION_BUS_ADDRESS\" "
        "flatpak-builder --user --install --force-clean --disable-rofiles-fuse "
        "builddir io.github.kekeamd.DebLauncher.yml'\n"
        "Puis lancez « DL Test App » depuis le menu.",
        auto=verif_h57,
        questions=[
            "« DL Test App » se lance-t-elle toujours depuis le menu ?",
        ],
        notes=[
            "Si DebLauncher a été installé avec un fichier .flatpak (autre PC), "
            "ne recompilez pas : réinstallez le même fichier, sans "
            "--delete-data, avec : flatpak install --user --reinstall "
            "DebLauncher.flatpak",
        ],
    ),
    _etape(
        "H4.18",
        "Supprimer tout",
        "Dans DebLauncher : menu → « Supprimer DebLauncher et tout ce qu'il "
        "a créé… », cochez les dossiers de données proposés, puis confirmez.",
        auto=verif_h418,
    ),
]

ETAPES_PAR_ID = {etape["id"]: etape for etape in ETAPES}


# ---------------------------------------------------------------------------
# Commandes


def command_liste(_args):
    for index, etape in enumerate(ETAPES, 1):
        print("%2d. %s — %s" % (index, etape["id"], etape["titre"]))
    return 0


def command_etat(_args):
    print("Conteneurs DebLauncher :")
    conteneurs = conteneurs_deblauncher()
    if conteneurs is None:
        print("  (podman indisponible)")
    elif not conteneurs:
        print("  (aucun)")
    else:
        for conteneur in conteneurs:
            print("  - %s : %s" % (conteneur["name"], conteneur["state"]))

    state = lire_etat()
    print("Applications dans state.json :")
    if state is None:
        print("  (state.json absent ou illisible)")
    elif not _apps(state):
        print("  (aucune)")
    else:
        for app in _apps(state):
            print(
                "  - %s %s | statut=%s | réparation=%s | conteneur=%s | "
                "entrées=%d | icônes=%d"
                % (
                    app.get("package_name") or app.get("id"),
                    app.get("version", "?"),
                    app.get("status", "?"),
                    app.get("repair_reason") or "-",
                    app.get("container_name", "?"),
                    len(app.get("desktop_entry_paths") or []),
                    len(app.get("icon_paths") or []),
                )
            )
        pending = state.get("pending_operation")
        settings = state.get("settings")
        if pending:
            print("Opération en attente : %s" % pending)
        if isinstance(settings, dict):
            print(
                "Délai d'arrêt : %s s"
                % settings.get("container_idle_stop_seconds", "?")
            )

    print("Entrées de menu DebLauncher :")
    entrees = entrees_desktop()
    if not entrees:
        print("  (aucune)")
    else:
        for entree in entrees:
            print(
                "  - %s | paquet=%s | conteneur=%s%s"
                % (
                    entree["name"] or Path(entree["path"]).name,
                    entree["package"] or "?",
                    entree["container"] or "?",
                    " | NoDisplay" if entree["no_display"] else "",
                )
            )

    print("Minuteries :")
    unites = _minuteries()
    if unites is None:
        print("  (systemctl indisponible)")
    elif not unites:
        print("  (aucune)")
    else:
        for unite in unites:
            print("  - %s" % unite)
    return 0


def _collecter_nettoyage():
    conteneurs = conteneurs_deblauncher() or []
    desktops = sorted(APPLICATIONS_DIR.glob(DESKTOP_PATTERN))
    icones = set(_icones_restantes())
    state = lire_etat()
    for app in _apps(state):
        for chemin in (app.get("icon_paths") or []):
            if isinstance(chemin, str) and os.path.isfile(chemin):
                icones.add(chemin)
    dossiers = sorted(Path.home().glob(".config/dl-test-*"))
    return {
        "conteneurs": [c["name"] for c in conteneurs],
        "desktops": desktops,
        "icones": sorted(icones),
        "dossiers": dossiers,
        "debs": DEBS_DIR if DEBS_DIR.exists() else None,
        "state_a_restaurer": STATE_BACKUP_PATH.is_file(),
    }


def command_nettoyer(_args):
    en_cours = _flatpak_en_cours()
    if en_cours is True:
        print(
            "DebLauncher est encore ouvert. Fermez-le avant de lancer "
            "« nettoyer »."
        )
        return 1
    if en_cours is None:
        print(
            "Impossible de vérifier si DebLauncher est fermé "
            "(flatpak ps a échoué). Fermez-le puis relancez."
        )
        return 1
    elements = _collecter_nettoyage()
    print("Nettoyage :")
    print(
        "  Conteneurs : %s"
        % (", ".join(elements["conteneurs"]) or "(aucun)")
    )
    print(
        "  Entrées .desktop : %s"
        % (
            ", ".join(p.name for p in elements["desktops"]) or "(aucune)"
        )
    )
    print(
        "  Icônes : %s"
        % (", ".join(elements["icones"]) or "(aucune)")
    )
    print(
        "  Dossiers de données de test : %s"
        % (
            ", ".join(str(p) for p in elements["dossiers"]) or "(aucun)"
        )
    )
    print(
        "  Paquets de test : %s"
        % (str(elements["debs"]) if elements["debs"] else "(aucun)")
    )
    if elements["state_a_restaurer"]:
        print(
            "  state.json : restauré depuis %s" % STATE_BACKUP_PATH
        )
    else:
        print("  state.json : supprimé")
    if not _confirmer("Confirmer le nettoyage"):
        print("Nettoyage annulé.")
        return 0

    arret = _commande(
        [
            "systemctl", "--user", "stop",
            "deblauncher-idle-*.timer",
        ],
        timeout=30,
    )
    print(
        "Minuteries arrêtées : %s"
        % ("oui" if arret is not None and arret.returncode == 0 else "non")
    )

    for nom in elements["conteneurs"]:
        resultat = _commande(
            ["distrobox", "rm", "--force", "--yes", nom], timeout=120
        )
        if resultat is not None and resultat.returncode == 0:
            print("Conteneur supprimé : %s" % nom)
            continue
        secours = _commande(["podman", "rm", "-f", nom], timeout=120)
        if secours is not None and secours.returncode == 0:
            print("Conteneur supprimé : %s" % nom)
        else:
            print("Suppression impossible du conteneur : %s" % nom)

    for chemin in elements["desktops"]:
        try:
            Path(chemin).unlink()
            print("Entrée supprimée : %s" % chemin.name)
        except OSError as erreur:
            print("Suppression impossible de %s : %s" % (chemin, erreur))

    for chemin in elements["icones"]:
        try:
            Path(chemin).unlink()
            print("Icône supprimée : %s" % chemin)
        except OSError as erreur:
            print("Suppression impossible de %s : %s" % (chemin, erreur))

    for dossier in elements["dossiers"]:
        try:
            if dossier.is_dir() and not dossier.is_symlink():
                shutil.rmtree(dossier)
            else:
                dossier.unlink()
            print("Dossier supprimé : %s" % dossier)
        except OSError as erreur:
            print("Suppression impossible de %s : %s" % (dossier, erreur))

    if elements["debs"]:
        try:
            shutil.rmtree(elements["debs"])
            print("Paquets de test supprimés : %s" % elements["debs"])
        except OSError as erreur:
            print("Suppression impossible de %s : %s" % (elements["debs"], erreur))

    if STATE_BACKUP_PATH.is_file():
        try:
            STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(STATE_BACKUP_PATH), str(STATE_PATH))
            print("state.json restauré : %s" % STATE_PATH)
        except OSError as erreur:
            print("Restauration impossible de state.json : %s" % erreur)
        if STATE_BAK_BACKUP_PATH.is_file():
            try:
                shutil.move(str(STATE_BAK_BACKUP_PATH), str(STATE_BAK_PATH))
                print("Copie .bak restaurée : %s" % STATE_BAK_PATH)
            except OSError as erreur:
                print("Restauration impossible de state.json.bak : %s" % erreur)
    else:
        for chemin in (STATE_PATH, STATE_BAK_PATH, STATE_BAK_BACKUP_PATH):
            try:
                if chemin.exists():
                    chemin.unlink()
                    print("Fichier supprimé : %s" % chemin)
            except OSError as erreur:
                print("Suppression impossible de %s : %s" % (chemin, erreur))

    kbuild = shutil.which("kbuildsycoca6")
    if kbuild:
        _commande([kbuild], timeout=60)
        print("Cache du menu mis à jour (kbuildsycoca6).")
    return 0


def _executer_etape(etape, index, total, ctx, resultats_par_id):
    print()
    print(
        "━━━━ %s — %s (%d/%d) ━━━━"
        % (etape["id"], etape["titre"], index, total)
    )
    for note in etape["notes"]:
        print("Note : %s" % note)
    if etape["avant"] is not None:
        etape["avant"](ctx)
    if etape["faire"]:
        print("À faire dans DebLauncher :")
        print(_indenter(etape["faire"], "  "))
    action = _attendre_action()
    if action == "q":
        return "quitter"
    if action == "p":
        resultat = {
            "id": etape["id"],
            "titre": etape["titre"],
            "statut": "passe",
            "verifications": [],
            "questions": [],
        }
        resultats_par_id[etape["id"]] = resultat
        _sauver_resultats(resultats_par_id)
        print("Étape passée.")
        return "passe"
    if etape["entree"] is not None:
        etape["entree"](ctx)

    while True:
        if etape["auto"] is not None:
            verifications = etape["auto"](ctx)
        else:
            verifications = []
        print("Vérifications automatiques :")
        if not verifications:
            print("  (aucune vérification automatique pour cette étape)")
        for verification in verifications:
            if verification["ok"]:
                detail = verification["detail"]
                suffixe = " — %s" % detail if detail else ""
                print("[OK] %s%s" % (verification["label"], suffixe))
            else:
                detail = verification["detail"] or "échec"
                print("[ÉCHEC] %s — %s" % (verification["label"], detail))
        if all(v["ok"] for v in verifications):
            break
        try:
            choix = input(
                "r pour réessayer les vérifications, c pour continuer, "
                "q pour quitter [r/c/q] : "
            ).strip().lower()
        except EOFError:
            print()
            choix = "q"
        if choix.startswith("r"):
            continue
        if choix.startswith("c"):
            break
        if choix.startswith("q") or choix == "":
            return "quitter"
        print("Réponse inconnue : r, c ou q.")

    for note in etape.get("notes_apres") or []:
        print("Note : %s" % note)

    questions = []
    for texte in etape["questions"]:
        oui = _question_visuelle(texte)
        commentaire = _commentaire() if not oui else ""
        questions.append({
            "question": texte,
            "oui": oui,
            "commentaire": commentaire,
        })
    if etape["apres"] is not None:
        etape["apres"](ctx, questions)

    reussi = (
        all(v["ok"] for v in verifications)
        and all(q["oui"] for q in questions)
    )
    resultat = {
        "id": etape["id"],
        "titre": etape["titre"],
        "statut": "ok" if reussi else "echec",
        "verifications": verifications,
        "questions": questions,
    }
    resultats_par_id[etape["id"]] = resultat
    _sauver_resultats(resultats_par_id)
    return "ok" if reussi else "echec"


def command_demarrer(args):
    if args.depuis:
        if args.depuis not in ETAPES_PAR_ID:
            print(
                "Étape inconnue : %s. Voir la liste avec « liste »."
                % args.depuis,
                file=sys.stderr,
            )
            return 2
    if not _flatpak_installe():
        print(
            "DebLauncher n'est pas installé en Flatpak (%s).\n"
            "Compiler et installer avec HOWTOCOMPILE.md, puis relancer."
            % APP_ID
        )
        return 1

    if not args.depuis:
        state = lire_etat()
        conteneurs = conteneurs_deblauncher()
        apps = _apps(state)
        if apps or (conteneurs and len(conteneurs) > 0):
            print(
                "Des conteneurs DebLauncher ou des applications existent déjà :"
            )
            if conteneurs:
                print(
                    "  Conteneurs : %s"
                    % ", ".join(
                        "%s (%s)" % (c["name"], c["state"])
                        for c in conteneurs
                    )
                )
            if apps:
                print(
                    "  Applications : %s"
                    % ", ".join(
                        "%s %s" % (
                            app.get("package_name") or app.get("id"),
                            app.get("version", "?"),
                        )
                        for app in apps
                    )
                )
            print(
                "Ces tests partent d'un état vide. Lancer « Supprimer "
                "DebLauncher et tout ce qu'il a créé » depuis l'application, "
                "ou « nettoyer », puis relancer. Continuer quand même ?"
            )
            if not _confirmer("Continuer"):
                print("Parcours arrêté avant de commencer.")
                return 0
        print("Génération des paquets de test dans %s..." % DEBS_DIR)
        try:
            paquets_test.generer_tous(DEBS_DIR)
        except OSError as erreur:
            print("Génération impossible : %s" % erreur)
            return 1
        resultats_par_id = {}
    else:
        if not (DEBS_DIR / FICHIERS_DEB["app1"]).is_file():
            try:
                paquets_test.generer_tous(DEBS_DIR)
            except OSError as erreur:
                print("Génération impossible : %s" % erreur)
                return 1
        resultats_par_id = _charger_resultats()

    print(
        "DebLauncher doit être fermé. Le parcours dure environ 30 à 45 "
        "minutes. Vous pouvez quitter à tout moment et reprendre avec "
        "« --depuis <étape> »."
    )
    debut = 0
    if args.depuis:
        debut = [e["id"] for e in ETAPES].index(args.depuis)
    ctx = {}
    quitte = False
    for index in range(debut, len(ETAPES)):
        etape = ETAPES[index]
        issue = _executer_etape(
            etape, index + 1, len(ETAPES), ctx, resultats_par_id
        )
        if issue == "quitter":
            print(
                "Parcours interrompu. Reprendre avec : python3 "
                "tests/aide_parcours_interface.py demarrer --depuis %s"
                % etape["id"]
            )
            quitte = True
            break
        print(
            "Étape %s : %s"
            % (etape["id"], "OK" if issue == "ok" else (
                "passée" if issue == "passe" else "en échec"
            ))
        )

    resultats = [
        resultats_par_id[e["id"]]
        for e in ETAPES
        if e["id"] in resultats_par_id
    ]
    reussis = sum(1 for r in resultats if r.get("statut") == "ok")
    echecs = sum(1 for r in resultats if r.get("statut") == "echec")
    passes = sum(1 for r in resultats if r.get("statut") == "passe")
    print()
    if quitte:
        print("Parcours non terminé.")
    print(
        "Résumé : %d étape(s) OK, %d en échec%s."
        % (
            reussis,
            echecs,
            ", %d passée(s)" % passes if passes else "",
        )
    )
    print("Rapport : %s" % REPORT_PATH)
    print("Raccourci : tests/rapport-parcours.md")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description="Outil guidé des tests H1 (suite), H3, H4 et H5."
    )
    subparsers = parser.add_subparsers(dest="commande")
    demarrer = subparsers.add_parser(
        "demarrer", help="lance le parcours guidé depuis le début"
    )
    demarrer.add_argument(
        "--depuis", metavar="ETAPE",
        help="reprendre à une étape, par exemple H4.6",
    )
    subparsers.add_parser("liste", help="liste les étapes numérotées")
    subparsers.add_parser("etat", help="résume l'état actuel")
    subparsers.add_parser(
        "nettoyer", help="retire ce que les tests ont laissé"
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.commande is None:
        parser.print_help()
        return 0
    commandes = {
        "demarrer": command_demarrer,
        "liste": command_liste,
        "etat": command_etat,
        "nettoyer": command_nettoyer,
    }
    try:
        return commandes[args.commande](args)
    except KeyboardInterrupt:
        print(
            "\nInterrompu. Vous pouvez quitter puis relancer avec "
            "« --depuis <étape> » ; en cas de blocage, lancer « nettoyer »."
        )
        return 130


if __name__ == "__main__":
    sys.exit(main())
