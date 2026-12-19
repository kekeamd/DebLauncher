#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Outil d'aide aux tests manuels H1 et H2 sur l'hôte.

Le script appelle deblauncher-host avec le protocole JSON habituel et
affiche l'état du conteneur et des minuteries. Il ne modifie pas l'application.
"""

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

APP_ID = "io.github.kekeamd.DebLauncher"
CONTAINER = "deblauncher"
IMAGE = "debian:stable"
TIMER_GLOB = "deblauncher-idle-deblauncher--*"


def _find_deployment():
    try:
        completed = subprocess.run(
            ["flatpak", "info", "--show-location", APP_ID],
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit("flatpak est introuvable ou ne répond pas : %s" % error)
    location = (completed.stdout or "").strip()
    if completed.returncode != 0 or not location:
        detail = (completed.stderr or "").strip()
        raise SystemExit(
            "Impossible de trouver l'installation Flatpak de %s.%s"
            % (APP_ID, "\n" + detail if detail else "")
        )
    base_path = Path(location)
    for base in (base_path, *base_path.parents):
        active = base / "active"
        host = active / "files" / "bin" / "deblauncher-host"
        run = active / "files" / "bin" / "deblauncher-run"
        if host.exists() or active.is_symlink():
            return active, host, run
    raise SystemExit(
        "Impossible de trouver active/files/bin dans l'installation Flatpak."
    )


def _host_call(host, command, payload=None, timeout=1800):
    try:
        completed = subprocess.run(
            [str(host), command],
            input=json.dumps(payload or {}, ensure_ascii=False),
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SystemExit("Impossible d'appeler deblauncher-host : %s" % error)
    output = (completed.stdout or "").strip()
    data = None
    for line in reversed(output.splitlines()):
        try:
            data = json.loads(line)
            break
        except ValueError:
            continue
    if not isinstance(data, dict):
        detail = (completed.stderr or output or "sortie vide")[-400:]
        raise SystemExit("Réponse invalide de deblauncher-host : %s" % detail)
    if not data.get("ok"):
        error = data.get("error") or {}
        raise SystemExit(
            "Erreur de deblauncher-host (%s) : %s"
            % (error.get("code", "inconnue"), error.get("message", ""))
        )
    return data.get("result")


def _container_tail_pids():
    try:
        completed = subprocess.run(
            ["podman", "inspect", "--format", "{{.Id}}", CONTAINER],
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    container_id = (completed.stdout or "").strip()
    if completed.returncode != 0 or not container_id:
        return []
    pids = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return []
    for entry in entries:
        if not entry.isdigit():
            continue
        folder = os.path.join("/proc", entry)
        try:
            with open(os.path.join(folder, "cgroup"), encoding="utf-8") as handle:
                cgroup = handle.read()
            if container_id not in cgroup:
                continue
            with open(os.path.join(folder, "comm"), encoding="utf-8") as handle:
                comm = handle.read().strip()
        except OSError:
            continue
        if comm == "tail":
            pids.append(int(entry))
    return sorted(pids)


def _stop_container_tails():
    pids = _container_tail_pids()
    if not pids:
        print("Processus tail arrêtés dans le conteneur : 0.")
        return
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 3
    while time.time() < deadline:
        if not any(_pid_alive(pid) for pid in pids):
            break
        time.sleep(0.1)
    for pid in pids:
        if _pid_alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    print("Processus tail arrêtés dans le conteneur : %d." % len(pids))


def _print_journal():
    try:
        completed = subprocess.run(
            [
                "journalctl", "--user", "-u", TIMER_GLOB,
                "-o", "cat", "-n", "5", "--no-pager",
            ],
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("Journal : journal indisponible")
        return
    if completed.returncode != 0:
        print("Journal : journal indisponible")
        return
    print("Journal :")
    print(completed.stdout.strip() or "(aucune entrée)")


def _print_timers():
    try:
        completed = subprocess.run(
            [
                "systemctl", "--user", "list-timers", "--no-pager",
                TIMER_GLOB,
            ],
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        print("Minuteries : systemctl indisponible (%s)" % error)
        return
    print("Minuteries :")
    if completed.stdout.strip():
        print(completed.stdout.strip())
    else:
        print("(aucune minuterie)")
    if completed.returncode != 0 and completed.stderr.strip():
        print(completed.stderr.strip())


def _pid_path():
    directory = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir())
    return directory / "deblauncher-test-tail.pid"


def _read_tail_pid():
    try:
        return int(_pid_path().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _pid_alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _start_tail():
    pid = _read_tail_pid()
    if _pid_alive(pid):
        print("Processus de test déjà actif (PID %d)." % pid)
        return
    try:
        process = subprocess.Popen(
            ["distrobox", "enter", CONTAINER, "--", "tail", "-f", "/dev/null"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise SystemExit("Impossible de lancer distrobox enter : %s" % error)
    _pid_path().write_text(str(process.pid), encoding="utf-8")
    time.sleep(0.5)
    if process.poll() is not None:
        _pid_path().unlink(missing_ok=True)
        raise SystemExit("Le processus de test s'est arrêté tout de suite.")
    print("Processus de test lancé (PID %d)." % process.pid)


def _stop_tail():
    pid = _read_tail_pid()
    if pid is None:
        print("Aucun processus de test enregistré.")
        _stop_container_tails()
        return
    if _pid_alive(pid):
        try:
            os.killpg(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        deadline = time.time() + 3
        while time.time() < deadline and _pid_alive(pid):
            time.sleep(0.1)
        if _pid_alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        print("Processus de test arrêté (PID %d)." % pid)
    else:
        print("Le processus de test n'était plus actif (PID %d)." % pid)
    try:
        _pid_path().unlink()
    except OSError:
        pass
    _stop_container_tails()


def _print_container_state(host):
    try:
        info = _host_call(host, "container-info", {"name": CONTAINER}, timeout=60)
    except SystemExit as error:
        print("Conteneur : %s" % error)
        return
    print(
        "Conteneur %s : existe=%s, démarré=%s, étiqueté=%s"
        % (
            CONTAINER,
            info.get("exists"),
            info.get("running"),
            info.get("has_label"),
        )
    )
    tails = _container_tail_pids()
    print("tail dans le conteneur : %s" % ("oui" if tails else "non"))


def command_verifier(_args):
    active, host, run = _find_deployment()
    print("HOST=%s" % host)
    print("RUN=%s" % run)
    print("active -> %s" % active.resolve())
    print("deblauncher-host exécutable : %s" % os.access(host, os.X_OK))
    print("deblauncher-run exécutable : %s" % os.access(run, os.X_OK))
    if not (os.access(host, os.X_OK) and os.access(run, os.X_OK)):
        raise SystemExit("Un script hôte n'est pas exécutable.")
    script = (
        "APP_PATH=$(sed -n 's/^app-path=//p' /.flatpak-info)\n"
        "DEPLOY=$(dirname \"$(dirname \"$APP_PATH\")\")\n"
        "echo \"APP_PATH=$APP_PATH\"\n"
        "echo \"DEPLOY=$DEPLOY\"\n"
        "test -n \"$APP_PATH\" "
        "&& test -x \"$DEPLOY/active/files/bin/deblauncher-host\" "
        "&& test -x \"$DEPLOY/active/files/bin/deblauncher-run\"\n"
    )
    try:
        completed = subprocess.run(
            [
                "flatpak", "run", "--command=sh", APP_ID,
                "-c", script,
            ],
            text=True,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit(
            "H1 échoue : le Flatpak ne voit pas le chemin stable (problème V1)."
        )
    if completed.stdout.strip():
        print(completed.stdout.strip())
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip()
        if detail:
            print(detail)
        raise SystemExit(
            "H1 échoue : le Flatpak ne voit pas le chemin stable (problème V1)."
        )
    print("Vérification H1 OK.")


def command_etat(_args):
    _active, host, _run = _find_deployment()
    print("HOST=%s" % host)
    _print_container_state(host)
    pid = _read_tail_pid()
    if pid is None:
        print("Processus de test : aucun")
    else:
        print("Processus de test : PID %d, actif=%s" % (pid, _pid_alive(pid)))
    _print_timers()
    _print_journal()


def _start_container(host):
    if shutil.which("podman"):
        try:
            completed = subprocess.run(
                ["podman", "start", CONTAINER],
                text=True,
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            print("podman start a échoué (%s), essai via l'hôte." % error)
        else:
            if completed.returncode == 0:
                return
            detail = (completed.stderr or completed.stdout or "").strip()
            print(
                "podman start a échoué (code %s) : %s"
                % (completed.returncode, detail[-300:])
            )
    else:
        print("podman introuvable, démarrage via l'hôte.")
    _host_call(host, "start-container", {"name": CONTAINER}, timeout=300)


def command_preparer(_args):
    _active, host, _run = _find_deployment()
    info = _host_call(host, "container-info", {"name": CONTAINER}, timeout=60)
    if not info.get("exists"):
        print("Création du conteneur %s..." % CONTAINER)
        sys.stdout.flush()
        _host_call(
            host,
            "create-container",
            {"name": CONTAINER, "image": IMAGE},
            timeout=1800,
        )
        info = _host_call(host, "container-info", {"name": CONTAINER}, timeout=60)
    if not info.get("running"):
        print("Démarrage du conteneur %s..." % CONTAINER)
        sys.stdout.flush()
        _start_container(host)
        info = _host_call(host, "container-info", {"name": CONTAINER}, timeout=60)
        if not info.get("running"):
            raise SystemExit(
                "Le conteneur %s n'a pas démarré." % CONTAINER
            )
    else:
        print("Conteneur %s déjà démarré." % CONTAINER)
    _start_tail()
    print("Préparation H2 terminée.")


def command_armer(args):
    _active, host, _run = _find_deployment()
    result = _host_call(
        host,
        "arm-idle-timer",
        {"container": CONTAINER, "seconds": args.seconds},
        timeout=60,
    )
    print(
        "Minuterie armée : unité=%s, durée=%s s"
        % (result.get("unit", "?"), result.get("seconds", "?"))
    )
    _print_timers()


def command_double(_args):
    _active, host, _run = _find_deployment()
    for seconds in (300, 30):
        result = _host_call(
            host,
            "arm-idle-timer",
            {"container": CONTAINER, "seconds": seconds},
            timeout=60,
        )
        print(
            "Armement %s s : unité=%s"
            % (result.get("seconds", "?"), result.get("unit", "?"))
        )
    _print_timers()
    print("Attendu : une seule minuterie, celle de 30 s.")


def command_attendre(args):
    print("Attente de %d s..." % args.seconds)
    sys.stdout.flush()
    time.sleep(args.seconds)
    command_etat(args)


def command_verrou(args):
    lock_path = (
        Path.home() / ".var" / "app" / APP_ID / "locks"
        / ("container-%s.lock" % CONTAINER)
    )
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+", encoding="utf-8")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        print(
            "Verrou tenu pendant %d s (à faire après arreter-processus). "
            "Dans un autre terminal : python3 tests/aide_tests_hote.py armer 30"
            % args.seconds
        )
        sys.stdout.flush()
        time.sleep(args.seconds)
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()
    print("Verrou libéré.")


def command_arreter_processus(_args):
    _stop_tail()


def command_nettoyer(_args):
    _active, host, _run = _find_deployment()
    try:
        result = _host_call(
            host,
            "cancel-idle-timer",
            {"container": CONTAINER},
            timeout=60,
        )
        print("Minuterie annulée (code %s)." % result.get("returncode"))
    except SystemExit as error:
        print("Annulation de la minuterie : %s" % error)
    _stop_tail()
    try:
        result = _host_call(
            host,
            "destroy-container",
            {"name": CONTAINER},
            timeout=300,
        )
        print(
            "Conteneur détruit : removed=%s, already_absent=%s"
            % (result.get("removed"), result.get("already_absent"))
        )
    except SystemExit as error:
        print("Destruction du conteneur : %s" % error)


def build_parser():
    parser = argparse.ArgumentParser(
        description="Aide aux tests manuels H1 et H2 de DebLauncher."
    )
    subparsers = parser.add_subparsers(dest="commande")

    subparsers.add_parser(
        "verifier", help="vérifie le chemin stable et les scripts (H1)"
    )
    subparsers.add_parser(
        "etat", help="affiche le conteneur, le processus et les minuteries"
    )
    subparsers.add_parser(
        "preparer", help="crée/démarre le conteneur et lance le processus de test"
    )
    armer = subparsers.add_parser(
        "armer", help="arme une minuterie d'inactivité"
    )
    armer.add_argument("seconds", type=int, help="durée en secondes")
    subparsers.add_parser(
        "double", help="arme 300 s puis 30 s pour vérifier l'unicité"
    )
    attendre = subparsers.add_parser(
        "attendre", help="attend puis affiche l'état"
    )
    attendre.add_argument("seconds", type=int, help="durée en secondes")
    verrou = subparsers.add_parser(
        "verrou",
        help="tient le verrou du conteneur pendant un délai (à faire après arreter-processus)",
    )
    verrou.add_argument("seconds", type=int, nargs="?", default=60)
    subparsers.add_parser(
        "arreter-processus", help="arrête le processus de test"
    )
    subparsers.add_parser(
        "nettoyer", help="annule la minuterie, arrête le processus et détruit le conteneur"
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.commande is None:
        parser.print_help()
        return 0
    commands = {
        "verifier": command_verifier,
        "etat": command_etat,
        "preparer": command_preparer,
        "armer": command_armer,
        "double": command_double,
        "attendre": command_attendre,
        "verrou": command_verrou,
        "arreter-processus": command_arreter_processus,
        "nettoyer": command_nettoyer,
    }
    try:
        commands[args.commande](args)
    except KeyboardInterrupt:
        print(
            "\nInterrompu. Le conteneur ou le processus de test peut encore "
            "tourner : lancer « python3 tests/aide_tests_hote.py nettoyer »."
        )
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
