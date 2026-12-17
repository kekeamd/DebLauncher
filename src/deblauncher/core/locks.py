# Fichier réalisé avec une assistance IA.
"""Verrou d'opération et références des applications lancées."""

import contextlib
import errno
import fcntl
import json
import os
import stat
import time

from .constants import (
    LOCKS_DIR_NAME,
    OPERATION_TYPES,
    REFS_DIR_NAME,
    is_valid_container_name,
)

OPERATION_LOCK_NAME = "operation.lock"


class LockError(RuntimeError):
    """Verrou ou référence invalide."""


class OperationBusy(LockError):
    """Une autre opération tient déjà le verrou."""


def default_data_dir():
    """Retourne le dossier de données par défaut du Flatpak."""
    return os.path.join(os.path.expanduser("~"), ".var", "app", "io.github.kekeamd.DebLauncher")


class OperationLock:
    """Verrou d'opération non bloquant, libéré automatiquement à la mort du processus."""

    def __init__(self, data_dir=None):
        self.data_dir = os.path.abspath(data_dir or default_data_dir())
        self.lock_path = os.path.join(self.data_dir, LOCKS_DIR_NAME, OPERATION_LOCK_NAME)
        self._fd = None

    def acquire(self):
        """Prend le verrou. Lève OperationBusy s'il est déjà tenu."""
        os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            os.close(fd)
            if error.errno in (errno.EACCES, errno.EAGAIN):
                raise OperationBusy("Une opération est en cours, patientez.") from error
            raise
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % os.getpid()).encode("ascii"))
        os.fsync(fd)
        self._fd = fd

    def release(self):
        """Libère le verrou s'il est tenu."""
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def held(self):
        """Indique si ce processus tient le verrou."""
        return self._fd is not None

    def is_locked_by_other(self):
        """Teste si un autre processus tient le verrou, sans le prendre."""
        if not os.path.exists(self.lock_path):
            return False
        fd = os.open(self.lock_path, os.O_RDWR)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                if error.errno in (errno.EACCES, errno.EAGAIN):
                    return True
                raise
            fcntl.flock(fd, fcntl.LOCK_UN)
            return False
        finally:
            os.close(fd)

    @contextlib.contextmanager
    def held_operation(self):
        """Contexte pratique : prend puis libère le verrou."""
        self.acquire()
        try:
            yield self
        finally:
            self.release()


def process_start_time(pid):
    """Lit le champ starttime de /proc/<pid>/stat, ou None."""
    try:
        with open("/proc/%d/stat" % int(pid), encoding="utf-8") as handle:
            data = handle.read()
    except (OSError, ValueError, TypeError):
        return None
    closing = data.rfind(")")
    if closing < 0:
        return None
    fields = data[closing + 1:].split()
    # Après ") ", fields[0] est le champ 3 (state), donc starttime = champ 22.
    if len(fields) <= 19:
        return None
    return fields[19]


def process_alive(pid, expected_start_time=None):
    """Indique si un processus existe et correspond au starttime attendu."""
    start_time = process_start_time(pid)
    if start_time is None:
        return False
    if expected_start_time is None:
        return True
    return str(start_time) == str(expected_start_time)


def _refs_dir(data_dir):
    return os.path.join(os.path.abspath(data_dir), LOCKS_DIR_NAME, REFS_DIR_NAME)


def ref_path(data_dir, pid, start_time):
    """Chemin du fichier de référence d'un processus."""
    return os.path.join(_refs_dir(data_dir), "%s-%s.json" % (pid, start_time))


def add_reference(data_dir, container, app_id, pid=None):
    """Ajoute une référence pour le processus courant et renvoie son chemin."""
    if not is_valid_container_name(container):
        raise LockError("Nom de conteneur invalide : %r" % (container,))
    if not isinstance(app_id, str) or not app_id:
        raise LockError("Identifiant d'application invalide.")
    pid = os.getpid() if pid is None else int(pid)
    start_time = process_start_time(pid)
    if start_time is None:
        raise LockError("Processus introuvable : %d" % pid)
    directory = _refs_dir(data_dir)
    os.makedirs(directory, exist_ok=True)
    record = {
        "pid": pid,
        "start_time": start_time,
        "container": container,
        "app_id": app_id,
        "created_at": int(time.time()),
    }
    path = ref_path(data_dir, pid, start_time)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)
    return path


def remove_reference(path):
    """Supprime un fichier de référence s'il existe."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def _read_reference(path):
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    try:
        pid = int(record["pid"])
        start_time = str(record["start_time"])
        container = record["container"]
        app_id = record["app_id"]
    except (KeyError, TypeError, ValueError):
        return None
    if not is_valid_container_name(container) or not isinstance(app_id, str):
        return None
    return {
        "pid": pid,
        "start_time": start_time,
        "container": container,
        "app_id": app_id,
        "created_at": record.get("created_at", 0),
        "path": path,
    }


def active_references(data_dir, container=None, app_id=None):
    """Purge les références périmées et renvoie les références actives."""
    directory = _refs_dir(data_dir)
    references = []
    try:
        names = sorted(os.listdir(directory))
    except FileNotFoundError:
        return references
    for name in names:
        if not name.endswith(".json"):
            if name.endswith(".tmp"):
                try:
                    os.unlink(os.path.join(directory, name))
                except OSError:
                    pass
            continue
        path = os.path.join(directory, name)
        try:
            mode = os.lstat(path).st_mode
        except OSError:
            continue
        if not stat.S_ISREG(mode):
            continue
        record = _read_reference(path)
        if record is None or not process_alive(record["pid"], record["start_time"]):
            remove_reference(path)
            continue
        if container is not None and record["container"] != container:
            continue
        if app_id is not None and record["app_id"] != app_id:
            continue
        references.append(record)
    return references


def valid_pending_operation_type(operation_type):
    """Vérifie le type d'une opération."""
    return isinstance(operation_type, str) and operation_type in OPERATION_TYPES
