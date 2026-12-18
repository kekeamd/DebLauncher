# Fichier réalisé avec une assistance IA.
"""Fenêtre principale de DebLauncher reliée au contrôleur."""

from gettext import gettext as _
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher import ui_messages  # noqa: E402
from deblauncher import ui_model  # noqa: E402
from deblauncher.dialogs import (  # noqa: E402
    AssociationDialog,
    CreateContainerDialog,
    InstallPlanDialog,
    MessageDialog,
    NoMenuEntryDialog,
    OrphanContainersDialog,
    RemoveAllDialog,
    SettingsDialog,
    UninstallDialog,
    UpdatePlanDialog,
    present_confirm,
)


class _WindowPrompts:
    """Répond aux demandes d'accord du contrôleur avec des dialogues GTK."""

    def __init__(self, window):
        self.window = window

    def _ask(self, factory):
        event = threading.Event()
        box = {"value": False}

        def complete(value):
            box["value"] = value
            event.set()

        def show():
            try:
                dialog = factory(complete)
                dialog.present(self.window)
            except Exception:
                complete(False)
            return False

        GLib.idle_add(show)
        event.wait()
        return bool(box["value"])

    def confirm_create_container(self, container_name, image):
        return self._ask(
            lambda callback: CreateContainerDialog(container_name, image, callback)
        )

    def confirm_install_plan(self, plan):
        return self._ask(lambda callback: InstallPlanDialog(plan, callback))

    def confirm_no_menu_entry(self, package, version):
        return self._ask(lambda callback: NoMenuEntryDialog(callback))

    def confirm_update_plan(self, plan):
        return self._ask(lambda callback: UpdatePlanDialog(plan, callback))


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/window.ui")
class DebLauncherWindow(Adw.ApplicationWindow):
    """Fenêtre principale : applications suivies et opérations du contrôleur."""

    __gtype_name__ = "DebLauncherWindow"

    readonly_banner = Gtk.Template.Child()
    operation_banner = Gtk.Template.Child()
    list_page = Gtk.Template.Child()
    empty_page = Gtk.Template.Child()
    app_list_group = Gtk.Template.Child()
    install_button = Gtk.Template.Child()

    def __init__(self, controller=None, report=None, **kwargs):
        super().__init__(**kwargs)
        self.controller = controller
        self._readonly = False
        self._busy = False
        self._action_buttons = []
        self._actions = {}
        self._install_window_actions()
        if self.controller is not None and report is not None:
            self._apply_report(report)
        elif self.controller is not None:
            self._refresh_apps()

    def _install_window_actions(self):
        """Déclare les actions du menu principal."""
        actions = {
            "settings": self._on_settings,
            "remove_all": self._on_remove_all,
        }
        for name, callback in actions.items():
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            self._actions[name] = action

    def _apply_report(self, report):
        self._readonly = bool(getattr(report, "readonly", False))
        self.readonly_banner.set_revealed(self._readonly)
        for action in self._actions.values():
            action.set_enabled(not self._readonly)
        self.install_button.set_sensitive(not self._readonly and not self._busy)
        self._refresh_apps()

    def _refresh_apps(self):
        if self.controller is None:
            return
        apps = self.controller.list_apps()
        child = self.app_list_group.get_first_child()
        while child is not None:
            self.app_list_group.remove(child)
            child = self.app_list_group.get_first_child()
        self._action_buttons = []
        for app in apps:
            self.app_list_group.add(self._build_app_row(ui_model.app_row_model(app)))
        has_apps = bool(apps)
        self.list_page.set_visible(has_apps)
        self.empty_page.set_visible(not has_apps)

    def _build_app_row(self, model):
        row = Adw.ActionRow(title=model["title"], subtitle=model["subtitle"])
        icon = Gtk.Image.new_from_icon_name(model["icon_name"])
        row.add_prefix(icon)
        status = Gtk.Label(label=model["status_text"])
        status.set_valign(Gtk.Align.CENTER)
        if model["status_tooltip"]:
            status.set_tooltip_text(model["status_tooltip"])
        row.add_suffix(status)
        for action in model["actions"]:
            button = Gtk.Button(label=ui_model.action_label(action))
            button.set_use_underline(True)
            button.set_valign(Gtk.Align.CENTER)
            button.set_sensitive(not self._readonly and not self._busy)
            app_id = model["id"]
            if action == "update":
                button.connect(
                    "clicked",
                    lambda _b, aid=app_id: self._choose_update_file(aid),
                )
            elif action == "uninstall":
                button.connect(
                    "clicked",
                    lambda _b, aid=app_id: self._start_uninstall(aid),
                )
            elif action == "repair":
                button.connect(
                    "clicked",
                    lambda _b, aid=app_id: self._repair_launcher(aid),
                )
            elif action == "reinstall":
                button.connect("clicked", lambda _b: self._choose_install_file())
            self._action_buttons.append(button)
            row.add_suffix(button)
        return row

    def _set_busy(self, busy):
        self._busy = bool(busy)
        self.operation_banner.set_revealed(self._busy)
        self.install_button.set_sensitive(not self._readonly and not self._busy)
        for button in self._action_buttons:
            button.set_sensitive(not self._readonly and not self._busy)

    def _hide_operation_banner(self):
        self.operation_banner.set_revealed(False)

    def _show_error(self, error):
        heading, body = ui_model.error_message(error)
        MessageDialog(heading, body).present(self)

    def _show_message(self, heading, body, on_close=None):
        MessageDialog(heading, body, on_close=on_close).present(self)

    def _show_messages(self, messages):
        if not messages:
            return
        heading, body = messages[0]
        rest = list(messages[1:])
        if rest:
            MessageDialog(
                heading,
                body,
                on_close=lambda: GLib.idle_add(self._show_messages, rest),
            ).present(self)
        else:
            self._show_message(heading, body)

    def _run_async(self, work, on_success):
        if self._busy or self.controller is None:
            return
        self._set_busy(True)

        def finish(result, error):
            self._set_busy(False)
            self._hide_operation_banner()
            if error is not None:
                self._show_error(error)
            else:
                try:
                    on_success(result)
                except Exception as exc:
                    self._show_error(exc)
            self._refresh_apps()
            return False

        def runner():
            result = None
            error = None
            try:
                result = work()
            except Exception as exc:
                error = exc
            GLib.idle_add(finish, result, error)

        threading.Thread(target=runner, daemon=True).start()

    # Actions du menu principal

    def _on_settings(self, _action, _parameter):
        if self.controller is None:
            return
        SettingsDialog(self.controller, on_error=self._show_error).present(self)

    def _on_remove_all(self, _action, _parameter):
        if self.controller is None or self._busy or self._readonly:
            return
        self._run_async(
            lambda: self.controller.prepare_remove_all(),
            self._confirm_remove_all,
        )

    # Installation, mise à jour et réparation

    def on_install_clicked(self, _button):
        self._choose_install_file()

    def _choose_install_file(self):
        if self.controller is None or self._busy or self._readonly:
            return
        self._choose_deb_file(self._start_install)

    def _choose_deb_file(self, callback):
        dialog = Gtk.FileDialog()
        dialog.set_title(_("Choose a .deb package to install"))
        file_filter = Gtk.FileFilter()
        file_filter.set_name(_(".deb files"))
        file_filter.add_pattern("*.deb")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(file_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(file_filter)

        def finished(source, result):
            try:
                selected = source.open_finish(result)
            except GLib.Error:
                return
            path = selected.get_path() if selected is not None else None
            if path:
                callback(path)

        dialog.open(self, None, finished)

    def _start_install(self, path):
        prompts = _WindowPrompts(self)
        self._run_async(
            lambda: self.controller.install_deb(path, prompts),
            self._after_install,
        )

    def _after_install(self, result):
        if not isinstance(result, dict) or result.get("status") == "cancelled":
            return
        warnings = result.get("warnings") or []
        if warnings:
            self._show_message(
                _("Operation completed with warnings"),
                "\n".join(str(item) for item in warnings),
            )

    def _choose_update_file(self, app_id):
        if self.controller is None or self._busy or self._readonly:
            return
        self._choose_deb_file(lambda path: self._start_update(app_id, path))

    def _start_update(self, app_id, path):
        prompts = _WindowPrompts(self)
        self._run_async(
            lambda: self.controller.update_app(app_id, path, prompts),
            self._after_install,
        )

    def _repair_launcher(self, app_id):
        if self.controller is None or self._busy or self._readonly:
            return
        self._run_async(
            lambda: self.controller.repair_launcher(app_id),
            lambda _result: None,
        )

    # Désinstallation

    def _start_uninstall(self, app_id):
        if self.controller is None or self._busy or self._readonly:
            return
        self._run_async(
            lambda: self.controller.prepare_uninstall(app_id),
            lambda plan: self._confirm_uninstall(app_id, plan),
        )

    def _confirm_uninstall(self, app_id, plan):
        UninstallDialog(
            plan,
            lambda paths: self._finish_uninstall(app_id, paths),
        ).present(self)

    def _finish_uninstall(self, app_id, paths):
        if paths is None:
            return
        self._run_async(
            lambda: self.controller.uninstall_app(app_id, paths),
            self._after_uninstall,
        )

    def _after_uninstall(self, result):
        if not isinstance(result, dict):
            return
        errors = list(result.get("errors") or [])
        remaining = list(result.get("remaining_data_paths") or [])
        if result.get("status") == "partial" or errors or remaining:
            lines = [str(item) for item in errors]
            for path in remaining:
                lines.append(_("Data kept: %s") % path)
            self._show_message(
                _("Uninstall incomplete"),
                "\n".join(lines) or _("Some elements could not be removed."),
            )

    # Suppression totale

    def _confirm_remove_all(self, plan):
        RemoveAllDialog(plan, self._finish_remove_all).present(self)

    def _finish_remove_all(self, paths):
        if paths is None:
            return
        self._run_async(
            lambda: self.controller.remove_all(paths, confirmed=True),
            self._after_remove_all,
        )

    def _after_remove_all(self, result):
        self._show_messages(ui_messages.remove_all_messages(result))

    # Démarrage : messages, conteneurs orphelins et association des .deb

    def present_startup_followups(self, report):
        self._continue_startup(report, list(ui_model.startup_notices(report)))

    def _continue_startup(self, report, notices, index=0):
        if index < len(notices):
            notice = notices[index]
            MessageDialog(
                notice["heading"],
                notice["body"],
                on_close=lambda: GLib.idle_add(
                    self._continue_startup, report, notices, index + 1
                ),
            ).present(self)
            return
        self._show_orphans(lambda: self._maybe_association(report))

    def _maybe_association(self, report):
        if not getattr(report, "show_association_prompt", False):
            return
        AssociationDialog(self._on_association_choice).present(self)

    def _on_association_choice(self, enabled):
        if self.controller is None:
            return
        self._run_async(
            lambda: self.controller.set_deb_association(bool(enabled)),
            lambda _result: None,
        )

    def _show_orphans(self, then):
        if self.controller is None:
            then()
            return
        orphans = self.controller.list_orphan_containers()
        if not orphans:
            then()
            return
        OrphanContainersDialog(
            orphans,
            lambda name, action: self._on_orphan_action(name, action, then),
        ).present(self)

    def _on_orphan_action(self, name, action, then):
        if action == "close":
            GLib.idle_add(self._run_then, then)
            return
        if action == "ignore":
            try:
                self.controller.ignore_container(name)
            except Exception as error:
                self._show_error(error)
            self._refresh_apps()
            self._show_orphans(then)
            return
        if action == "adopt":
            self._run_async(
                lambda: self.controller.adopt_container(name),
                lambda _result: self._show_orphans(then),
            )
            return
        if action == "delete":
            present_confirm(
                self,
                _("Delete this container?"),
                _("Delete %s and everything it contains?") % name,
                _("_Delete"),
                True,
                lambda confirmed: self._delete_orphan(name, confirmed, then),
            )

    def _run_then(self, then):
        then()
        return False

    def _delete_orphan(self, name, confirmed, then):
        if not confirmed:
            self._show_orphans(then)
            return
        self._run_async(
            lambda: self.controller.delete_orphan_container(name, confirmed=True),
            lambda _result: self._show_orphans(then),
        )
