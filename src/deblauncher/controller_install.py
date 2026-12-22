# Fichier réalisé avec une assistance IA.
"""Installation et mise à jour des applications dans le contrôleur."""

from gettext import gettext as _
import os

from deblauncher.controller_common import (
    ControllerError,
    InstallPlan,
    UpdatePlan,
    _clean_hints,
    _dedupe,
    _result_ok,
    _result_text,
    _with_warnings,
)
from deblauncher.core.apt import classify_apt_error, parse_plan, parse_sizes
from deblauncher.core.constants import (
    DEBIAN_IMAGE,
    MIN_FREE_DISK_BYTES,
    OP_INSTALL,
    OP_UPDATE,
    PRIMARY_CONTAINER,
    REPAIR_UPDATE_INCOMPLETE,
    STATUS_NEEDS_REPAIR,
    STATUS_OK,
)
from deblauncher.core.host_bridge import HostBridgeError
from deblauncher.error_texts import host_error_text, technical_detail
from deblauncher.core.versions import (
    VersionError,
    architecture_compatible,
    compare_versions,
    decide_update,
    validate_architecture,
    validate_package_name,
    validate_version,
)


def _base_libraries_warning(response):
    """Renvoie l'avertissement si les bibliothèques audio de base ont échoué."""
    if not isinstance(response, dict):
        return None
    base = response.get("base_libraries")
    if not isinstance(base, dict):
        return None
    result = base.get("result")
    if result is None or _result_ok(result):
        return None
    message = _("The basic audio libraries could not be installed in the container. Some applications may not start or have no sound.")
    detail = ""
    if isinstance(result, dict):
        raw_detail = result.get("stderr")
        if isinstance(raw_detail, str):
            detail = raw_detail.replace("\x00", "").strip()
    if len(detail) > 500:
        detail = detail[-500:].strip()
    if detail:
        message = "%s\n%s\n%s" % (
            message,
            _("Technical details:"),
            detail,
        )
    return message


class InstallMixin:
    def _list_data_folders(self):
        """Relève les dossiers XDG avant une installation neuve, sans bloquer."""
        try:
            result = self._host("list-data-folders", {})
        except ControllerError:
            return None
        if not isinstance(result, dict) or result.get("too_many"):
            return None
        paths = result.get("paths")
        if not isinstance(paths, list):
            return None
        if not all(isinstance(path, str) and os.path.isabs(path) for path in paths):
            return None
        return list(paths)

    def _check_disk_space(self):
        """Refuse la création d'un conteneur si l'espace libre est trop faible."""
        result = self._host("check-disk-space", {})
        free_bytes = result.get("free_bytes") if isinstance(result, dict) else None
        if (
            isinstance(free_bytes, bool)
            or not isinstance(free_bytes, (int, float))
            or free_bytes < 0
        ):
            raise ControllerError(
                "host_error",
                _("The Podman storage disk space could not be checked."),
            )
        if free_bytes < MIN_FREE_DISK_BYTES:
            raise ControllerError(
                "disk_full",
                _("Not enough disk space to create a container."),
                _("Free space: %d bytes, minimum: %d bytes.")
                % (int(free_bytes), MIN_FREE_DISK_BYTES),
            )

    def _clean_container(self, container):
        """Lance apt-get clean si le conteneur existe encore, sans bloquer."""
        if not isinstance(container, str) or not container:
            return
        try:
            info = self.host.call("container-info", {"name": container})
            if not isinstance(info, dict) or not info.get("exists"):
                return
            self.host.call("apt-clean", {"container": container})
        except Exception:
            pass

    def _discard_new_container(self, names, tracker=None):
        if isinstance(names, str):
            names = [names]
        names = list(names)
        failed = []
        for name in names:
            try:
                result = self.host.call("destroy-container", {"name": name})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if not success:
                failed.append(name)
                continue
            self._remove_container_record_if_new(name)
            self._orphans = [
                item for item in self._orphans
                if item.get("name") != name
            ]
            if tracker is not None:
                tracker.discard(name)
        pending = self.state.get("pending_operation")
        if isinstance(pending, dict) and pending.get("type") == OP_INSTALL:
            remaining = [
                name for name in (pending.get("created_containers") or [])
                if name not in names or name in failed
            ]
            for name in failed:
                if name not in remaining:
                    remaining.append(name)
            if remaining:
                pending["created_containers"] = remaining
                if (
                    pending.get("container_name") in names
                    and pending.get("container_name") not in failed
                ):
                    pending["container_name"] = remaining[0]
            else:
                self.state["pending_operation"] = None
        self._save()
        return failed

    def _create_new_container(self, name, package="", prior_created=None):
        created_containers = list(prior_created or []) + [name]
        self._journal(
            OP_INSTALL,
            container_name=name,
            package_name=package,
            step="creating",
            created_paths=[],
            created_containers=created_containers,
        )
        try:
            self.host.call(
                "create-container", {"name": name, "image": DEBIAN_IMAGE}
            )
        except HostBridgeError as error:
            try:
                self.host.call("destroy-container", {"name": name})
            except Exception:
                pass
            self.state["pending_operation"] = None
            self._save()
            raise ControllerError(
                error.code,
                host_error_text(error.code),
                technical_detail(error),
            ) from error
        containers = self.state.get("containers", [])
        existing_record = any(
            item.get("name") == name for item in containers
        )
        if existing_record:
            self._preserved_container_records.add(name)
        else:
            next_order = (
                max((item.get("order", 0) for item in containers), default=-1)
                + 1
            )
            containers.append(
                {
                    "name": name,
                    "primary": name == PRIMARY_CONTAINER,
                    "image": DEBIAN_IMAGE,
                    "order": next_order,
                }
            )
        self._save()
        try:
            self.host.call("start-container", {"name": name})
        except HostBridgeError as error:
            try:
                self.host.call("destroy-container", {"name": name})
            except Exception:
                pass
            self._remove_container_record_if_new(name)
            self.state["pending_operation"] = None
            self._save()
            raise ControllerError(
                error.code,
                host_error_text(error.code),
                technical_detail(error),
            ) from error
        return name

    def _plan_removes_tracked_app(self, plan):
        """Indique si la simulation retire une application suivie."""
        removed = {
            entry.name
            for entry in getattr(plan, "removes", None) or []
        }
        if not removed:
            return False
        return any(
            app.get("package_name") in removed
            for app in self.state.get("apps", [])
        )

    def _simulate_install(self, container, path, reinstall=False):
        payload = {"container": container, "path": path}
        if reinstall:
            payload["reinstall"] = True
        try:
            response = self.host.call("simulate-install", payload)
        except HostBridgeError as error:
            raise ControllerError(
                error.code,
                host_error_text(error.code),
                technical_detail(error),
            ) from error
        if not isinstance(response, dict):
            raise ControllerError("simulation_failed", _("Invalid simulation response."))
        update = response.get("update")
        simulate = response.get("simulate")
        if not _result_ok(update) or not isinstance(simulate, dict):
            raise ControllerError("simulation_failed", _("The APT simulation failed."))
        if simulate.get("returncode") != 0:
            text = _result_text(simulate)
            if text and classify_apt_error(text) == "conflict":
                return None
            raise ControllerError("simulation_failed", _("The APT simulation failed."), text)
        try:
            plan = parse_plan(simulate.get("stdout") or "")
        except Exception as error:
            raise ControllerError("simulation_failed", _("Unreadable simulation output.")) from error
        sizes = response.get("sizes")
        if (
            (not plan.download_size or not plan.disk_space)
            and isinstance(sizes, dict)
        ):
            download_size, disk_space, freed = parse_sizes(
                sizes.get("stdout") or ""
            )
            if not plan.download_size:
                plan.download_size = download_size
            if not plan.disk_space:
                plan.disk_space = disk_space
                plan.disk_space_freed = freed
        return plan

    def _install_menu_entry(self, container, package, version, app_id):
        payload = {
            "container": container,
            "package": package,
            "version": version,
            "app_id": app_id,
            "stable_run_path": self.host.run_script,
        }
        try:
            result = self.host.call("install-menu-entry", payload)
        except HostBridgeError as error:
            raise ControllerError(
                error.code,
                host_error_text(error.code),
                technical_detail(error),
            ) from error
        if not isinstance(result, dict):
            raise ControllerError("menu_failed", _("Invalid menu entry response."))
        has_menu = result.get("has_menu_entry")
        desktop_paths = result.get("desktop_paths") or []
        icon_paths = result.get("icon_paths") or []
        if has_menu and not desktop_paths:
            raise ControllerError("menu_failed", _("The menu entry is incomplete."))
        return {
            "desktop_paths": list(desktop_paths),
            "icon_paths": list(icon_paths),
            "display_name": result.get("display_name") or package,
            "hints": list(result.get("hints") or [package]),
        }

    def _rollback_install(self, container, package, new_containers, code, message, tracker=None):
        cleanup_ok = True
        pending = self.state.get("pending_operation")
        created_paths = (
            list(pending.get("created_paths") or [])
            if isinstance(pending, dict)
            else []
        )
        status = None
        try:
            status = self.host.call(
                "package-status", {"container": container, "package": package}
            )
        except HostBridgeError:
            status = None
        present = False
        intact = False
        if isinstance(status, dict) and status.get("returncode") == 0:
            raw = str(status.get("status") or "")
            present = bool(status.get("installed")) or "half-installed" in raw or "unpacked" in raw
            intact = bool(status.get("installed")) and raw == "install ok installed"
        if present:
            if not intact:
                try:
                    self.host.call(
                        "repair-dpkg", {"container": container, "package": package}
                    )
                except HostBridgeError:
                    pass
            try:
                response = self.host.call(
                    "uninstall-package", {"container": container, "package": package}
                )
                if not isinstance(response, dict) or not _result_ok(response.get("remove")):
                    cleanup_ok = False
            except HostBridgeError:
                cleanup_ok = False
        remaining_paths = []
        for path in created_paths:
            try:
                result = self.host.call("remove-managed-file", {"path": path})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if not success:
                remaining_paths.append(path)
        if remaining_paths:
            cleanup_ok = False
        if isinstance(new_containers, str):
            new_containers = [new_containers]
        new_list = list(new_containers or [])
        remaining_new = []
        for new_container in new_list:
            try:
                result = self.host.call("destroy-container", {"name": new_container})
                success = isinstance(result, dict) and (
                    result.get("removed") or result.get("already_absent")
                )
            except HostBridgeError:
                success = False
            if success:
                self._remove_container_record_if_new(new_container)
                self._orphans = [
                    item for item in self._orphans
                    if item.get("name") != new_container
                ]
                if tracker is not None:
                    tracker.discard(new_container)
            else:
                cleanup_ok = False
                remaining_new.append(new_container)
        if new_list and not remaining_new and not remaining_paths:
            cleanup_ok = True
        if cleanup_ok:
            self.state["pending_operation"] = None
        elif isinstance(pending, dict):
            pending["created_paths"] = remaining_paths
            if new_list:
                pending["created_containers"] = remaining_new
        try:
            self._save()
        except Exception:
            pass
        raise ControllerError(code, message)

    def _rollback_update(
        self,
        app,
        container,
        package,
        new_version,
        code,
        message,
        previous_status=None,
        previous_reason="",
    ):
        pending = self.state.get("pending_operation")
        previous_version = (
            pending.get("previous_version")
            if isinstance(pending, dict)
            else None
        )
        if not isinstance(previous_version, str) or not previous_version:
            previous_version = app.get("version")
        try:
            self.host.call(
                "package-status", {"container": container, "package": package}
            )
        except HostBridgeError:
            pass
        status_after = None
        try:
            repair = self.host.call(
                "repair-dpkg", {"container": container, "package": package}
            )
            if isinstance(repair, dict):
                status_after = repair.get("status")
        except HostBridgeError:
            status_after = None

        def intact(status):
            return (
                isinstance(status, dict)
                and status.get("returncode") == 0
                and str(status.get("status") or "") == "install ok installed"
                and str(status.get("version") or "") == str(previous_version)
            )

        if intact(status_after):
            if previous_status is None:
                previous_status = app.get("status", STATUS_OK)
            app["status"] = previous_status
            app["repair_reason"] = previous_reason
        else:
            app["status"] = STATUS_NEEDS_REPAIR
            app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
        self.state["pending_operation"] = None
        self._save()
        raise ControllerError(code, message)

    def _find_free_container_name(self):
        tracked = {item.get("name") for item in self.state.get("containers", [])}
        number = 2
        while number < 10000:
            name = "deblauncher-%d" % number
            if name not in tracked:
                info = self._host("container-info", {"name": name})
                if not isinstance(info, dict) or not info.get("exists"):
                    return name
            number += 1
        raise ControllerError("container_limit", _("No free fallback container name."))

    def install_deb(self, source_path, prompts):
        """Installe un `.deb`, ou route vers la mise à jour s'il est suivi.

        Renvoie `{"status": "installed", "app": ..., "warnings": [...]}`,
        `{"status": "updated", "app": ..., "warnings": [...]}` ou
        `{"status": "cancelled", "warnings": [...]}`. Les erreurs d'armement
        de la minuterie sont dans `warnings` et ne changent pas le statut.
        En cas d'échec, lève `ControllerError` après l'annulation propre.
        """
        warnings = []
        with self._tracked_containers(warnings) as tracker, self._operation():
            self._validate_source(source_path)
            temporary = self._copy_to_work(source_path)
            created_containers = []
            cleanup_container = None
            try:
                target = PRIMARY_CONTAINER
                info = self._host("container-info", {"name": target})
                if isinstance(info, dict) and info.get("exists"):
                    if not info.get("has_label"):
                        raise ControllerError(
                            "container_not_owned",
                            _("This container is not owned by DebLauncher."),
                        )
                    tracker.add(target)
                    if not info.get("running"):
                        self._host("start-container", {"name": target})
                else:
                    self._check_disk_space()
                    if not prompts.confirm_create_container(target, DEBIAN_IMAGE):
                        return _with_warnings({"status": "cancelled"}, warnings)
                    created_containers.append(
                        self._create_new_container(
                            target, package="", prior_created=created_containers
                        )
                    )
                    tracker.add(target)
                metadata = self._host(
                    "read-deb-metadata", {"container": target, "path": temporary}
                )
                if not isinstance(metadata, dict):
                    raise ControllerError("invalid_deb", _("Invalid .deb package metadata."))
                try:
                    package = validate_package_name(metadata.get("package"))
                    version = validate_version(metadata.get("version"))
                    architecture = validate_architecture(metadata.get("architecture"))
                except VersionError as error:
                    detail = _("Package: %s, version: %s, architecture: %s.") % (
                        metadata.get("package"),
                        metadata.get("version"),
                        metadata.get("architecture"),
                    )
                    raise ControllerError("invalid_deb", _("Invalid .deb package metadata."), detail) from error
                has_install_scripts = bool(metadata.get("has_install_scripts"))
                has_menu_entry = bool(metadata.get("has_menu_entry"))
                existing = None
                for app in self.state.get("apps", []):
                    if app.get("package_name") == package:
                        existing = app
                        break
                if existing is not None:
                    cleanup_container = existing.get("container_name")
                    result = self._perform_update(
                        existing["id"], temporary, prompts, tracker, warnings
                    )
                    return _with_warnings(result, warnings)
                candidates = [
                    item.get("name")
                    for item in sorted(
                        self.state.get("containers", []),
                        key=lambda item: item.get("order", 0),
                    )
                ]
                selected = None
                apt_plan = None
                checked_any = False
                compatible_any = False
                for index, candidate in enumerate(candidates):
                    if index > 0:
                        current = self._host("container-info", {"name": candidate})
                        if not isinstance(current, dict) or not current.get("exists"):
                            continue
                        if not current.get("has_label"):
                            raise ControllerError("container_not_owned", _("This container is not owned by DebLauncher."))
                        tracker.add(candidate)
                        if not current.get("running"):
                            self._host("start-container", {"name": candidate})
                    arch_result = self._host("container-architecture", {"name": candidate})
                    container_arch = arch_result.get("architecture") if isinstance(arch_result, dict) else ""
                    checked_any = True
                    try:
                        compatible = architecture_compatible(architecture, container_arch)
                    except VersionError as error:
                        raise ControllerError("architecture_mismatch", _("Invalid container architecture."), _("Architecture read: %s.") % container_arch) from error
                    if not compatible:
                        continue
                    compatible_any = True
                    plan = self._simulate_install(candidate, temporary, reinstall=False)
                    if plan is None or self._plan_removes_tracked_app(plan):
                        continue
                    selected = candidate
                    apt_plan = plan
                    break
                if selected is None and checked_any and not compatible_any:
                    raise ControllerError("architecture_mismatch", _("The package architecture does not match any container."))
                if selected is None:
                    self._check_disk_space()
                    free_name = self._find_free_container_name()
                    if not prompts.confirm_create_container(free_name, DEBIAN_IMAGE):
                        if created_containers:
                            failed = self._discard_new_container(created_containers, tracker)
                            created_containers = []
                            if failed:
                                raise ControllerError(
                                    "cleanup_failed",
                                    _("The temporary container was not removed."),
                                )
                        return _with_warnings({"status": "cancelled"}, warnings)
                    new_name = self._create_new_container(
                        free_name,
                        package=package,
                        prior_created=list(created_containers),
                    )
                    created_containers.append(new_name)
                    tracker.add(new_name)
                    arch_result = self._host("container-architecture", {"name": new_name})
                    container_arch = arch_result.get("architecture") if isinstance(arch_result, dict) else ""
                    try:
                        compatible = architecture_compatible(architecture, container_arch)
                    except VersionError as error:
                        raise ControllerError("architecture_mismatch", _("Invalid container architecture."), _("Architecture read: %s.") % container_arch) from error
                    if not compatible:
                        raise ControllerError("architecture_mismatch", _("The package architecture does not match the container."))
                    plan = self._simulate_install(new_name, temporary, reinstall=False)
                    if plan is None or self._plan_removes_tracked_app(plan):
                        raise ControllerError("simulation_failed", _("The APT simulation failed."))
                    selected = new_name
                    apt_plan = plan
                cleanup_container = selected
                install_plan = InstallPlan(
                    app_id=package,
                    package=package,
                    version=version,
                    architecture=architecture,
                    container=selected,
                    apt_plan=apt_plan,
                    has_install_scripts=has_install_scripts,
                    has_menu_entry=has_menu_entry,
                )
                if not prompts.confirm_install_plan(install_plan):
                    if created_containers:
                        failed = self._discard_new_container(created_containers, tracker)
                        created_containers = []
                        if failed:
                            raise ControllerError(
                                "cleanup_failed",
                                _("The temporary container was not removed."),
                            )
                    return _with_warnings({"status": "cancelled"}, warnings)
                if not has_menu_entry:
                    if not prompts.confirm_no_menu_entry(package, version):
                        if created_containers:
                            failed = self._discard_new_container(created_containers, tracker)
                            created_containers = []
                            if failed:
                                raise ControllerError(
                                    "cleanup_failed",
                                    _("The temporary container was not removed."),
                                )
                        return _with_warnings({"status": "cancelled"}, warnings)
                self._journal(
                    OP_INSTALL,
                    container_name=selected,
                    package_name=package,
                    step="installing",
                    created_paths=[],
                    created_containers=list(created_containers),
                )
                data_folders_before = self._list_data_folders()
                response = self._host(
                    "install-deb",
                    {
                        "container": selected,
                        "path": temporary,
                        "package": package,
                        "reinstall": False,
                    },
                )
                installed_ok = (
                    isinstance(response, dict)
                    and _result_ok(response.get("install"))
                    and _result_ok(response.get("mark_manual"))
                )
                if not installed_ok:
                    new_names = list(created_containers)
                    created_containers = []
                    self._rollback_install(
                        selected,
                        package,
                        new_names,
                        "install_failed",
                        _("The package installation failed."),
                        tracker,
                    )
                base_warning = _base_libraries_warning(response)
                if base_warning:
                    warnings.append(base_warning)
                try:
                    menu = self._install_menu_entry(
                        selected, package, version, package
                    )
                    if has_menu_entry and not menu["desktop_paths"]:
                        warnings.append(_("This package has no visible menu entry: it cannot be started from the menu."))
                except ControllerError as error:
                    new_names = list(created_containers)
                    created_containers = []
                    self._rollback_install(
                        selected,
                        package,
                        new_names,
                        "menu_failed",
                        error.message,
                        tracker,
                    )
                created_paths = list(menu["desktop_paths"]) + list(
                    menu["icon_paths"]
                )
                try:
                    pending = self.state.get("pending_operation")
                    if isinstance(pending, dict):
                        pending["created_paths"] = created_paths
                        self._save()
                    else:
                        self._journal(
                            OP_INSTALL,
                            container_name=selected,
                            package_name=package,
                            step="installing",
                            created_paths=created_paths,
                            created_containers=list(created_containers),
                        )
                except Exception as error:
                    new_names = list(created_containers)
                    created_containers = []
                    try:
                        self._rollback_install(
                            selected,
                            package,
                            new_names,
                            "state_write_failed",
                            _("Unable to save the local state."),
                            tracker,
                        )
                    except ControllerError as rollback_error:
                        if rollback_error.code == "state_write_failed":
                            raise rollback_error from error
                        raise
                timestamp = self._timestamp()
                display_name = menu["display_name"]
                hints = _clean_hints(menu["hints"]) or _dedupe([package, display_name])
                app = {
                    "id": package,
                    "display_name": display_name,
                    "package_name": package,
                    "version": version,
                    "architecture": architecture,
                    "container_name": selected,
                    "status": STATUS_OK,
                    "repair_reason": "",
                    "desktop_entry_paths": list(menu["desktop_paths"]),
                    "icon_paths": list(menu["icon_paths"]),
                    "data_name_hints": hints,
                    "installed_at": timestamp,
                    "updated_at": timestamp,
                }
                if data_folders_before is not None:
                    app["data_folders_before"] = list(data_folders_before)
                self.state["apps"].append(app)
                pending_before = self.state.get("pending_operation")
                self.state["pending_operation"] = None
                try:
                    self._save()
                except Exception as error:
                    if app in self.state.get("apps", []):
                        self.state["apps"].remove(app)
                    if isinstance(pending_before, dict):
                        pending_before["created_paths"] = created_paths
                        pending_before["created_containers"] = list(
                            created_containers
                        )
                        self.state["pending_operation"] = pending_before
                    new_names = list(created_containers)
                    created_containers = []
                    try:
                        self._rollback_install(
                            selected,
                            package,
                            new_names,
                            "state_write_failed",
                            _("Unable to save the local state."),
                            tracker,
                        )
                    except ControllerError as rollback_error:
                        if rollback_error.code == "state_write_failed":
                            raise rollback_error from error
                        raise
                created_containers = []
                return _with_warnings(
                    {"status": "installed", "app": app}, warnings
                )
            except BaseException:
                if created_containers:
                    try:
                        self._discard_new_container(created_containers, tracker)
                    except Exception:
                        pass
                    created_containers = []
                raise
            finally:
                self._cleanup_work(temporary)
                self._clean_container(cleanup_container)

    def _perform_update(self, app_id, temporary, prompts, tracker=None, warnings=None):
        app = self._find_app(app_id)
        previous_status = app.get("status")
        previous_reason = app.get("repair_reason", "")
        container = app["container_name"]
        info = self._host("container-info", {"name": container})
        if not isinstance(info, dict) or not info.get("exists"):
            raise ControllerError("container_missing", _("This container does not exist."))
        if not info.get("has_label"):
            raise ControllerError("container_not_owned", _("This container is not owned by DebLauncher."))
        if tracker is not None:
            tracker.add(container)
        running = self._host(
            "check-app-running", {"container": container, "app_id": app_id}
        )
        if isinstance(running, dict) and running.get("running"):
            raise ControllerError("app_running", _("Close the application before updating it."))
        if not info.get("running"):
            self._host("start-container", {"name": container})
        metadata = self._host(
            "read-deb-metadata", {"container": container, "path": temporary}
        )
        if not isinstance(metadata, dict):
            raise ControllerError("invalid_deb", _("Invalid .deb package metadata."))
        try:
            package = validate_package_name(metadata.get("package"))
            version = validate_version(metadata.get("version"))
            architecture = validate_architecture(metadata.get("architecture"))
        except VersionError as error:
            detail = _("Package: %s, version: %s, architecture: %s.") % (
                metadata.get("package"),
                metadata.get("version"),
                metadata.get("architecture"),
            )
            raise ControllerError("invalid_deb", _("Invalid .deb package metadata."), detail) from error
        if package != app.get("package_name"):
            raise ControllerError("package_mismatch", _("This package does not match the application."))
        try:
            relation = compare_versions(version, app["version"])
        except VersionError as error:
            raise ControllerError(
                "version_rejected",
                _("This version cannot be installed over the current one."),
                _("Version %s cannot be compared with the installed version.") % version,
            ) from error
        try:
            decision = decide_update(app["version"], version, app["status"])
        except VersionError as error:
            if relation < 0:
                detail = _("Version %s is older than the installed version %s.")
            else:
                detail = _("Version %s is not newer than the installed version %s.")
            raise ControllerError(
                "version_rejected",
                _("This version cannot be installed over the current one."),
                detail % (version, app["version"]),
            ) from error
        reinstall = decision == "reinstall"
        arch_result = self._host("container-architecture", {"name": container})
        container_arch = arch_result.get("architecture") if isinstance(arch_result, dict) else ""
        try:
            compatible = architecture_compatible(architecture, container_arch)
            app_arch = app.get("architecture")
            if compatible and app_arch not in (None, "unknown", "all"):
                compatible = architecture_compatible(architecture, app_arch)
        except VersionError as error:
            raise ControllerError("architecture_mismatch", _("Invalid architecture."), _("Architecture read: %s.") % container_arch) from error
        if not compatible:
            raise ControllerError("architecture_mismatch", _("The package architecture does not match the application."))
        apt_plan = self._simulate_install(container, temporary, reinstall=reinstall)
        if apt_plan is None:
            raise ControllerError("simulation_failed", _("The APT simulation failed."))
        update_plan = UpdatePlan(
            app_id=app_id,
            display_name=app.get("display_name", package),
            package=package,
            current_version=app["version"],
            new_version=version,
            architecture=architecture,
            container=container,
            apt_plan=apt_plan,
            has_install_scripts=bool(metadata.get("has_install_scripts")),
            reinstall=reinstall,
        )
        if not prompts.confirm_update_plan(update_plan):
            return {"status": "cancelled"}
        self._journal(
            OP_UPDATE,
            container_name=container,
            package_name=package,
            previous_version=app["version"],
            step="updating",
        )
        response = self._host(
            "install-deb",
            {
                "container": container,
                "path": temporary,
                "package": package,
                "reinstall": bool(reinstall),
            },
        )
        installed_ok = (
            isinstance(response, dict)
            and _result_ok(response.get("install"))
            and _result_ok(response.get("mark_manual"))
        )
        if not installed_ok:
            self._rollback_update(
                app,
                container,
                package,
                version,
                "install_failed",
                _("The package update failed."),
                previous_status=previous_status,
                previous_reason=previous_reason,
            )
        base_warning = _base_libraries_warning(response)
        if base_warning and warnings is not None:
            warnings.append(base_warning)
        try:
            menu = self._install_menu_entry(container, package, version, app_id)
        except ControllerError as error:
            app["status"] = STATUS_NEEDS_REPAIR
            app["repair_reason"] = REPAIR_UPDATE_INCOMPLETE
            self.state["pending_operation"] = None
            self._save()
            raise ControllerError("menu_failed", error.message, error.detail) from error
        if (
            bool(metadata.get("has_menu_entry"))
            and not menu["desktop_paths"]
            and warnings is not None
        ):
            warnings.append(_("This package has no visible menu entry: it cannot be started from the menu."))
        old_desktop = list(app.get("desktop_entry_paths") or [])
        old_icons = list(app.get("icon_paths") or [])
        new_desktop = list(menu["desktop_paths"])
        new_icons = list(menu["icon_paths"])
        app["display_name"] = menu["display_name"] or app.get("display_name")
        app["version"] = version
        app["architecture"] = architecture
        app["status"] = STATUS_OK
        app["repair_reason"] = ""
        app["updated_at"] = self._timestamp()
        app["desktop_entry_paths"] = new_desktop
        app["icon_paths"] = new_icons
        hints = _clean_hints(menu["hints"])
        if hints:
            app["data_name_hints"] = hints
        for path in old_desktop + old_icons:
            if path in new_desktop or path in new_icons:
                continue
            try:
                self.host.call("remove-managed-file", {"path": path})
            except HostBridgeError:
                pass
        self.state["pending_operation"] = None
        self._save()
        return {"status": "updated", "app": app}

    def update_app(self, app_id, source_path, prompts):
        """Met à jour ou réinstalle une application avec un `.deb`.

        Renvoie `{"status": "updated", "app": ..., "warnings": [...]}` ou
        `{"status": "cancelled", "warnings": [...]}`. Les erreurs d'armement
        de la minuterie sont dans `warnings` et ne changent pas le statut.
        En cas d'échec, lève `ControllerError`.
        """
        warnings = []
        with self._tracked_containers(warnings) as tracker, self._operation():
            self._validate_app_id(app_id)
            app = self._find_app(app_id)
            self._validate_source(source_path)
            temporary = self._copy_to_work(source_path)
            cleanup_container = app.get("container_name")
            try:
                result = self._perform_update(
                    app_id, temporary, prompts, tracker, warnings
                )
                return _with_warnings(result, warnings)
            finally:
                self._cleanup_work(temporary)
                self._clean_container(cleanup_container)
