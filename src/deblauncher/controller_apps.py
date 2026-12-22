# Fichier réalisé avec une assistance IA.
"""Opérations du contrôleur : orphelins, réglages, désinstallation, réparation et suppression totale."""

import copy
from gettext import gettext as _
import os
import shlex

from deblauncher.controller_common import (
    APP_ID_RE,
    ControllerError,
    RemoveAllPlan,
    UninstallPlan,
    _clean_hints,
    _dedupe,
    _result_ok,
    _result_text,
    _with_warnings,
)
from deblauncher.core.apt import AptError, parse_uninstall_plan
from deblauncher.core.constants import (
    DEBIAN_IMAGE,
    ICONS_DIR_NAME,
    OP_REMOVE_ALL,
    OP_REPAIR_LAUNCHER,
    OP_UNINSTALL,
    PRIMARY_CONTAINER,
    REPAIR_LAUNCHER_PATH_CHANGED,
    REPAIR_RECOVERED,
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
from deblauncher.error_texts import (
    host_error_item_text,
    host_error_text,
    item_error_text,
    technical_detail,
)
from deblauncher.core.state import StateError, clamp_idle_seconds
from deblauncher.core.versions import VersionError, validate_package_name, validate_version


def _app_id_from_exec(exec_value, package):
    """Lit l'identifiant d'application dans la commande d'une entrée de menu."""
    if not isinstance(exec_value, str):
        return package
    try:
        words = shlex.split(exec_value)
    except ValueError:
        return package
    before = []
    for word in words:
        if word == "--":
            break
        before.append(word)
    for index, word in enumerate(before):
        if word == "--app-id":
            if index + 1 >= len(before):
                return package
            candidate = before[index + 1]
            return candidate if APP_ID_RE.fullmatch(candidate) else package
    return package


class AppsMixin:
    def adopt_container(self, container_name):
        """Adopte un conteneur non suivi et reconstruit ses applications.

        Les applications reconstruites passent `needs_repair` avec la raison
        `recovered`. Renvoie `{"container": nom, "apps": [...]}`.
        """
        with self._operation():
            if not is_valid_container_name(container_name):
                raise ControllerError("invalid_argument", _("Invalid container name."))
            tracked = {item.get("name") for item in self.state.get("containers", [])}
            if container_name in tracked:
                raise ControllerError("container_tracked", _("This container is already tracked."))
            if container_name in self._ignored_orphans:
                raise ControllerError("container_ignored", _("This container was ignored for this session."))
            orphan_names = {item.get("name") for item in self._orphans}
            if container_name not in orphan_names:
                raise ControllerError("not_orphan", _("This container is not in the list of orphan containers."))
            info = self._host("container-info", {"name": container_name})
            if not isinstance(info, dict) or not info.get("exists"):
                raise ControllerError("container_missing", _("This container does not exist."))
            if not info.get("has_label"):
                raise ControllerError("container_not_owned", _("This container is not owned by DebLauncher."))
            scan = self._host("scan-desktop-entries", {})
            entries = scan.get("entries", []) if isinstance(scan, dict) else []
            mine = [
                entry for entry in entries
                if isinstance(entry, dict) and entry.get("container") == container_name
            ]
            if not mine:
                raise ControllerError("no_desktop_entries", _("This container has no DebLauncher menu entries."))
            grouped = {}
            order = []
            icons_dir = os.path.normpath(
                os.path.join(self.data_dir, ICONS_DIR_NAME)
            )
            for entry in mine:
                package = entry.get("package")
                version = entry.get("version")
                path = entry.get("path")
                try:
                    validate_package_name(package)
                    validate_version(version)
                except VersionError as error:
                    raise ControllerError("invalid_desktop_entry", _("Invalid menu entry.")) from error
                if not isinstance(path, str) or not os.path.isabs(path):
                    raise ControllerError("invalid_desktop_entry", _("Invalid menu entry path."))
                if package not in grouped:
                    app_id = _app_id_from_exec(entry.get("exec"), package)
                    if APP_ID_RE.fullmatch(app_id) is None:
                        app_id = "app-%s" % len(self.state.get("apps", []))
                    display_name = entry.get("name") or package
                    grouped[package] = {
                        "id": app_id,
                        "display_name": display_name,
                        "version": version,
                        "paths": [],
                        "icons": [],
                    }
                    order.append(package)
                if path not in grouped[package]["paths"]:
                    grouped[package]["paths"].append(path)
                icon = entry.get("icon")
                if isinstance(icon, str) and os.path.isabs(icon):
                    normalized = os.path.normpath(icon)
                    try:
                        under_icons = (
                            os.path.commonpath([normalized, icons_dir]) == icons_dir
                        )
                    except ValueError:
                        under_icons = False
                    if (
                        under_icons
                        and normalized != icons_dir
                        and normalized not in grouped[package]["icons"]
                    ):
                        grouped[package]["icons"].append(normalized)
            timestamp = self._timestamp()
            existing_ids = {item.get("id") for item in self.state.get("apps", [])}
            apps = []
            for package in order:
                group = grouped[package]
                app_id = group["id"]
                base_id = app_id
                suffix = 2
                while app_id in existing_ids:
                    app_id = "%s-%d" % (base_id, suffix)
                    suffix += 1
                existing_ids.add(app_id)
                display_name = group["display_name"]
                hints = _dedupe([package, display_name])
                app = {
                    "id": app_id,
                    "display_name": display_name,
                    "package_name": package,
                    "version": group["version"],
                    "architecture": "unknown",
                    "container_name": container_name,
                    "status": STATUS_NEEDS_REPAIR,
                    "repair_reason": REPAIR_RECOVERED,
                    "desktop_entry_paths": list(group["paths"]),
                    "icon_paths": list(group["icons"]),
                    "data_name_hints": hints,
                    "installed_at": timestamp,
                    "updated_at": timestamp,
                }
                apps.append(app)
            containers = self.state.get("containers", [])
            next_order = max((item.get("order", 0) for item in containers), default=-1) + 1
            containers.append(
                {
                    "name": container_name,
                    "primary": container_name == PRIMARY_CONTAINER,
                    "image": DEBIAN_IMAGE,
                    "order": next_order,
                }
            )
            self.state.setdefault("apps", []).extend(apps)
            self._orphans = [
                item for item in self._orphans
                if item.get("name") != container_name
            ]
            self._save()
            return {"container": container_name, "apps": apps}

    def ignore_container(self, container_name):
        """Retire un conteneur non suivi de la liste pour cette session."""
        if not self._started or self.state is None:
            raise ControllerError("not_started", _("The controller is not started."))
        if not is_valid_container_name(container_name):
            raise ControllerError("invalid_argument", _("Invalid container name."))
        tracked = {item.get("name") for item in self.state.get("containers", [])}
        if container_name in tracked:
            raise ControllerError("container_tracked", _("This container is already tracked."))
        self._ignored_orphans.add(container_name)

    def delete_orphan_container(self, container_name, confirmed=False):
        """Détruit un conteneur non suivi après confirmation explicite."""
        with self._operation():
            if not is_valid_container_name(container_name):
                raise ControllerError("invalid_argument", _("Invalid container name."))
            tracked = {item.get("name") for item in self.state.get("containers", [])}
            if container_name in tracked:
                raise ControllerError("container_tracked", _("This container is already tracked."))
            if container_name in self._ignored_orphans:
                raise ControllerError("container_ignored", _("This container was ignored for this session."))
            if not isinstance(confirmed, bool):
                raise ControllerError("invalid_argument", _("The confirmation must be a boolean."))
            if not confirmed:
                raise ControllerError("confirmation_required", _("Confirm the container deletion."))
            result = self.host.call("destroy-container", {"name": container_name})
            if isinstance(result, dict) and (
                result.get("removed") or result.get("already_absent")
            ):
                self._orphans = [
                    item for item in self._orphans
                    if item.get("name") != container_name
                ]
            return result

    def set_idle_timeout(self, seconds):
        """Borne et enregistre la durée d'inactivité, puis renvoie sa valeur."""
        with self._operation(resume_pending=False):
            if isinstance(seconds, bool) or not isinstance(seconds, int):
                raise ControllerError("invalid_argument", _("The inactivity timeout must be an integer."))
            try:
                clamped = clamp_idle_seconds(seconds)
            except StateError as error:
                raise ControllerError(
                    "invalid_argument",
                    _("Invalid inactivity timeout."),
                ) from error
            self.state["settings"]["container_idle_stop_seconds"] = clamped
            self._save()
            return clamped

    def set_deb_association(self, enabled):
        """Enregistre le choix d'association des `.deb` et l'applique sur l'hôte."""
        with self._operation(resume_pending=False):
            if not isinstance(enabled, bool):
                raise ControllerError("invalid_argument", _("The value must be a boolean."))
            self._host("set-deb-association", {"enabled": enabled})
            self.state["settings"]["deb_association_prompted"] = True
            self.state["settings"]["deb_association_enabled"] = enabled
            self._save()
            return enabled

    def _app_wait_not_running(self, app):
        result = self._host(
            "check-app-running",
            {"container": app["container_name"], "app_id": app["id"]},
        )
        if isinstance(result, dict) and result.get("running"):
            raise ControllerError("app_running", _("Close the application before this operation."))

    def _wait_containers_not_running(self, containers):
        """Refuse l'opération si une référence active utilise un conteneur."""
        for container in containers:
            result = self._host("check-app-running", {"container": container})
            if not isinstance(result, dict):
                continue
            references = result.get("references")
            if not isinstance(references, list):
                references = []
            if not references and not result.get("running"):
                continue
            labels = []
            for reference in references:
                if not isinstance(reference, dict):
                    continue
                app_id = reference.get("app_id") or reference.get("container")
                if isinstance(app_id, str) and app_id and app_id not in labels:
                    labels.append(app_id)
            if not labels:
                labels.append(container)
            detail = ", ".join(labels)
            raise ControllerError(
                "app_running",
                _("Close these applications before you try again: %s.") % detail,
                detail,
            )

    def _find_data_folders(self, hints, reserved, before=None):
        """Interroge l'hôte et renvoie les dossiers de données proposés."""
        result = self._host(
            "find-data-folders",
            {"hints": hints, "reserved": reserved, "before": before},
        )
        folders = result.get("folders", []) if isinstance(result, dict) else []
        if not isinstance(folders, list):
            return []
        return folders

    @staticmethod
    def _folder_paths(folders):
        paths = set()
        for folder in folders:
            if isinstance(folder, dict):
                path = folder.get("path")
                if isinstance(path, str):
                    paths.add(path)
        return paths

    def _uninstall_data_names(self, app):
        """Calcule les indices et les noms réservés d'une désinstallation."""
        hints = _clean_hints(
            list(app.get("data_name_hints") or [])
            + [app.get("package_name"), app.get("display_name")]
        )
        reserved = []
        for other in self.state.get("apps", []):
            if other.get("id") == app.get("id"):
                continue
            reserved.extend(other.get("data_name_hints") or [])
            reserved.append(other.get("package_name"))
            reserved.append(other.get("display_name"))
        return hints, _clean_hints(reserved)

    def _remove_all_data_hints(self):
        hints = []
        for app in self.state.get("apps", []):
            hints.extend(app.get("data_name_hints") or [])
            hints.append(app.get("package_name"))
            hints.append(app.get("display_name"))
        return _clean_hints(hints)

    def _validate_data_paths(self, data_paths, hints, reserved, before=None):
        """Refuse les chemins qui ne sont plus proposés par la recherche."""
        folders = self._find_data_folders(hints, reserved, before)
        allowed = self._folder_paths(folders)
        for path in data_paths:
            if path not in allowed:
                raise ControllerError(
                    "data_path_not_allowed",
                    _("Data path not offered: %s.") % path,
                    str(path),
                )

    def prepare_uninstall(self, app_id):
        """Simule la désinstallation et cherche les dossiers de données.

        Renvoie un `UninstallPlan`, sans rien modifier.
        """
        with self._tracked_containers() as tracker, self._operation():
            self._validate_app_id(app_id)
            app = self._find_app(app_id)
            container = app["container_name"]
            self._app_wait_not_running(app)
            info = self._host("container-info", {"name": container})
            if not isinstance(info, dict) or not info.get("exists"):
                raise ControllerError("container_missing", _("This container does not exist."))
            if not info.get("has_label"):
                raise ControllerError("container_not_owned", _("This container is not owned by DebLauncher."))
            tracker.add(container)
            if not info.get("running"):
                self._host("start-container", {"name": container})
            response = self._host(
                "simulate-uninstall",
                {"container": container, "package": app["package_name"]},
            )
            simulate = response.get("simulate") if isinstance(response, dict) else None
            if not isinstance(simulate, dict) or simulate.get("returncode") != 0:
                raise ControllerError("simulation_failed", _("The uninstall simulation failed."))
            try:
                apt_plan = parse_uninstall_plan(simulate.get("stdout") or "")
            except AptError as error:
                raise ControllerError(
                    "simulation_failed",
                    _("The uninstall simulation lists no package to remove."),
                ) from error
            hints, reserved = self._uninstall_data_names(app)
            before = app.get("data_folders_before")
            folders = self._find_data_folders(hints, reserved, before)
            self._prepared_uninstall = {
                "app_id": app["id"],
                "version": app.get("version"),
                "container": container,
                "hints": list(hints),
                "reserved": list(reserved),
                "before": list(before) if isinstance(before, list) else before,
            }
            return UninstallPlan(
                app_id=app["id"],
                display_name=app.get("display_name", app["package_name"]),
                package=app["package_name"],
                container=container,
                apt_plan=apt_plan,
                data_folders=list(folders),
            )

    def uninstall_app(self, app_id, data_paths_to_delete):
        """Désinstalle une application et supprime les dossiers cochés.

        Renvoie `{"status": "uninstalled" | "partial", "remaining_data_paths": [...],
        "errors": [...], "warnings": [...]}`. Les erreurs d'armement de la
        minuterie sont dans `warnings` et ne changent pas le statut. Le journal
        reste présent si des dossiers, fichiers de menu ou icônes restent.
        """
        errors = []
        warnings = []
        with self._tracked_containers(warnings) as tracker, self._operation():
            self._validate_app_id(app_id)
            app = self._find_app(app_id)
            container = app["container_name"]
            package = app["package_name"]
            data_paths = list(data_paths_to_delete or [])
            snapshot = self._prepared_uninstall
            if snapshot is not None:
                if snapshot.get("app_id") != app_id:
                    raise ControllerError(
                        "state_changed",
                        _("The preparation does not match this application. Start the uninstall again."),
                    )
                if (
                    app.get("version") != snapshot.get("version")
                    or app.get("container_name") != snapshot.get("container")
                ):
                    raise ControllerError(
                        "state_changed",
                        _("The application changed since preparation. Start the uninstall again."),
                    )
                hints = list(snapshot.get("hints") or [])
                reserved = list(snapshot.get("reserved") or [])
                before = snapshot.get("before")
            else:
                hints, reserved = self._uninstall_data_names(app)
                before = app.get("data_folders_before")
            self._validate_data_paths(data_paths, hints, reserved, before)
            self._app_wait_not_running(app)
            info = self._host("container-info", {"name": container})
            if not isinstance(info, dict) or not info.get("exists"):
                raise ControllerError("container_missing", _("This container does not exist."))
            if not info.get("has_label"):
                raise ControllerError("container_not_owned", _("This container is not owned by DebLauncher."))
            self._prepared_uninstall = None
            tracker.add(container)
            if not info.get("running"):
                self._host("start-container", {"name": container})
            managed_paths = (
                list(app.get("desktop_entry_paths") or [])
                + list(app.get("icon_paths") or [])
            )
            pending = self._journal(
                OP_UNINSTALL,
                container_name=container,
                package_name=package,
                data_paths_to_delete=data_paths,
                managed_files=managed_paths,
                step="uninstalling",
            )
            response = self._host(
                "uninstall-package", {"container": container, "package": package}
            )
            if not isinstance(response, dict) or not _result_ok(response.get("remove")):
                raise ControllerError("uninstall_failed", _("The package uninstall failed."))
            for key in ("autoremove", "clean"):
                result = response.get(key)
                if result is not None and not _result_ok(result):
                    item = (
                        _("Dependency cleanup")
                        if key == "autoremove"
                        else _("Package cache cleanup")
                    )
                    text = item_error_text(item, _("The step failed."))
                    detail = _result_text(result)
                    if detail:
                        text = "%s\n%s\n%s" % (
                            text,
                            _("Technical details:"),
                            detail,
                        )
                    errors.append(text)
            managed_files_left = []
            for path in managed_paths:
                try:
                    self.host.call("remove-managed-file", {"path": path})
                except HostBridgeError as error:
                    managed_files_left.append(path)
                    errors.append(host_error_item_text(path, error))
            remaining_data_paths = []
            for path in data_paths:
                try:
                    self.host.call("delete-data-path", {"path": path})
                except HostBridgeError as error:
                    remaining_data_paths.append(path)
                    errors.append(host_error_item_text(path, error))
            self.state["apps"] = [
                item for item in self.state.get("apps", [])
                if item.get("id") != app_id
            ]
            containers_left = []
            remaining_apps = [
                item for item in self.state.get("apps", [])
                if item.get("container_name") == container
            ]
            if not remaining_apps and container != PRIMARY_CONTAINER:
                try:
                    busy = self._container_has_active_references(container)
                except HostBridgeError as error:
                    busy = True
                    busy_message = host_error_item_text(container, error)
                else:
                    busy_message = (
                        _("The secondary container %s is still in use.") % container
                    )
                if busy:
                    containers_left.append(container)
                    errors.append(busy_message)
                    tracker.discard(container)
                    arm_error = self._arm_idle_if_unused(container)
                    if arm_error:
                        warnings.append(arm_error)
                else:
                    try:
                        result = self.host.call("destroy-container", {"name": container})
                        if not isinstance(result, dict) or not (
                            result.get("removed") or result.get("already_absent")
                        ):
                            containers_left.append(container)
                            errors.append(_("The secondary container was not removed."))
                        else:
                            self.state["containers"] = [
                                item for item in self.state.get("containers", [])
                                if item.get("name") != container
                            ]
                            tracker.discard(container)
                    except HostBridgeError as error:
                        containers_left.append(container)
                        errors.append(host_error_item_text(container, error))
            if remaining_data_paths or managed_files_left or containers_left:
                pending["step"] = "cleanup"
                pending["data_paths_to_delete"] = remaining_data_paths
                pending["managed_files"] = managed_files_left
                pending["containers_left"] = containers_left
            else:
                self.state["pending_operation"] = None
            self._save()
            status = (
                "partial" if containers_left or managed_files_left else "uninstalled"
            )
            return _with_warnings(
                {
                    "status": status,
                    "remaining_data_paths": remaining_data_paths,
                    "errors": errors,
                },
                warnings,
            )

    def repair_launcher(self, app_id):
        """Régénère les `.desktop` d'une application `launcher_path_changed`.

        Renvoie `{"status": "repaired", "app": ...}`.
        """
        with self._operation():
            self._validate_app_id(app_id)
            app = self._find_app(app_id)
            paths = list(app.get("desktop_entry_paths") or [])
            if (
                app.get("status") != STATUS_NEEDS_REPAIR
                or app.get("repair_reason") != REPAIR_LAUNCHER_PATH_CHANGED
                or not paths
            ):
                raise ControllerError("repair_not_supported", _("This application cannot be repaired this way."))
            self._app_wait_not_running(app)
            run_script = self.host.run_script
            try:
                validate_stable_run_path(run_script)
            except DesktopError as error:
                raise ControllerError(
                    "repair_failed",
                    _("The launcher path is invalid."),
                ) from error
            prepared = []
            for path in paths:
                result = self._host("read-desktop-entry", {"path": path})
                content = result.get("content") if isinstance(result, dict) else None
                if not isinstance(content, str):
                    raise ControllerError("repair_failed", _("Unreadable .desktop content."))
                try:
                    rewritten = rewrite_launcher_desktop(content, run_script)
                    keys = parse_desktop_keys(rewritten)
                except DesktopError as error:
                    raise ControllerError(
                        "repair_failed",
                        _("The .desktop file could not be rewritten."),
                    ) from error
                if (
                    keys.get("X-DebLauncher-Container") != app["container_name"]
                    or keys.get("X-DebLauncher-Package") != app["package_name"]
                    or keys.get("X-DebLauncher-Version") != app["version"]
                ):
                    raise ControllerError("repair_failed", _("The .desktop file does not match the application."))
                prepared.append((path, rewritten))
            pending = self._journal(
                OP_REPAIR_LAUNCHER,
                container_name=app["container_name"],
                package_name=app["package_name"],
                target_paths=paths,
                step="repairing",
            )
            for path, content in prepared:
                try:
                    self.host.call(
                        "write-desktop-entry", {"path": path, "content": content}
                    )
                except HostBridgeError as error:
                    raise ControllerError(
                        error.code,
                        host_error_text(error.code),
                        technical_detail(error),
                    ) from error
            app["status"] = STATUS_OK
            app["repair_reason"] = ""
            app["updated_at"] = self._timestamp()
            self.state["pending_operation"] = None
            self._save()
            return {"status": "repaired", "app": app}

    def prepare_remove_all(self):
        """Prépare la suppression totale, sans rien supprimer.

        Renvoie un `RemoveAllPlan`.
        """
        with self._operation(resume_pending=False):
            result = self._host("list-labeled-containers", {})
            labeled = result.get("containers", []) if isinstance(result, dict) else []
            if not isinstance(labeled, list):
                labeled = []
            tracked = list(self.state.get("containers", []))
            tracked_names = {item.get("name") for item in tracked}
            untracked = []
            seen = set()
            for entry in labeled:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                if not is_valid_container_name(name) or name in tracked_names or name in seen:
                    continue
                seen.add(name)
                untracked.append(entry)
            target_names = _dedupe(
                [item.get("name") for item in tracked]
                + [entry.get("name") for entry in untracked]
            )
            self._wait_containers_not_running(target_names)
            hints = self._remove_all_data_hints()
            reserved = []
            folders = self._find_data_folders(hints, reserved, None)
            self._prepared_remove_all = {
                "apps": copy.deepcopy(list(self.state.get("apps", []))),
                "containers": copy.deepcopy(tracked),
                "targets": list(target_names),
                "hints": list(hints),
                "reserved": list(reserved),
            }
            data_folders = []
            seen_paths = set()
            for folder in folders:
                if not isinstance(folder, dict):
                    continue
                path = folder.get("path")
                if path in seen_paths:
                    continue
                seen_paths.add(path)
                data_folders.append(folder)
            return RemoveAllPlan(
                apps=list(self.state.get("apps", [])),
                containers=tracked,
                untracked_containers=untracked,
                data_folders=data_folders,
            )

    def remove_all(self, data_paths_to_delete, confirmed=False):
        """Supprime conteneurs, menu, icônes et données cochées.

        Renvoie `{"status": "removed" | "partial", "containers_left": [...],
        "managed_files_left": [...], "data_paths_left": [...], "errors": [...],
        "warnings": [...]}`. Les erreurs d'armement de la minuterie sont dans
        `warnings` et ne changent pas le statut.
        """
        errors = []
        warnings = []
        with self._tracked_containers(warnings) as tracker, self._operation(resume_pending=False):
            if not isinstance(confirmed, bool) or not confirmed:
                raise ControllerError("confirmation_required", _("Confirm the full removal."))
            previous_pending = self.state.get("pending_operation")
            requested_paths = list(data_paths_to_delete or [])
            data_paths = list(requested_paths)
            if isinstance(previous_pending, dict):
                for path in list(previous_pending.get("data_paths_to_delete") or []):
                    if path not in data_paths:
                        data_paths.append(path)
            labeled_result = self._host("list-labeled-containers", {})
            labeled = labeled_result.get("containers", []) if isinstance(labeled_result, dict) else []
            if not isinstance(labeled, list):
                labeled = []
            scan_result = self._host("scan-desktop-entries", {})
            entries = scan_result.get("entries", []) if isinstance(scan_result, dict) else []
            if not isinstance(entries, list):
                entries = []
            tracked = list(self.state.get("containers", []))
            targets = []
            seen_targets = set()
            for item in tracked:
                name = item.get("name")
                if name not in seen_targets:
                    seen_targets.add(name)
                    targets.append(name)
            orphan_names = set()
            for entry in labeled:
                if not isinstance(entry, dict):
                    continue
                name = entry.get("name")
                if not is_valid_container_name(name) or name in seen_targets:
                    continue
                seen_targets.add(name)
                orphan_names.add(name)
                targets.append(name)
            snapshot = self._prepared_remove_all
            if snapshot is not None:
                if (
                    self.state.get("apps", []) != snapshot.get("apps")
                    or self.state.get("containers", []) != snapshot.get("containers")
                    or targets != snapshot.get("targets")
                ):
                    raise ControllerError(
                        "state_changed",
                        _("The applications or containers changed since preparation. Start the full removal again."),
                    )
                hints = list(snapshot.get("hints") or [])
                reserved = list(snapshot.get("reserved") or [])
            else:
                hints = self._remove_all_data_hints()
                reserved = []
            self._validate_data_paths(requested_paths, hints, reserved, None)
            self._prepared_remove_all = None
            self._wait_containers_not_running(targets)
            for name in targets:
                tracker.add(name)
            managed_files = []
            seen_files = set()
            for app in self.state.get("apps", []):
                for path in list(app.get("desktop_entry_paths") or []) + list(app.get("icon_paths") or []):
                    if path not in seen_files:
                        seen_files.add(path)
                        managed_files.append(path)
            for entry in entries:
                if isinstance(entry, dict):
                    path = entry.get("path")
                    if isinstance(path, str) and path not in seen_files:
                        seen_files.add(path)
                        managed_files.append(path)
            if isinstance(previous_pending, dict):
                for path in list(previous_pending.get("managed_files") or []):
                    if path not in seen_files:
                        seen_files.add(path)
                        managed_files.append(path)
            pending = self._journal(
                OP_REMOVE_ALL,
                containers_left=list(targets),
                managed_files=list(managed_files),
                data_paths_to_delete=list(data_paths),
                step="removing",
            )
            containers_left = []
            for name in targets:
                failed_with_error = False
                try:
                    result = self.host.call("destroy-container", {"name": name})
                    success = isinstance(result, dict) and (
                        result.get("removed") or result.get("already_absent")
                    )
                except HostBridgeError as error:
                    success = False
                    failed_with_error = True
                    errors.append(host_error_item_text(name, error))
                if not success:
                    containers_left.append(name)
                    if not failed_with_error:
                        errors.append(_("The container %s was not removed.") % name)
                    continue
                self.state["containers"] = [
                    item for item in self.state.get("containers", [])
                    if item.get("name") != name
                ]
                self._orphans = [
                    item for item in self._orphans
                    if item.get("name") != name
                ]
                tracker.discard(name)
            managed_files_left = []
            for path in managed_files:
                try:
                    self.host.call("remove-managed-file", {"path": path})
                except HostBridgeError as error:
                    managed_files_left.append(path)
                    errors.append(host_error_item_text(path, error))
            data_paths_left = []
            for path in data_paths:
                try:
                    self.host.call("delete-data-path", {"path": path})
                except HostBridgeError as error:
                    data_paths_left.append(path)
                    errors.append(host_error_item_text(path, error))
            self.state["apps"] = []
            if containers_left or managed_files_left or data_paths_left:
                pending["step"] = "cleanup"
                pending["containers_left"] = containers_left
                pending["managed_files"] = managed_files_left
                pending["data_paths_to_delete"] = data_paths_left
            else:
                self.state["pending_operation"] = None
            self._save()
            status = "removed" if not containers_left and not data_paths_left and not errors else "partial"
            return _with_warnings(
                {
                    "status": status,
                    "containers_left": containers_left,
                    "managed_files_left": managed_files_left,
                    "data_paths_left": data_paths_left,
                    "errors": errors,
                },
                warnings,
            )
