# Fichier réalisé avec une assistance IA.
"""Pont vers l'assistant hôte exécuté sur l'hôte via flatpak-spawn."""

import configparser
import json
import os
import subprocess

# Délai supérieur au plus long enchaînement de délais d'une commande de
# deblauncher-host (1 380 s aujourd'hui).
HOST_CALL_TIMEOUT = 1500


class HostBridgeError(RuntimeError):
    """Erreur renvoyée par l'assistant hôte ou le pont."""

    def __init__(self, code, message, detail=""):
        super().__init__(message)
        self.code = code
        self.detail = detail


def stable_bin_dir(flatpak_info_path="/.flatpak-info"):
    """Déduit le dossier bin stable active/files depuis /.flatpak-info.

    Le lien active doit pointer vers le commit courant. Sinon, l'ouverture
    est refusée : les scripts ne doivent jamais être exécutés depuis un autre
    dossier que le chemin stable vérifié.
    """
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(flatpak_info_path, encoding="utf-8") as handle:
            parser.read_file(handle)
    except OSError as error:
        raise HostBridgeError(
            "flatpak_info_missing",
            "Les informations de l'application Flatpak sont introuvables.",
            str(error),
        ) from error
    app_path = parser.get("Instance", "app-path", fallback="").strip()
    if not app_path:
        raise HostBridgeError(
            "flatpak_app_path_missing",
            "Le chemin de l'application Flatpak est absent de /.flatpak-info.",
        )
    app_path = os.path.normpath(app_path)
    if app_path.endswith(os.sep + "files"):
        commit_dir = os.path.dirname(app_path)
    else:
        commit_dir = app_path
    deployment_dir = os.path.dirname(commit_dir)
    active_link = os.path.join(deployment_dir, "active")
    if not os.path.islink(active_link):
        raise HostBridgeError(
            "flatpak_active_missing",
            "Le lien stable active du Flatpak est absent ou invalide.",
            active_link,
        )
    if os.path.realpath(active_link) != os.path.realpath(commit_dir):
        raise HostBridgeError(
            "flatpak_active_mismatch",
            "Le lien stable active ne pointe pas vers le commit courant.",
            "%s -> %s" % (active_link, os.path.realpath(active_link)),
        )
    stable_files = os.path.join(active_link, "files")
    if not os.path.isdir(stable_files):
        raise HostBridgeError(
            "flatpak_stable_files_missing",
            "Le dossier stable des fichiers de l'application est invalide.",
            stable_files,
        )
    return os.path.join(stable_files, "bin")


class HostBridge:
    """Appelle deblauncher-host sur l'hôte avec un protocole JSON sur stdin."""

    def __init__(
        self,
        flatpak_info_path="/.flatpak-info",
        spawn_program="flatpak-spawn",
        bin_dir=None,
        runner=None,
    ):
        self.spawn_program = spawn_program
        self.runner = runner or subprocess.run
        self.bin_dir = bin_dir or stable_bin_dir(flatpak_info_path)
        self.host_script = os.path.join(self.bin_dir, "deblauncher-host")
        self.run_script = os.path.join(self.bin_dir, "deblauncher-run")
        for script in (self.host_script, self.run_script):
            if not (os.path.isfile(script) and os.access(script, os.X_OK)):
                raise HostBridgeError(
                    "stable_script_missing",
                    "Script hôte introuvable ou non exécutable.",
                    script,
                )

    def call(self, command, payload=None, timeout=HOST_CALL_TIMEOUT):
        """Appelle une commande de l'assistant hôte et renvoie son résultat."""
        if not isinstance(command, str) or not command:
            raise HostBridgeError("invalid_command", "Commande hôte invalide.")
        request = json.dumps(payload or {}, ensure_ascii=False)
        argv = [
            self.spawn_program,
            "--host",
            self.host_script,
            command,
        ]
        try:
            completed = self.runner(
                argv,
                input=request,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
            )
        except FileNotFoundError as error:
            raise HostBridgeError(
                "flatpak_spawn_missing",
                "flatpak-spawn est introuvable.",
                str(error),
            ) from error
        except subprocess.TimeoutExpired as error:
            raise HostBridgeError(
                "host_timeout",
                "L'assistant hôte n'a pas répondu à temps.",
                command,
            ) from error
        output = (completed.stdout or "").strip()
        data = None
        if output:
            try:
                data = json.loads(output)
            except ValueError:
                # Certaines commandes peuvent être bavardes avant le JSON final.
                for line in reversed(output.splitlines()):
                    try:
                        data = json.loads(line)
                        break
                    except ValueError:
                        continue
        if not isinstance(data, dict):
            raise HostBridgeError(
                "host_invalid_response",
                "Réponse invalide de l'assistant hôte.",
                (completed.stderr or output)[-500:],
            )
        if not data.get("ok"):
            error = data.get("error") or {}
            raise HostBridgeError(
                str(error.get("code", "host_error")),
                str(error.get("message", "L'assistant hôte a échoué.")),
                str(error.get("detail", "")),
            )
        return data.get("result")
