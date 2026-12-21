# Fichier réalisé avec une assistance IA.
"""Contrôleur de l'application DebLauncher, sans dépendance à GTK.

Le contrôleur orchestre le cœur métier, l'état local et l'assistant hôte.
L'interface appelle ses méthodes après `startup()`.

Pour les actions qui demandent l'accord de l'utilisateur, `install_deb` et
`update_app` reçoivent un objet `prompts` qui doit fournir :

- `confirm_create_container(container_name, image)` -> bool ;
- `confirm_install_plan(plan)` -> bool ;
- `confirm_no_menu_entry(package, version)` -> bool ;
- `confirm_update_plan(plan)` -> bool.

Le contrôleur orchestre le cœur métier, l'état local et l'assistant hôte.
Les erreurs connues sont présentées à l'interface avec `ControllerError`.
"""

import contextlib
from dataclasses import dataclass
from datetime import datetime, timezone
from gettext import gettext as _
import os
import re
import shutil
import stat
import tempfile

from deblauncher.core.apt import (
    AptError,
    AptPlan,
    classify_apt_error,
    parse_plan,
    parse_uninstall_plan,
)
from deblauncher.core.constants import (
    DEBIAN_IMAGE,
    OP_INSTALL,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_CONTAINER_MISSING,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_MENU_MISSING,
    REPAIR_RECOVERED,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
    is_valid_container_name,
)
from deblauncher.core.desktop import (
    DesktopError,
    parse_desktop_keys,
    rewrite_launcher_desktop,
    validate_stable_run_path,
)
from deblauncher.core.host_bridge import HostBridgeError
from deblauncher.error_texts import host_error_text, item_error_text, technical_detail
from deblauncher.core.locks import (
    OperationBusy,
    OperationLock,
    active_references,
)
from deblauncher.core.state import StateError, clamp_idle_seconds
from deblauncher.core.versions import (
    VersionError,
    architecture_compatible,
    decide_update,
    validate_architecture,
    validate_package_name,
    validate_version,
)

APP_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


def _dedupe(items):
    result = []
    seen = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _clean_hints(values):
    hints = []
    for value in values:
        if not isinstance(value, str):
            continue
        cleaned = value.strip()
        if (
            not cleaned
            or len(cleaned) > 255
            or cleaned in (".", "..")
            or "/" in cleaned
            or "\x00" in cleaned
        ):
            continue
        hints.append(cleaned)
    return _dedupe(hints)


class _ContainerTracker:
    """Liste des conteneurs démarrés ou utilisés pendant une opération."""

    def __init__(self):
        self.names = []

    def add(self, name):
        """Ajoute un conteneur à la liste s'il est valide."""
        if not isinstance(name, str) or not name or name in self.names:
            return
        self.names.append(name)

    def discard(self, name):
        """Retire un conteneur détruit de la liste."""
        if name in self.names:
            self.names.remove(name)


def _with_warnings(result, warnings):
    """Ajoute la liste vivante des avertissements à un résultat d'opération."""
    updated = dict(result)
    updated["warnings"] = warnings
    return updated


def _result_ok(result):
    return isinstance(result, dict) and result.get("returncode") == 0


def _result_text(result):
    if not isinstance(result, dict):
        return ""
    return (str(result.get("stdout") or "") + "\n" + str(result.get("stderr") or "")).strip()


class ControllerError(RuntimeError):
    """Erreur connue du contrôleur, présentable à l'utilisateur."""

    def __init__(self, code, message, detail=""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


@dataclass
class StartupReport:
    """Résultat des vérifications faites à l'ouverture de l'application."""

    state_status: str
    readonly: bool
    apps: list
    orphan_containers: list
    resumed_operation: bool
    show_association_prompt: bool
    unresolved_operation: object = None


@dataclass
class InstallPlan:
    """Plan d'installation affiché avant l'accord de l'utilisateur."""

    app_id: str
    package: str
    version: str
    architecture: str
    container: str
    apt_plan: AptPlan
    has_install_scripts: bool
    has_menu_entry: bool


@dataclass
class UpdatePlan:
    """Plan de mise à jour ou de réinstallation affiché avant accord."""

    app_id: str
    display_name: str
    package: str
    current_version: str
    new_version: str
    architecture: str
    container: str
    apt_plan: AptPlan
    has_install_scripts: bool
    reinstall: bool


@dataclass
class UninstallPlan:
    """Simulation et dossiers de données proposés avant désinstallation."""

    app_id: str
    display_name: str
    package: str
    container: str
    apt_plan: AptPlan
    data_folders: list


@dataclass
class RemoveAllPlan:
    """Résumé affiché avant de supprimer DebLauncher et tout ce qu'il a créé."""

    apps: list
    containers: list
    untracked_containers: list
    data_folders: list


class ControllerBase:
    """Point d'entrée unique de l'interface vers le socle fonctionnel."""

    def __init__(self, store, host, data_dir=None, clock=None):
        self.store = store
        self.host = host
        self.data_dir = data_dir or store.data_dir
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.state = None
        self.readonly = False
        self._started = False
        self._ignored_orphans = set()
        self._orphans = []
        self._prepared_uninstall = None
        self._prepared_remove_all = None
        self._preserved_container_records = set()

    def _timestamp(self):
        return self.clock().isoformat()

    def _ensure_writable(self):
        if self.state is None:
            raise ControllerError("not_started", _("The controller is not started."))
        if self.readonly:
            raise ControllerError(
                "readonly_state",
                _("The local state was written by a newer version of DebLauncher."),
            )

    def _pending_remaining_fields(self, pending):
        """Renvoie les éléments non vides encore inscrits dans le journal."""
        fields = (
            "created_paths",
            "created_containers",
            "managed_files",
            "data_paths_to_delete",
            "containers_left",
            "target_paths",
        )
        remaining = {}
        for field in fields:
            values = pending.get(field)
            if isinstance(values, list) and values:
                remaining[field] = list(values)
        return remaining

    def _pending_remaining_detail(self, pending):
        """Résume les éléments encore inscrits dans un journal d'opération."""
        remaining = self._pending_remaining_fields(pending)
        labels = {
            "created_paths": _("menu files"),
            "managed_files": _("menu files"),
            "target_paths": _("menu files"),
            "created_containers": _("containers"),
            "containers_left": _("containers"),
            "data_paths_to_delete": _("data folders"),
        }
        parts = [
            item_error_text(
                labels.get(field, field),
                ", ".join(str(value) for value in values),
            )
            for field, values in remaining.items()
        ]
        if not parts:
            parts.append(
                _("type %s, step %s")
                % (
                    pending.get("type", _("unknown")),
                    pending.get("step", _("unknown")),
                )
            )
        return " ; ".join(parts)

    def _mark_unresolved_operation(self, pending):
        """Marque l'application concernée quand la reprise reste incomplète."""
        operation_type = pending.get("type")
        if operation_type == OP_UPDATE:
            container = pending.get("container_name", "")
            package = pending.get("package_name", "")
            app = None
            for item in self.state.get("apps", []):
                if (
                    item.get("package_name") == package
                    and item.get("container_name") == container
                ):
                    app = item
                    break
            if app is None:
                for item in self.state.get("apps", []):
                    if item.get("package_name") == package:
                        app = item
                        break
            if app is not None and (
                app.get("status") != STATUS_NEEDS_REPAIR
                or app.get("repair_reason") != REPAIR_UPDATE_INCOMPLETE
            ):
                app["status"] = STATUS_NEEDS_REPAIR
                app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
                return True
        elif operation_type == OP_REPAIR_LAUNCHER:
            paths = set(pending.get("target_paths") or [])
            app = None
            for item in self.state.get("apps", []):
                if paths & set(item.get("desktop_entry_paths") or []):
                    app = item
                    break
            if app is not None and (
                app.get("status") != STATUS_NEEDS_REPAIR
                or app.get("repair_reason") != REPAIR_LAUNCHER_PATH_CHANGED
            ):
                app["status"] = STATUS_NEEDS_REPAIR
                app["repair_reason"] = REPAIR_LAUNCHER_PATH_CHANGED
                return True
        return False

    def _unresolved_operation_report(self, pending):
        """Décrit une opération qui reste dans le journal après la reprise."""
        detail = self._pending_remaining_detail(pending)
        return {
            "type": str(pending.get("type") or ""),
            "step": str(pending.get("step") or ""),
            "message": _("An interrupted operation is still pending: %s.") % detail,
            "remaining": self._pending_remaining_fields(pending),
        }

    @contextlib.contextmanager
    def _operation(self, resume_pending=True):
        self._ensure_writable()
        lock = OperationLock(self.data_dir)
        try:
            lock.acquire()
        except OperationBusy as error:
            raise ControllerError(
                "operation_busy",
                _("An operation is already in progress."),
            ) from error
        try:
            if resume_pending:
                pending = self.state.get("pending_operation")
                if pending is not None:
                    self._resume_pending(pending)
                    pending = self.state.get("pending_operation")
                    if pending is not None:
                        detail = self._pending_remaining_detail(pending)
                        raise ControllerError(
                            "operation_pending",
                            _("An interrupted operation is still pending: %s.")
                            % detail,
                            detail,
                        )
            yield
        finally:
            lock.release()

    def _host(self, command, payload=None):
        try:
            return self.host.call(command, payload or {})
        except HostBridgeError as error:
            raise ControllerError(
                error.code,
                host_error_text(error.code),
                technical_detail(error),
            ) from error

    def _container_has_active_references(self, container):
        """Indique si une référence active utilise le conteneur."""
        result = self.host.call("check-app-running", {"container": container})
        if not isinstance(result, dict):
            return False
        references = result.get("references")
        if isinstance(references, list) and references:
            return True
        return bool(result.get("running"))

    def _arm_idle_if_unused(self, container):
        """Arme la minuterie du conteneur s'il existe et n'a aucune référence.

        Renvoie le message d'erreur si l'armement échoue, sinon None.
        """
        try:
            info = self.host.call("container-info", {"name": container})
            if not isinstance(info, dict) or not info.get("exists"):
                return None
            running = self.host.call("check-app-running", {"container": container})
            if isinstance(running, dict) and running.get("running"):
                return None
            self.host.call("arm-idle-timer", {"container": container})
        except HostBridgeError as error:
            message = (
                _("The automatic stop of container %s could not be scheduled.")
                % container
            )
            detail = technical_detail(error)
            if detail:
                message = "%s\n%s\n%s" % (
                    message,
                    _("Technical details:"),
                    detail,
                )
            return message
        return None

    @contextlib.contextmanager
    def _tracked_containers(self, warnings=None):
        """Suit les conteneurs utilisés et arme leur minuterie en fin d'opération.

        Les erreurs d'armement sont ajoutées à `warnings` si une liste est fournie.
        """
        tracker = _ContainerTracker()
        try:
            yield tracker
        finally:
            for container in list(tracker.names):
                error = self._arm_idle_if_unused(container)
                if error and warnings is not None:
                    warnings.append(error)

    def _save(self):
        self.store.save(self.state)

    def _remove_container_record_if_new(self, name):
        """Retire l'enregistrement d'un conteneur créé par l'opération.

        Un conteneur déjà enregistré avant l'opération garde son
        ContainerRecord, même si le conteneur Podman a été recréé puis
        supprimé.
        """
        if name in self._preserved_container_records:
            return False
        if any(
            app.get("container_name") == name
            for app in self.state.get("apps", [])
        ):
            return False
        self.state["containers"] = [
            item for item in self.state.get("containers", [])
            if item.get("name") != name
        ]
        return True

    def _find_app(self, app_id):
        for app in self.state.get("apps", []):
            if app.get("id") == app_id:
                return app
        raise ControllerError("app_not_found", _("Unknown application: %s") % app_id)

    @staticmethod
    def _validate_app_id(app_id):
        if not isinstance(app_id, str) or APP_ID_RE.fullmatch(app_id) is None:
            raise ControllerError("invalid_argument", _("Invalid application identifier."))

    def _work_dir(self):
        path = os.path.join(self.data_dir, "work")
        os.makedirs(path, exist_ok=True)
        return path

    def _validate_source(self, source_path):
        if not isinstance(source_path, str) or not source_path:
            raise ControllerError("invalid_deb", _("Invalid .deb file."))
        try:
            info = os.lstat(source_path)
        except OSError as error:
            raise ControllerError(
                "invalid_deb",
                _("The .deb file was not found."),
            ) from error
        if not stat.S_ISREG(info.st_mode):
            raise ControllerError(
                "invalid_deb", _("The .deb file must be a regular file.")
            )
        if info.st_mode & 0o444 == 0 or not os.access(source_path, os.R_OK):
            raise ControllerError("invalid_deb", _("The .deb file is not readable."))

    def _copy_to_work(self, source_path):
        work_dir = self._work_dir()
        fd, temporary = tempfile.mkstemp(dir=work_dir, prefix="install-", suffix=".deb")
        os.close(fd)
        try:
            shutil.copyfile(source_path, temporary)
        except OSError as error:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise ControllerError(
                "invalid_deb",
                _("The .deb file could not be copied."),
            ) from error
        return temporary

    def _cleanup_work(self, temporary=None):
        if temporary:
            try:
                self.host.call("remove-temp-deb", {"path": temporary})
            except Exception:
                pass
            try:
                os.unlink(temporary)
            except OSError:
                pass
        work_dir = os.path.join(self.data_dir, "work")
        try:
            names = os.listdir(work_dir)
        except OSError:
            return
        for name in names:
            try:
                os.unlink(os.path.join(work_dir, name))
            except OSError:
                pass

    def _journal(self, operation_type, **fields):
        pending = {"type": operation_type, "step": "running", "started_at": self._timestamp()}
        pending.update(fields)
        self.state["pending_operation"] = pending
        self._save()
        return pending

    def check_prerequisites(self):
        """Interroge l'hôte et renvoie le résultat de `check-prerequisites`."""
        return self.host.call("check-prerequisites", {})

    def _refresh_orphans(self):
        try:
            result = self.host.call("list-labeled-containers", {})
        except HostBridgeError:
            result = {"containers": []}
        entries = result.get("containers", []) if isinstance(result, dict) else []
        try:
            scan = self.host.call("scan-desktop-entries", {})
        except HostBridgeError:
            scan = None
        scan_entries = scan.get("entries") if isinstance(scan, dict) else None
        containers_with_entries = None
        if isinstance(scan_entries, list):
            containers_with_entries = set()
            for item in scan_entries:
                if not isinstance(item, dict):
                    continue
                container = item.get("container")
                if isinstance(container, str) and container:
                    containers_with_entries.add(container)
        tracked = {item.get("name") for item in self.state.get("containers", [])}
        orphans = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            if not is_valid_container_name(name) or name in tracked or name in seen:
                continue
            seen.add(name)
            orphan = dict(entry)
            orphan["adoptable"] = (
                True
                if containers_with_entries is None
                else name in containers_with_entries
            )
            orphans.append(orphan)
        orphans.sort(key=lambda item: item.get("name", ""))
        self._orphans = orphans

    def _entry_uses_current_path(self, entry):
        run_script = self.host.run_script
        try_exec = entry.get("try_exec") or ""
        exec_value = entry.get("exec") or ""
        return try_exec == run_script and (
            exec_value == run_script or exec_value.startswith(run_script + " ")
        )

    def _reconcile_apps(self):
        apps = self.state.get("apps", [])
        if not apps:
            return False
        try:
            scan = self.host.call("scan-desktop-entries", {})
        except HostBridgeError:
            return False
        entries = scan.get("entries", []) if isinstance(scan, dict) else []
        if not isinstance(entries, list):
            entries = []
        info_cache = {}
        icons_dir = os.path.normpath(os.path.join(self.data_dir, "icons"))
        changed = False
        for app in apps:
            if app.get("status") != STATUS_OK:
                continue
            container = app.get("container_name", "")
            if container not in info_cache:
                try:
                    info_cache[container] = self.host.call("container-info", {"name": container})
                except HostBridgeError:
                    continue
            info = info_cache[container]
            reason = ""
            if not isinstance(info, dict) or not info.get("exists"):
                reason = REPAIR_CONTAINER_MISSING
            else:
                expected = list(app.get("desktop_entry_paths") or [])
                missing = False
                old_path = False
                if expected:
                    for path in expected:
                        candidates = [
                            entry for entry in entries
                            if isinstance(entry, dict)
                            and entry.get("path") == path
                            and entry.get("container") == container
                            and entry.get("package") == app.get("package_name")
                            and entry.get("version") == app.get("version")
                        ]
                        usable = [
                            entry for entry in candidates
                            if entry.get("try_exec") and entry.get("exec")
                        ]
                        if not usable:
                            missing = True
                            continue
                        if not any(self._entry_uses_current_path(entry) for entry in usable):
                            old_path = True
                for icon in app.get("icon_paths") or []:
                    if not isinstance(icon, str):
                        continue
                    normalized = os.path.normpath(icon)
                    try:
                        under_icons = (
                            os.path.commonpath([normalized, icons_dir]) == icons_dir
                        )
                    except ValueError:
                        under_icons = False
                    if under_icons and not os.path.isfile(normalized):
                        missing = True
                if missing:
                    reason = REPAIR_MENU_MISSING
                elif old_path:
                    reason = REPAIR_LAUNCHER_PATH_CHANGED
            if reason:
                app["status"] = STATUS_NEEDS_REPAIR
                app["repair_reason"] = reason
                changed = True
        return changed

    def startup(self):
        """Charge l'état, reprend une opération interrompue et réconcilie l'état.

        Renvoie un `StartupReport`. Aucun conteneur n'est démarré.
        """
        outcome = self.store.load()
        self.state = outcome.state
        self.readonly = bool(outcome.readonly)
        self._started = True
        self._ignored_orphans = set()
        self._orphans = []
        if self.readonly:
            return StartupReport(
                state_status=outcome.status,
                readonly=True,
                apps=[],
                orphan_containers=[],
                resumed_operation=False,
                show_association_prompt=False,
            )
        resumed = False
        pending = self.state.get("pending_operation")
        if pending is not None:
            resumed = True
            self._resume_pending(pending)
        pending = self.state.get("pending_operation")
        unresolved_operation = None
        changed = False
        if pending is not None:
            if self._mark_unresolved_operation(pending):
                changed = True
            unresolved_operation = self._unresolved_operation_report(pending)
        active_references(self.data_dir)
        self._refresh_orphans()
        if self._reconcile_apps():
            changed = True
        if changed:
            self._save()
        self._cleanup_work()
        prompt = not bool(self.state["settings"].get("deb_association_prompted"))
        return StartupReport(
            state_status=outcome.status,
            readonly=False,
            apps=list(self.state.get("apps", [])),
            orphan_containers=self.list_orphan_containers(),
            resumed_operation=resumed,
            show_association_prompt=prompt,
            unresolved_operation=unresolved_operation,
        )

    def list_apps(self):
        """Renvoie les applications suivies, après `startup()`."""
        if not self._started or self.state is None:
            return []
        return list(self.state.get("apps", []))

    def list_orphan_containers(self):
        """Renvoie les conteneurs DebLauncher non suivis et non ignorés."""
        if not self._started or self.readonly:
            return []
        return [
            item for item in self._orphans
            if item.get("name") not in self._ignored_orphans
        ]

    def _resume_pending(self, pending):
        operation_type = pending.get("type")
        with self._tracked_containers() as tracker:
            if operation_type == OP_INSTALL:
                self._resume_install(pending, tracker)
            elif operation_type == OP_UPDATE:
                self._resume_update(pending, tracker)
            elif operation_type == OP_UNINSTALL:
                self._resume_uninstall(pending, tracker)
            elif operation_type == OP_REMOVE_ALL:
                self._resume_remove_all(pending, tracker)
            elif operation_type == OP_REPAIR_LAUNCHER:
                self._resume_repair_launcher(pending)

    def _resume_install(self, pending, tracker=None):
        container = pending.get("container_name", "")
        package = pending.get("package_name", "")
        paths = list(pending.get("created_paths") or [])
        containers = list(pending.get("created_containers") or [])
        if not is_valid_container_name(container) and not containers:
            return
        if tracker is not None:
            tracker.add(container)
            for name in containers:
                tracker.add(name)
        if package:
            if not is_valid_container_name(container):
                return
            try:
                status = self.host.call(
                    "package-status", {"container": container, "package": package}
                )
            except HostBridgeError as error:
                if error.code != "container_missing":
                    return
                if container in containers:
                    containers.remove(container)
                    pending["created_containers"] = containers
                    self._remove_container_record_if_new(container)
                    self._orphans = [
                        item for item in self._orphans
                        if item.get("name") != container
                    ]
                    if tracker is not None:
                        tracker.discard(container)
            else:
                if not isinstance(status, dict):
                    return
                returncode = status.get("returncode")
                if returncode != 0:
                    absent = (
                        returncode == 1
                        and status.get("installed") is False
                        and status.get("status") == ""
                    )
                    if not absent:
                        return
                raw_status = str(status.get("status") or "")
                present = (
                    returncode == 0
                    and (
                        bool(status.get("installed"))
                        or "half-installed" in raw_status
                        or "unpacked" in raw_status
                    )
                )
                if present:
                    try:
                        repair = self.host.call(
                            "repair-dpkg", {"container": container, "package": package}
                        )
                    except HostBridgeError:
                        return
                    repaired = repair.get("status") if isinstance(repair, dict) else None
                    if not isinstance(repaired, dict) or repaired.get("returncode") != 0:
                        return
                    try:
                        response = self.host.call(
                            "uninstall-package", {"container": container, "package": package}
                        )
                    except HostBridgeError:
                        return
                    if not isinstance(response, dict) or not _result_ok(response.get("remove")):
                        return
        remaining_paths = []
        attempted_paths = set()
        for path in paths:
            attempted_paths.add(path)
            try:
                result = self.host.call("remove-managed-file", {"path": path})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if not success:
                remaining_paths.append(path)
        if is_valid_container_name(container) and package:
            referenced = set()
            for app in self.state.get("apps", []):
                for key in ("desktop_entry_paths", "icon_paths"):
                    values = app.get(key)
                    if isinstance(values, list):
                        referenced.update(values)
            try:
                scan = self.host.call("scan-desktop-entries", {})
            except HostBridgeError:
                scan = None
            entries = scan.get("entries", []) if isinstance(scan, dict) else []
            if not isinstance(entries, list):
                entries = []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                path = entry.get("path")
                if not isinstance(path, str) or not os.path.isabs(path):
                    continue
                if (
                    entry.get("container") != container
                    or entry.get("package") != package
                ):
                    continue
                if path in referenced or path in attempted_paths:
                    continue
                attempted_paths.add(path)
                try:
                    result = self.host.call("remove-managed-file", {"path": path})
                    success = isinstance(result, dict) and (
                        result.get("removed") or result.get("already_absent")
                    )
                except HostBridgeError:
                    success = False
                if not success:
                    remaining_paths.append(path)
        remaining_containers = []
        for name in containers:
            try:
                result = self.host.call("destroy-container", {"name": name})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if not success:
                remaining_containers.append(name)
                continue
            self._remove_container_record_if_new(name)
            self._orphans = [
                item for item in self._orphans
                if item.get("name") != name
            ]
            if tracker is not None:
                tracker.discard(name)
        if remaining_paths or remaining_containers:
            pending["created_paths"] = remaining_paths
            pending["created_containers"] = remaining_containers
            self._save()
            return
        self.state["pending_operation"] = None
        self._save()

    def _menu_matches_version(self, app, version):
        expected = list(app.get("desktop_entry_paths") or [])
        if not expected:
            return True
        try:
            scan = self.host.call("scan-desktop-entries", {})
        except HostBridgeError:
            return False
        entries = scan.get("entries", []) if isinstance(scan, dict) else []
        if not isinstance(entries, list):
            return False
        for path in expected:
            candidates = [
                entry for entry in entries
                if isinstance(entry, dict)
                and entry.get("path") == path
                and entry.get("container") == app.get("container_name")
                and entry.get("package") == app.get("package_name")
                and entry.get("version") == version
                and entry.get("try_exec")
                and entry.get("exec")
            ]
            if not any(self._entry_uses_current_path(entry) for entry in candidates):
                return False
        return True

    def _resume_update(self, pending, tracker=None):
        container = pending.get("container_name", "")
        package = pending.get("package_name", "")
        if not is_valid_container_name(container) or not package:
            return
        if tracker is not None:
            tracker.add(container)
        try:
            repair = self.host.call(
                "repair-dpkg", {"container": container, "package": package}
            )
        except HostBridgeError:
            return
        status = repair.get("status") if isinstance(repair, dict) else None
        if not isinstance(status, dict) or status.get("returncode") != 0:
            return
        app = None
        for item in self.state.get("apps", []):
            if (
                item.get("package_name") == package
                and item.get("container_name") == container
            ):
                app = item
                break
        if app is None:
            for item in self.state.get("apps", []):
                if item.get("package_name") == package:
                    app = item
                    break
        raw_status = str(status.get("status") or "")
        installed = bool(status.get("installed")) and raw_status == "install ok installed"
        if app is not None:
            if installed:
                installed_version = str(status.get("version") or "")
                if installed_version and installed_version != app.get("version"):
                    try:
                        validate_version(installed_version)
                    except VersionError:
                        app["status"] = STATUS_NEEDS_REPAIR
                        app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
                    else:
                        app["version"] = installed_version
                        if self._menu_matches_version(app, installed_version):
                            app["status"] = STATUS_OK
                            app["repair_reason"] = ""
                        else:
                            app["status"] = STATUS_NEEDS_REPAIR
                            app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
                elif app.get("status") != STATUS_NEEDS_REPAIR:
                    app["status"] = STATUS_OK
                    app["repair_reason"] = ""
            else:
                app["status"] = STATUS_NEEDS_REPAIR
                app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
                version = str(status.get("version") or "")
                if version:
                    try:
                        validate_version(version)
                        app["version"] = version
                    except VersionError:
                        pass
        self.state["pending_operation"] = None
        self._save()

    def _resume_uninstall(self, pending, tracker=None):
        container = pending.get("container_name", "")
        package = pending.get("package_name", "")
        if not is_valid_container_name(container) or not package:
            return
        if tracker is not None:
            tracker.add(container)
            for name in list(pending.get("containers_left") or []):
                tracker.add(name)
        try:
            response = self.host.call(
                "uninstall-package", {"container": container, "package": package}
            )
        except HostBridgeError:
            return
        if not isinstance(response, dict) or not _result_ok(response.get("remove")):
            try:
                status = self.host.call(
                    "package-status", {"container": container, "package": package}
                )
            except HostBridgeError:
                return
            absent = (
                isinstance(status, dict)
                and status.get("returncode") == 1
                and status.get("installed") is False
                and status.get("status") == ""
            )
            if not absent:
                return
        app = None
        for item in self.state.get("apps", []):
            if (
                item.get("package_name") == package
                and item.get("container_name") == container
            ):
                app = item
                break
        managed_files = list(pending.get("managed_files") or [])
        if app is not None:
            for path in list(app.get("desktop_entry_paths") or []) + list(app.get("icon_paths") or []):
                if path not in managed_files:
                    managed_files.append(path)
        left_files = []
        for path in managed_files:
            try:
                self.host.call("remove-managed-file", {"path": path})
            except HostBridgeError:
                left_files.append(path)
        data_paths = list(pending.get("data_paths_to_delete") or [])
        remaining = []
        for path in data_paths:
            try:
                self.host.call("delete-data-path", {"path": path})
            except HostBridgeError:
                remaining.append(path)
        self.state["apps"] = [
            item for item in self.state.get("apps", [])
            if not (
                item.get("package_name") == package
                and item.get("container_name") == container
            )
        ]
        left_containers = []
        for name in list(pending.get("containers_left") or []):
            try:
                busy = self._container_has_active_references(name)
            except HostBridgeError:
                busy = True
            if busy:
                left_containers.append(name)
                continue
            try:
                result = self.host.call("destroy-container", {"name": name})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if success:
                self.state["containers"] = [
                    item for item in self.state.get("containers", [])
                    if item.get("name") != name
                ]
                self._orphans = [
                    item for item in self._orphans
                    if item.get("name") != name
                ]
                if tracker is not None:
                    tracker.discard(name)
            else:
                left_containers.append(name)
        if left_files or remaining or left_containers:
            pending["managed_files"] = left_files
            pending["data_paths_to_delete"] = remaining
            if left_containers:
                pending["containers_left"] = left_containers
            else:
                pending.pop("containers_left", None)
        else:
            self.state["pending_operation"] = None
        self._save()

    def _resume_remove_all(self, pending, tracker=None):
        containers = list(pending.get("containers_left") or [])
        managed_files = list(pending.get("managed_files") or [])
        data_paths = list(pending.get("data_paths_to_delete") or [])
        if tracker is not None:
            for name in containers:
                tracker.add(name)
        left_containers = []
        for name in containers:
            try:
                result = self.host.call("destroy-container", {"name": name})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if not success:
                left_containers.append(name)
                continue
            self.state["containers"] = [
                item for item in self.state.get("containers", [])
                if item.get("name") != name
            ]
            self._orphans = [
                item for item in self._orphans
                if item.get("name") != name
            ]
            if tracker is not None:
                tracker.discard(name)
        left_files = []
        for path in managed_files:
            try:
                self.host.call("remove-managed-file", {"path": path})
            except HostBridgeError:
                left_files.append(path)
        left_paths = []
        for path in data_paths:
            try:
                self.host.call("delete-data-path", {"path": path})
            except HostBridgeError:
                left_paths.append(path)
        self.state["apps"] = []
        if left_containers or left_files or left_paths:
            pending["containers_left"] = left_containers
            pending["managed_files"] = left_files
            pending["data_paths_to_delete"] = left_paths
        else:
            self.state["pending_operation"] = None
        self._save()

    def _resume_repair_launcher(self, pending):
        paths = list(pending.get("target_paths") or [])
        app = None
        for item in self.state.get("apps", []):
            if set(paths) & set(item.get("desktop_entry_paths") or []):
                app = item
                break
        run_script = self.host.run_script
        try:
            validate_stable_run_path(run_script)
        except DesktopError:
            return
        prepared = []
        for path in paths:
            try:
                result = self.host.call("read-desktop-entry", {"path": path})
            except HostBridgeError:
                return
            content = result.get("content") if isinstance(result, dict) else None
            if not isinstance(content, str):
                return
            try:
                rewritten = rewrite_launcher_desktop(content, run_script)
                keys = parse_desktop_keys(rewritten)
            except DesktopError:
                return
            if app is not None and (
                keys.get("X-DebLauncher-Container") != app.get("container_name")
                or keys.get("X-DebLauncher-Package") != app.get("package_name")
                or keys.get("X-DebLauncher-Version") != app.get("version")
            ):
                return
            prepared.append((path, rewritten))
        for path, content in prepared:
            try:
                self.host.call("write-desktop-entry", {"path": path, "content": content})
            except HostBridgeError:
                return
        if app is not None and app.get("repair_reason") == REPAIR_LAUNCHER_PATH_CHANGED:
            app["status"] = STATUS_OK
            app["repair_reason"] = ""
            app["updated_at"] = self._timestamp()
        self.state["pending_operation"] = None
        self._save()
