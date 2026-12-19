#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Outil d'aide au test manuel H6 : désinstallation du Flatpak.

Le script utilise les commandes de l'hôte avant la désinstallation, puis
vérifie l'état restant sans dépendre de deblauncher-host.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import aide_tests_hote as hote

APP_ID = hote.APP_ID
CONTAINER = hote.CONTAINER
IMAGE = hote.IMAGE
LABEL = "io.github.kekeamd.DebLauncher"
DATA_DIR = Path.home() / ".var" / "app" / APP_ID
STATE_PATH = DATA_DIR / "state.json"
PHOTO_PATH = Path.home() / ".cache" / "deblauncher-tests" / "h6-photo.json"
TIMER_GLOB = "deblauncher-idle-*"
SRC_DIR = Path(__file__).resolve().parent.parent / "src"


def _run(argv, timeout=60, text=True):
    try:
        return subprocess.run(
            argv,
            text=text,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print("Commande impossible (%s) : %s" % (argv[0], error))
        return None


def _load_photo():
    try:
        data = json.loads(PHOTO_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_photo(photo):
    PHOTO_PATH.parent.mkdir(parents=True, exist_ok=True)
    PHOTO_PATH.write_text(
        json.dumps(photo, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _desktop_entry_name(path):
    """Lit la clé Name de [Desktop Entry] dans un fichier .desktop."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    in_entry = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if in_entry and "=" in line:
            key, value = line.split("=", 1)
            if key.strip() == "Name":
                return value.strip()
    return ""


def _entry_names(desktop_paths, fallback):
    """Liste les noms affichés des entrées de menu, sans doublon."""
    names = []
    for desktop_path in desktop_paths:
        if not isinstance(desktop_path, str):
            continue
        name = _desktop_entry_name(desktop_path) or fallback
        if name and name not in names:
            names.append(name)
    if not names and fallback:
        names.append(fallback)
    return names


def _join_names(names):
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " et " + names[-1]


def _state_module():
    source = str(SRC_DIR)
    if source not in sys.path:
        sys.path.insert(0, source)
    from deblauncher.core import state as state_module
    return state_module


def _write_test_state(container, package, version, architecture, menu):
    """Écrit state.json comme l'application après une installation."""
    state_module = _state_module()
    store = state_module.StateStore(str(DATA_DIR))
    existed = STATE_PATH.is_file()
    if existed:
        try:
            outcome = store.load()
            state = outcome.state
        except (OSError, ValueError, state_module.StateError) as error:
            raise SystemExit(
                "state.json illisible : %s. Lancer « Supprimer tout » dans "
                "l'application ou supprimer %s avant H6." % (error, STATE_PATH)
            )
        if not isinstance(state, dict) or outcome.status == "readonly_newer":
            raise SystemExit(
                "state.json utilise un schéma non pris en charge par H6."
            )
    else:
        state = state_module.default_state()
    containers = state.get("containers")
    apps = state.get("apps")
    if not isinstance(containers, list) or not isinstance(apps, list):
        raise SystemExit("state.json est invalide : supprimer %s avant H6." % STATE_PATH)
    if not any(
        isinstance(item, dict) and item.get("name") == container
        for item in containers
    ):
        containers.append(
            {
                "name": container,
                "primary": container == CONTAINER,
                "image": IMAGE,
                "order": len(containers),
            }
        )
    display_name = menu.get("display_name") or package
    hints = []
    for hint in list(menu.get("hints") or []) + [package, str(display_name)]:
        if isinstance(hint, str) and hint and hint not in hints:
            hints.append(hint)
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    apps.append(
        {
            "id": package,
            "display_name": str(display_name),
            "package_name": package,
            "version": version,
            "architecture": architecture,
            "container_name": container,
            "status": "ok",
            "repair_reason": "",
            "desktop_entry_paths": [str(path) for path in menu.get("desktop_paths", [])],
            "icon_paths": [str(path) for path in menu.get("icon_paths", [])],
            "data_name_hints": hints,
            "installed_at": timestamp,
            "updated_at": timestamp,
        }
    )
    try:
        store.save(state)
    except (OSError, ValueError, state_module.StateError) as error:
        raise SystemExit("Impossible d'écrire state.json : %s" % error)
    print("state.json enregistré : %s" % STATE_PATH)
    return existed


def _desktop_try_exec(path, fallback=""):
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return fallback
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("TryExec="):
            return stripped.split("=", 1)[1].strip()
    return fallback


def _podman_inspect(name):
    completed = _run(["podman", "inspect", name], timeout=30)
    if completed is None or completed.returncode != 0:
        return None
    try:
        data = json.loads(completed.stdout or "[]")
    except ValueError:
        return None
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        return None
    return data[0]


def _container_label(item):
    config = item.get("Config") if isinstance(item, dict) else None
    labels = config.get("Labels") if isinstance(config, dict) else None
    if not isinstance(labels, dict):
        return None
    return labels.get(LABEL)


def _container_running(item):
    state = item.get("State") if isinstance(item, dict) else None
    return bool(state.get("Running")) if isinstance(state, dict) else False


def _print_timers_and_journal():
    completed = _run(
        [
            "systemctl", "--user", "list-timers", "--no-pager",
            TIMER_GLOB,
        ],
        timeout=30,
    )
    print("Minuteries restantes :")
    if completed is None:
        print("(systemctl indisponible)")
    elif completed.stdout.strip():
        print(completed.stdout.strip())
    else:
        print("(aucune minuterie)")

    journal = _run(
        [
            "journalctl", "--user", "-u", TIMER_GLOB,
            "-o", "cat", "-n", "5", "--no-pager",
        ],
        timeout=30,
    )
    print("Dernières lignes du journal :")
    if journal is None or journal.returncode != 0:
        print("(journal indisponible)")
    else:
        print(journal.stdout.strip() or "(aucune entrée)")


class Checks:
    def __init__(self):
        self.total = 0
        self.failures = 0

    def check(self, label, condition, detail=""):
        self.total += 1
        suffix = " (%s)" % detail if detail else ""
        if condition:
            print("OK — %s%s" % (label, suffix))
        else:
            self.failures += 1
            print("ÉCHEC — %s%s" % (label, suffix))

    def summary(self):
        print(
            "Bilan : %d vérification(s) OK, %d échec(s)."
            % (self.total - self.failures, self.failures)
        )
        return self.failures


def command_preparer(_args):
    active, host, run = hote._find_deployment()
    labeled = hote._host_call(host, "list-labeled-containers", {}, timeout=60)
    containers = labeled.get("containers") if isinstance(labeled, dict) else None
    if containers:
        names = ", ".join(
            str(item.get("name", "?"))
            for item in containers
            if isinstance(item, dict)
        )
        raise SystemExit(
            "Un conteneur étiqueté DebLauncher existe déjà (%s). "
            "Lancer « python3 tests/aide_tests_hote.py nettoyer » ou "
            "« Supprimer tout » dans l'application." % (names or "?")
        )
    if STATE_PATH.is_file():
        try:
            state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        apps = state.get("apps") if isinstance(state, dict) else None
        if isinstance(apps, list) and apps:
            raise SystemExit(
                "state.json contient déjà des applications. "
                "Lancer « Supprimer tout » dans l'application ou "
                "« python3 tests/aide_tests_hote.py nettoyer » avant H6."
            )

    info = hote._host_call(host, "container-info", {"name": CONTAINER}, timeout=60)
    if not info.get("exists"):
        print("Création du conteneur %s..." % CONTAINER)
        sys.stdout.flush()
        hote._host_call(
            host,
            "create-container",
            {"name": CONTAINER, "image": IMAGE},
            timeout=1800,
        )
        info = hote._host_call(
            host, "container-info", {"name": CONTAINER}, timeout=60
        )
    if not info.get("running"):
        print(
            "Démarrage du conteneur deblauncher… Au premier démarrage, "
            "la Distrobox s'initialise : cela peut prendre plusieurs minutes."
        )
        sys.stdout.flush()
        started = time.monotonic()
        hote._host_call(
            host, "start-container", {"name": CONTAINER}, timeout=1000
        )
        print(
            "Conteneur deblauncher démarré en %.1f s."
            % (time.monotonic() - started)
        )
        info = hote._host_call(
            host, "container-info", {"name": CONTAINER}, timeout=60
        )
        if not info.get("running"):
            raise SystemExit("Le conteneur %s n'a pas démarré." % CONTAINER)
    else:
        print("Conteneur %s déjà démarré." % CONTAINER)

    print("Installation de xterm dans le conteneur...")
    sys.stdout.flush()
    install = _run(
        [
            "distrobox", "enter", CONTAINER, "--",
            "sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive",
            "apt-get", "install", "-y", "xterm",
        ],
        timeout=1800,
    )
    if install is None or install.returncode != 0:
        detail = (install.stderr or install.stdout or "")[-400:] if install else ""
        raise SystemExit("Échec de l'installation de xterm : %s" % detail)
    print("xterm installé.")

    version_result = _run(
        [
            "distrobox", "enter", CONTAINER, "--",
            "dpkg-query", "-W", "-f", "${Version} ${Architecture}", "xterm",
        ],
        timeout=60,
    )
    fields = version_result.stdout.split() if version_result else []
    if (
        version_result is None
        or version_result.returncode != 0
        or len(fields) < 2
    ):
        detail = (version_result.stderr or "")[-400:] if version_result else ""
        raise SystemExit(
            "Impossible de lire la version de xterm : %s" % detail
        )
    version, architecture = fields[0], fields[1]
    print("Version de xterm : %s (%s)" % (version, architecture))

    menu = hote._host_call(
        host,
        "install-menu-entry",
        {
            "container": CONTAINER,
            "package": "xterm",
            "version": version,
            "app_id": "xterm",
            "stable_run_path": str(run),
        },
        timeout=1800,
    )
    desktop_paths = [
        str(path) for path in menu.get("desktop_paths", []) if isinstance(path, str)
    ]
    icon_paths = [
        str(path) for path in menu.get("icon_paths", []) if isinstance(path, str)
    ]
    print("Entrées de menu créées : %s" % (desktop_paths or "(aucune)"))
    print("Icônes créées : %s" % (icon_paths or "(aucune)"))
    if not desktop_paths:
        raise SystemExit("Aucune entrée de menu n'a été créée pour xterm.")
    try_exec = _desktop_try_exec(desktop_paths[0], str(run))
    display_name = menu.get("display_name") or "xterm"
    print("Nom affiché dans le menu : %s" % display_name)
    state_existed = _write_test_state(
        CONTAINER, "xterm", version, architecture, menu
    )
    state_sha256 = hashlib.sha256(STATE_PATH.read_bytes()).hexdigest()

    timer = hote._host_call(
        host,
        "arm-idle-timer",
        {"container": CONTAINER, "seconds": 180},
        timeout=60,
    )
    print(
        "Minuterie armée : unité=%s, durée=%s s"
        % (timer.get("unit", "?"), timer.get("seconds", "?"))
    )
    deadline = time.time() + 180
    photo = {
        "desktop_paths": desktop_paths,
        "icon_paths": icon_paths,
        "try_exec": try_exec,
        "data_dir": str(DATA_DIR),
        "state_path": str(STATE_PATH),
        "state_existed": state_existed,
        "state_sha256": state_sha256,
        "container": CONTAINER,
        "display_name": display_name,
        "timer_deadline": time.strftime(
            "%Y-%m-%d %H:%M:%S", time.localtime(deadline)
        ),
    }
    _write_photo(photo)
    print("Photo enregistrée : %s" % PHOTO_PATH)
    names = _entry_names(desktop_paths, display_name)
    names_text = _join_names(names)
    if len(names) > 1:
        print("Vérifier dans le menu que %s apparaissent." % names_text)
    else:
        print("Vérifier dans le menu que %s apparaît." % names_text)
    print("Déplacement actif : %s" % active)


def command_apres(args):
    photo = _load_photo()
    if photo is None:
        raise SystemExit(
            "Photo introuvable : %s. Lancer d'abord "
            "« python3 tests/aide_test_h6.py preparer »." % PHOTO_PATH
        )
    checks = Checks()
    desktop_paths = photo.get("desktop_paths") or []
    if not isinstance(desktop_paths, list):
        desktop_paths = []
    data_dir = Path(photo.get("data_dir") or DATA_DIR)
    container = str(photo.get("container") or CONTAINER)
    fallback_name = str(photo.get("display_name") or "XTerm")
    names = _entry_names(desktop_paths, fallback_name)

    flatpak = _run(["flatpak", "info", APP_ID], timeout=30)
    checks.check(
        "Flatpak absent",
        flatpak is not None and flatpak.returncode != 0,
    )

    for desktop_path in desktop_paths:
        path = Path(desktop_path)
        exists = path.is_file()
        checks.check("fichier .desktop présent : %s" % desktop_path, exists)
        try_exec = _desktop_try_exec(
            desktop_path, str(photo.get("try_exec") or "")
        )
        executable = os.access(try_exec, os.X_OK) if try_exec else False
        checks.check(
            "TryExec non exécutable pour %s" % desktop_path,
            not executable,
            try_exec or "valeur vide",
        )

    if args.mode == "sans-donnees":
        checks.check("state.json présent", (data_dir / "state.json").is_file())
    else:
        checks.check("dossier de données absent", not data_dir.exists())

    item = _podman_inspect(container)
    checks.check("conteneur %s présent" % container, item is not None)
    checks.check(
        "étiquette %s=1 sur le conteneur" % LABEL,
        item is not None and _container_label(item) == "1",
    )
    if item is not None:
        if not _container_running(item):
            print("Démarrage du conteneur %s pour la vérification..." % container)
            started = _run(["podman", "start", container], timeout=120)
            if started is None or started.returncode != 0:
                print("Le démarrage du conteneur a échoué.")
        exec_result = _run(
            ["podman", "exec", container, "dpkg-query", "-W", "xterm"],
            timeout=60,
        )
        checks.check(
            "xterm est installé dans le conteneur",
            exec_result is not None and exec_result.returncode == 0,
            (exec_result.stdout.strip() if exec_result and exec_result.stdout else ""),
        )
    else:
        checks.check("xterm est installé dans le conteneur", False, "conteneur absent")

    _print_timers_and_journal()
    names_text = _join_names(names)
    if len(names) > 1:
        print(
            "Se déconnecter/reconnecter (ou kbuildsycoca6 sur KDE), puis vérifier "
            "que %s ne sont plus dans le menu." % names_text
        )
    else:
        print(
            "Se déconnecter/reconnecter (ou kbuildsycoca6 sur KDE), puis vérifier "
            "que %s n'est plus dans le menu." % names_text
        )
    failures = checks.summary()
    if failures:
        raise SystemExit(1)


def command_apres_reinstallation(_args):
    photo = _load_photo()
    if photo is None:
        raise SystemExit(
            "Photo introuvable : %s. Lancer d'abord "
            "« python3 tests/aide_test_h6.py preparer »." % PHOTO_PATH
        )
    checks = Checks()
    desktop_paths = photo.get("desktop_paths") or []
    if not isinstance(desktop_paths, list):
        desktop_paths = []
    data_dir = Path(photo.get("data_dir") or DATA_DIR)
    fallback_name = str(photo.get("display_name") or "XTerm")
    names = _entry_names(desktop_paths, fallback_name)

    flatpak = _run(["flatpak", "info", APP_ID], timeout=30)
    checks.check(
        "Flatpak installé",
        flatpak is not None and flatpak.returncode == 0,
    )
    for desktop_path in desktop_paths:
        try_exec = _desktop_try_exec(
            desktop_path, str(photo.get("try_exec") or "")
        )
        executable = bool(try_exec) and os.access(try_exec, os.X_OK)
        checks.check(
            "TryExec exécutable pour %s" % desktop_path,
            executable,
            try_exec or "valeur vide",
        )
    state_path = data_dir / "state.json"
    expected = photo.get("state_sha256")
    if isinstance(expected, str) and expected:
        try:
            digest = hashlib.sha256(state_path.read_bytes()).hexdigest()
        except OSError:
            digest = None
        checks.check(
            "state.json intact",
            digest == expected,
            "empreinte inchangée" if digest == expected else "absent ou modifié",
        )
    else:
        checks.check("state.json présent", state_path.is_file())
    names_text = _join_names(names)
    if len(names) > 1:
        print(
            "Rappel : vérifier que %s réapparaissent dans le menu et se lancent."
            % names_text
        )
    else:
        print(
            "Rappel : vérifier que %s réapparaît dans le menu et se lance."
            % names_text
        )
    failures = checks.summary()
    if failures:
        raise SystemExit(1)


def _clean_test_state(photo):
    """Retire de state.json les entrées créées par H6."""
    if not STATE_PATH.is_file():
        print("state.json : déjà absent.")
        return
    state_module = _state_module()
    store = state_module.StateStore(str(DATA_DIR))
    try:
        state = store.load().state
    except (OSError, ValueError, state_module.StateError) as error:
        print("state.json illisible : conservé (%s)." % error)
        return
    if not isinstance(state, dict):
        print("state.json : contenu inattendu, conservé.")
        return
    changed = False
    apps = state.get("apps")
    if isinstance(apps, list):
        kept = [
            app for app in apps
            if not (isinstance(app, dict) and app.get("id") == "xterm")
        ]
        if len(kept) != len(apps):
            state["apps"] = kept
            changed = True
    containers = state.get("containers")
    if isinstance(containers, list):
        kept = [
            item for item in containers
            if not (isinstance(item, dict) and item.get("name") == CONTAINER)
        ]
        if len(kept) != len(containers):
            state["containers"] = kept
            changed = True
    if not changed:
        print("state.json : aucune entrée du test.")
        return
    existed = photo.get("state_existed") if isinstance(photo, dict) else None
    if existed is False and not state.get("apps") and not state.get("containers"):
        try:
            STATE_PATH.unlink()
            backup = STATE_PATH.with_name("state.json.bak")
            if backup.exists():
                backup.unlink()
            print("state.json de test supprimé : %s" % STATE_PATH)
        except OSError as error:
            print("Suppression impossible de state.json : %s" % error)
        return
    try:
        store.save(state)
    except (OSError, ValueError, state_module.StateError) as error:
        print("Écriture impossible de state.json : %s" % error)
        return
    print("state.json : entrées du test supprimées.")


def command_nettoyer(_args):
    timer = _run(
        [
            "systemctl", "--user", "stop",
            "deblauncher-idle-deblauncher--*.timer",
        ],
        timeout=30,
    )
    if timer is None:
        print("Minuteries : systemctl indisponible.")
    else:
        print("Minuteries arrêtées (code %s)." % timer.returncode)
        if timer.returncode != 0 and timer.stderr.strip():
            print(timer.stderr.strip())

    photo = _load_photo()
    desktop_paths = []
    if photo is None:
        print("Photo absente : aucune entrée de menu à nettoyer.")
    else:
        desktop_paths = photo.get("desktop_paths") or []
        if not isinstance(desktop_paths, list):
            desktop_paths = []
    for desktop_path in desktop_paths:
        path = Path(desktop_path)
        if not path.is_file():
            print("Entrée de menu déjà absente : %s" % desktop_path)
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as error:
            print("Lecture impossible de %s : %s" % (desktop_path, error))
            continue
        if "X-DebLauncher-Container=%s" % CONTAINER not in content:
            print(
                "Entrée de menu conservée (pas marquée DebLauncher) : %s"
                % desktop_path
            )
            continue
        try:
            path.unlink()
            print("Entrée de menu supprimée : %s" % desktop_path)
        except OSError as error:
            print("Suppression impossible de %s : %s" % (desktop_path, error))

    container = CONTAINER
    if photo is not None and isinstance(photo.get("container"), str):
        container = photo["container"]
    item = _podman_inspect(container)
    if item is None:
        print("Conteneur %s déjà absent." % container)
    elif _container_label(item) != "1":
        print(
            "Conteneur %s conservé : il ne porte pas l'étiquette DebLauncher."
            % container
        )
    else:
        removed = _run(
            ["distrobox", "rm", "--force", "--yes", container],
            timeout=120,
        )
        if removed is not None and removed.returncode == 0:
            print("Conteneur supprimé : %s" % container)
        else:
            if removed is not None:
                detail = (removed.stderr or removed.stdout or "").strip()
                print(
                    "distrobox rm a échoué (code %s)%s"
                    % (removed.returncode, " : " + detail if detail else "")
                )
            else:
                print("distrobox introuvable.")
            fallback = _run(["podman", "rm", "-f", container], timeout=120)
            if fallback is None:
                print("Suppression du conteneur impossible.")
            elif fallback.returncode == 0:
                print("Conteneur supprimé : %s" % container)
            else:
                print(
                    "Suppression du conteneur en échec (code %s) : %s"
                    % (fallback.returncode, (fallback.stderr or "").strip())
                )
            print(
                "Supprimer à la main ~/.local/share/applications/%s.desktop "
                "s'il existe." % container
            )

    _clean_test_state(photo)

    if PHOTO_PATH.exists():
        try:
            PHOTO_PATH.unlink()
            print("Photo supprimée : %s" % PHOTO_PATH)
        except OSError as error:
            print("Suppression impossible de la photo : %s" % error)
    else:
        print("Photo déjà absente.")


def build_parser():
    parser = argparse.ArgumentParser(
        description="Aide au test manuel H6 de DebLauncher."
    )
    subparsers = parser.add_subparsers(dest="commande")
    subparsers.add_parser(
        "preparer", help="prépare le conteneur, xterm, le menu et la minuterie"
    )
    apres = subparsers.add_parser(
        "apres", help="vérifie l'état après désinstallation du Flatpak"
    )
    apres.add_argument(
        "mode",
        choices=("sans-donnees", "avec-donnees"),
        help="données conservées ou supprimées",
    )
    subparsers.add_parser(
        "apres-reinstallation", help="vérifie l'état après réinstallation"
    )
    subparsers.add_parser(
        "nettoyer", help="supprime l'entrée de menu, les minuteries et le conteneur"
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.commande is None:
        parser.print_help()
        return 0
    commands = {
        "preparer": command_preparer,
        "apres": command_apres,
        "apres-reinstallation": command_apres_reinstallation,
        "nettoyer": command_nettoyer,
    }
    try:
        commands[args.commande](args)
    except KeyboardInterrupt:
        print(
            "\nInterrompu. Le conteneur ou le processus de test peut encore "
            "tourner : lancer « python3 tests/aide_test_h6.py nettoyer »."
        )
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
