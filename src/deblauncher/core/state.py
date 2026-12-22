# Fichier réalisé avec une assistance IA.
"""État local de DebLauncher : validation, chargement, sauvegarde atomique."""

from dataclasses import dataclass
import json
import os
import re
import shutil
import tempfile

from .constants import (
    DEFAULT_IDLE_SECONDS,
    MAX_IDLE_SECONDS,
    MIN_IDLE_SECONDS,
    OPERATION_TYPES,
    PRIMARY_CONTAINER,
    REPAIR_REASONS,
    STATE_SCHEMA_VERSION,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
    STATUSES,
    is_valid_container_name,
    is_primary_container,
)
from .locks import default_data_dir
from .versions import VersionError, validate_architecture, validate_package_name, validate_version

STATE_FILE = "state.json"
BACKUP_FILE = "state.json.bak"
_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T")


class StateError(ValueError):
    """État local invalide."""


@dataclass
class StateLoadOutcome:
    """Résultat du chargement de l'état local."""

    state: dict
    status: str = "ok"
    readonly: bool = False


def default_settings():
    """Réglages par défaut."""
    return {
        "deb_association_prompted": False,
        "deb_association_enabled": False,
        "container_idle_stop_seconds": DEFAULT_IDLE_SECONDS,
    }


def default_state():
    """État vide conforme au schéma courant."""
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "settings": default_settings(),
        "containers": [],
        "apps": [],
        "pending_operation": None,
    }


def clamp_idle_seconds(value):
    """Borne la durée d'inactivité entre 30 et 3600 secondes."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise StateError("The inactivity timeout must be an integer.")
    return max(MIN_IDLE_SECONDS, min(MAX_IDLE_SECONDS, value))


def _require_bool(value, label):
    if not isinstance(value, bool):
        raise StateError("%s must be a boolean." % label)


def _require_string(value, label, allow_empty=False):
    if not isinstance(value, str):
        raise StateError("%s must be a string." % label)
    if not allow_empty and not value:
        raise StateError("%s must not be empty." % label)


def _require_string_list(value, label):
    if not isinstance(value, list):
        raise StateError("%s must be a list." % label)
    for item in value:
        _require_string(item, label)


def _validate_keys(value, allowed, label):
    if not isinstance(value, dict):
        raise StateError("%s must be an object." % label)
    unknown = set(value) - set(allowed)
    if unknown:
        raise StateError("%s contains unknown keys: %s" % (label, sorted(unknown)))


def _drop_data_folders_before(raw):
    """Retire silencieusement l'ancien champ data_folders_before des applications."""
    apps = raw.get("apps") if isinstance(raw, dict) else None
    if not isinstance(apps, list):
        return
    for app in apps:
        if isinstance(app, dict):
            app.pop("data_folders_before", None)


def validate_settings(settings):
    """Vérifie les réglages."""
    _validate_keys(
        settings,
        ("deb_association_prompted", "deb_association_enabled", "container_idle_stop_seconds"),
        "settings",
    )
    _require_bool(settings.get("deb_association_prompted"), "deb_association_prompted")
    _require_bool(settings.get("deb_association_enabled"), "deb_association_enabled")
    seconds = settings.get("container_idle_stop_seconds")
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        raise StateError("container_idle_stop_seconds must be an integer.")
    if seconds < MIN_IDLE_SECONDS or seconds > MAX_IDLE_SECONDS:
        raise StateError(
            "container_idle_stop_seconds must be between %d and %d seconds."
            % (MIN_IDLE_SECONDS, MAX_IDLE_SECONDS)
        )


def validate_container_record(record):
    """Vérifie un enregistrement de conteneur."""
    _validate_keys(record, ("name", "primary", "image", "order"), "container")
    name = record.get("name")
    if not is_valid_container_name(name):
        raise StateError("Invalid container name: %r" % (name,))
    _require_bool(record.get("primary"), "primary")
    if record["primary"] != is_primary_container(name):
        raise StateError("The primary container must be named %s." % PRIMARY_CONTAINER)
    _require_string(record.get("image"), "image")
    order = record.get("order")
    if isinstance(order, bool) or not isinstance(order, int) or order < 0:
        raise StateError("order must be a non-negative integer.")


def validate_app_record(app, container_names):
    """Vérifie un enregistrement d'application."""
    keys = (
        "id",
        "display_name",
        "package_name",
        "version",
        "architecture",
        "container_name",
        "status",
        "repair_reason",
        "desktop_entry_paths",
        "icon_paths",
        "data_name_hints",
        "installed_at",
        "updated_at",
    )
    _validate_keys(app, keys, "app")
    for key in keys:
        if key not in app:
            raise StateError("Missing application field: %s" % key)
    _require_string(app["id"], "id")
    _require_string(app["display_name"], "display_name")
    try:
        validate_package_name(app["package_name"])
        validate_version(app["version"])
        validate_architecture(app["architecture"])
    except VersionError as error:
        raise StateError(str(error)) from error
    if app["container_name"] not in container_names:
        raise StateError("Unknown application container: %s" % app["container_name"])
    if app["status"] not in STATUSES:
        raise StateError("Invalid application status: %r" % (app["status"],))
    reason = app["repair_reason"]
    if app["status"] == STATUS_OK:
        if reason != "":
            raise StateError("An application in good state must not have a reason.")
    else:
        if reason not in REPAIR_REASONS:
            raise StateError("Invalid repair reason: %r" % (reason,))
    for key in ("desktop_entry_paths", "icon_paths"):
        _require_string_list(app[key], key)
        for path in app[key]:
            if not os.path.isabs(path):
                raise StateError("%s must contain absolute paths." % key)
    _require_string_list(app["data_name_hints"], "data_name_hints")
    _require_string(app["installed_at"], "installed_at")
    _require_string(app["updated_at"], "updated_at")
    if not _TIMESTAMP_RE.match(app["installed_at"]):
        raise StateError("installed_at must be an ISO date.")
    if not _TIMESTAMP_RE.match(app["updated_at"]):
        raise StateError("updated_at must be an ISO date.")


def validate_pending_operation(pending):
    """Vérifie une opération en attente (journal d'opération)."""
    if pending is None:
        return
    allowed = (
        "type",
        "container_name",
        "package_name",
        "step",
        "created_paths",
        "created_containers",
        "target_paths",
        "previous_version",
        "data_paths_to_delete",
        "containers_left",
        "managed_files",
        "started_at",
    )
    _validate_keys(pending, allowed, "pending_operation")
    operation_type = pending.get("type")
    if operation_type not in OPERATION_TYPES:
        raise StateError("Invalid operation type: %r" % (operation_type,))
    for key in ("container_name", "package_name", "step", "previous_version", "started_at"):
        if key in pending:
            _require_string(pending[key], key, allow_empty=True)
    for key in (
        "created_paths",
        "created_containers",
        "target_paths",
        "data_paths_to_delete",
        "containers_left",
        "managed_files",
    ):
        if key in pending:
            _require_string_list(pending[key], key)
    for container in pending.get("created_containers", []) + pending.get("containers_left", []):
        if not is_valid_container_name(container):
            raise StateError("Invalid container name in the journal: %r" % (container,))


def validate_state(state):
    """Vérifie l'état local complet."""
    _validate_keys(state, ("schema_version", "settings", "containers", "apps", "pending_operation"), "state")
    for key in ("schema_version", "settings", "containers", "apps", "pending_operation"):
        if key not in state:
            raise StateError("Missing state field: %s" % key)
    version = state["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise StateError("schema_version must be an integer.")
    if version != STATE_SCHEMA_VERSION:
        raise StateError("Unsupported schema version: %r" % (version,))
    validate_settings(state["settings"])
    if not isinstance(state["containers"], list):
        raise StateError("containers must be a list.")
    if not isinstance(state["apps"], list):
        raise StateError("apps must be a list.")
    container_names = set()
    for container in state["containers"]:
        validate_container_record(container)
        if container["name"] in container_names:
            raise StateError("Duplicate container name: %s" % container["name"])
        container_names.add(container["name"])
    primary_count = sum(1 for container in state["containers"] if container["primary"])
    if primary_count > 1:
        raise StateError("Only one primary container is allowed.")
    app_ids = set()
    for app in state["apps"]:
        validate_app_record(app, container_names)
        if app["id"] in app_ids:
            raise StateError("Duplicate application identifier: %s" % app["id"])
        app_ids.add(app["id"])
    validate_pending_operation(state.get("pending_operation"))


def _write_json_atomic(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=directory, prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def _read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


class StateStore:
    """Lecture et écriture de state.json avec copie .bak et écriture atomique."""

    def __init__(self, data_dir=None):
        self.data_dir = os.path.abspath(data_dir or default_data_dir())
        self.state_path = os.path.join(self.data_dir, STATE_FILE)
        self.backup_path = os.path.join(self.data_dir, BACKUP_FILE)

    def _candidate(self, path):
        """Lit un fichier d'état, en gérant le schéma plus récent."""
        raw = _read_json(path)
        if not isinstance(raw, dict):
            raise StateError("The local state is not a JSON object.")
        _drop_data_folders_before(raw)
        version = raw.get("schema_version")
        if isinstance(version, int) and not isinstance(version, bool):
            if version > STATE_SCHEMA_VERSION:
                return raw, "readonly"
            if version < STATE_SCHEMA_VERSION:
                return raw, "older"
        validate_state(raw)
        return raw, "ok"

    def _restore_backup(self, raw):
        _write_json_atomic(self.state_path, raw)
        if os.path.exists(self.backup_path):
            _write_json_atomic(self.backup_path, raw)

    def _save_backup_of_current(self):
        if not os.path.exists(self.state_path):
            return
        fd, temporary = tempfile.mkstemp(
            dir=self.data_dir, prefix=".state-bak-", suffix=".tmp"
        )
        os.close(fd)
        try:
            shutil.copyfile(self.state_path, temporary)
            try:
                raw = _read_json(temporary)
            except (OSError, ValueError):
                raw = None
            if isinstance(raw, dict):
                _drop_data_folders_before(raw)
                with open(temporary, "w", encoding="utf-8") as handle:
                    json.dump(raw, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
            os.replace(temporary, self.backup_path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def save(self, state):
        """Valide puis écrit l'état local de façon atomique, avec copie .bak."""
        validate_state(state)
        os.makedirs(self.data_dir, exist_ok=True)
        self._save_backup_of_current()
        _write_json_atomic(self.state_path, state)

    def load(self):
        """Charge l'état local avec récupération par .bak et migration."""
        if not os.path.exists(self.state_path):
            if os.path.exists(self.backup_path):
                try:
                    raw, mode = self._candidate(self.backup_path)
                except (OSError, ValueError, StateError):
                    raw = None
                if raw is not None:
                    if mode == "readonly":
                        return StateLoadOutcome(state=raw, status="readonly_newer", readonly=True)
                    if mode == "older":
                        migrated = self._migrate(raw)
                        validate_state(migrated)
                        self.save(migrated)
                        return StateLoadOutcome(state=migrated, status="migrated")
                    self._restore_backup(raw)
                    return StateLoadOutcome(state=raw, status="restored_backup")
                return StateLoadOutcome(state=default_state(), status="empty_lost")
            return StateLoadOutcome(state=default_state(), status="empty_new")

        try:
            raw, mode = self._candidate(self.state_path)
        except (OSError, ValueError, StateError):
            raw = None
            mode = None

        if raw is not None and mode == "readonly":
            return StateLoadOutcome(state=raw, status="readonly_newer", readonly=True)

        if raw is None:
            if os.path.exists(self.backup_path):
                try:
                    backup_raw, backup_mode = self._candidate(self.backup_path)
                except (OSError, ValueError, StateError):
                    backup_raw = None
                if backup_raw is not None and backup_mode == "readonly":
                    return StateLoadOutcome(state=backup_raw, status="readonly_newer", readonly=True)
                if backup_raw is not None and backup_mode == "ok":
                    self._restore_backup(backup_raw)
                    return StateLoadOutcome(state=backup_raw, status="restored_backup")
                if backup_raw is not None and backup_mode == "older":
                    migrated = self._migrate(backup_raw)
                    validate_state(migrated)
                    self.save(migrated)
                    return StateLoadOutcome(state=migrated, status="migrated")
            return StateLoadOutcome(state=default_state(), status="empty_lost")

        if mode == "older":
            # Le save() suivant copie l'ancien state.json en .bak avant d'écrire
            # la version migrée : copie .bak puis migration, comme prévu.
            migrated = self._migrate(raw)
            validate_state(migrated)
            self.save(migrated)
            return StateLoadOutcome(state=migrated, status="migrated")

        return StateLoadOutcome(state=raw, status="ok")

    def _migrate(self, raw):
        """Migre les schémas antérieurs vers le schéma courant."""
        migrated = json.loads(json.dumps(raw))
        version = migrated.get("schema_version", 0)
        if isinstance(version, bool) or not isinstance(version, int):
            raise StateError("Invalid schema version.")
        if version < 1:
            settings = migrated.get("settings")
            if not isinstance(settings, dict):
                settings = {}
            for key, value in default_settings().items():
                settings.setdefault(key, value)
            migrated["settings"] = settings
            migrated.setdefault("containers", [])
            migrated.setdefault("apps", [])
            migrated.setdefault("pending_operation", None)
            migrated["schema_version"] = 1
        return migrated
