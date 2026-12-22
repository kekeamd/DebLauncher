# Fichier réalisé avec une assistance IA.
"""Boîtes de dialogue de DebLauncher reliées au contrôleur."""

from gettext import gettext as _
import weakref

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk  # noqa: E402

from deblauncher import config  # noqa: E402
from deblauncher import ui_model  # noqa: E402
from deblauncher.core.constants import MAX_IDLE_SECONDS, MIN_IDLE_SECONDS  # noqa: E402


_GROUP_ROWS = weakref.WeakKeyDictionary()


def _clear_group(group):
    """Retire les lignes ajoutées par DebLauncher à un groupe de préférences."""
    for row in _GROUP_ROWS.get(group, ()):
        group.remove(row)
    _GROUP_ROWS[group] = []


def _add_group_row(group, row):
    group.add(row)
    _GROUP_ROWS.setdefault(group, []).append(row)
    return row


def _add_action_row(group, title, subtitle="", prefix=None, suffix=None):
    row = Adw.ActionRow(title=str(title), subtitle=str(subtitle or ""))
    if prefix is not None:
        row.add_prefix(prefix)
    if suffix is not None:
        row.add_suffix(suffix)
    return _add_group_row(group, row)


def _fill_dependency_group(group, rows):
    _clear_group(group)
    if not rows:
        _add_action_row(group, _("None"))
        return
    for item in rows:
        _add_action_row(group, item.get("title", ""), item.get("subtitle", ""))


def present_confirm(parent, heading, body, confirm_label, destructive, callback):
    """Affiche une confirmation et transmet le choix à `callback`."""
    dialog = Adw.AlertDialog()
    dialog.set_heading(heading)
    dialog.set_body(body)
    dialog.add_response("cancel", _("_Cancel"))
    dialog.add_response("confirm", confirm_label)
    dialog.set_close_response("cancel")
    appearance = (
        Adw.ResponseAppearance.DESTRUCTIVE
        if destructive
        else Adw.ResponseAppearance.SUGGESTED
    )
    dialog.set_response_appearance("confirm", appearance)
    state = {"done": False}

    def finish(value):
        if state["done"]:
            return
        state["done"] = True
        callback(bool(value))

    # Adw.AlertDialog émet toujours « response » à la fermeture, y compris
    # avec Escape (close-response vaut « cancel »). Le signal « closed » arrive
    # avant « response » : l'utiliser annulerait tous les clics sur un bouton.
    dialog.connect("response", lambda _d, response: finish(response == "confirm"))
    dialog.present(parent)
    return dialog


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/message-dialog.ui")
class MessageDialog(Adw.AlertDialog):
    """Message d'erreur explicite."""

    __gtype_name__ = "MessageDialog"

    def __init__(self, heading=None, body=None, on_close=None, command=None,
                 **kwargs):
        super().__init__(**kwargs)
        self._on_close = on_close
        self._finished = False
        if heading is not None:
            self.set_heading(str(heading))
        if body is not None:
            self.set_body(str(body))
        if command is not None:
            box = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=6
            )
            box.set_halign(Gtk.Align.CENTER)
            label = Gtk.Label(label=str(command))
            label.add_css_class("monospace")
            label.set_selectable(False)
            label.set_wrap(True)
            button = Gtk.Button.new_from_icon_name("edit-copy-symbolic")
            button.add_css_class("flat")
            button.set_tooltip_text(_("Copy the command"))

            def copy_command(clicked, text=str(command)):
                clicked.get_clipboard().set(text)
                clicked.set_icon_name("object-select-symbolic")
                clicked.set_tooltip_text(_("Copied"))

            button.connect("clicked", copy_command)
            box.append(label)
            box.append(button)
            self.set_extra_child(box)
        self.connect("response", self._on_response)

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        if self._on_close is not None:
            self._on_close()

    def _on_response(self, _dialog, _response_id):
        self._finish()


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/association-dialog.ui")
class AssociationDialog(Adw.AlertDialog):
    """Proposition d'associer les fichiers .deb à DebLauncher."""

    __gtype_name__ = "AssociationDialog"

    def __init__(self, on_choice, **kwargs):
        super().__init__(**kwargs)
        self._on_choice = on_choice
        self._finished = False
        self.connect("response", self._on_response)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_choice(bool(value))

    def _on_response(self, _dialog, response_id):
        self._finish(response_id == "accept")


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/create-container-dialog.ui")
class CreateContainerDialog(Adw.AlertDialog):
    """Demande d'accord avant de créer un conteneur."""

    __gtype_name__ = "CreateContainerDialog"

    def __init__(self, container_name, image, on_choice, **kwargs):
        super().__init__(**kwargs)
        self._on_choice = on_choice
        self._finished = False
        self.set_body(
            _("The container “%s” does not exist yet. DebLauncher must download the image “%s” to create it.") % (container_name, image)
        )
        self.connect("response", self._on_response)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_choice(bool(value))

    def _on_response(self, _dialog, response_id):
        self._finish(response_id == "create")


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/no-menu-entry-dialog.ui")
class NoMenuEntryDialog(Adw.AlertDialog):
    """Avertissement pour un paquet sans entrée de menu."""

    __gtype_name__ = "NoMenuEntryDialog"

    def __init__(self, on_choice, **kwargs):
        super().__init__(**kwargs)
        self._on_choice = on_choice
        self._finished = False
        self.connect("response", self._on_response)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_choice(bool(value))

    def _on_response(self, _dialog, response_id):
        self._finish(response_id == "install")


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/install-plan-dialog.ui")
class InstallPlanDialog(Adw.Dialog):
    """Plan affiché avant une installation."""

    __gtype_name__ = "InstallPlanDialog"

    package_group = Gtk.Template.Child()
    dependencies_group = Gtk.Template.Child()
    changes_group = Gtk.Template.Child()
    details_group = Gtk.Template.Child()

    def __init__(self, plan, on_result, **kwargs):
        super().__init__(**kwargs)
        self._on_result = on_result
        self._finished = False
        model = ui_model.install_plan_model(plan)
        _clear_group(self.package_group)
        for label, value in model["package_rows"]:
            _add_action_row(self.package_group, label, value)
        _fill_dependency_group(self.dependencies_group, model["dependencies"])
        _fill_dependency_group(self.changes_group, model["changes"])
        _clear_group(self.details_group)
        scripts = _add_action_row(
            self.details_group, _("Installation scripts"), model["scripts"]
        )
        if plan.has_install_scripts:
            warning = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
            warning.set_valign(Gtk.Align.CENTER)
            scripts.add_suffix(warning)
        _add_action_row(self.details_group, _("Menu entry"), model["menu"])
        self.connect("closed", self._on_closed)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_result(bool(value))

    @Gtk.Template.Callback()
    def on_cancel_clicked(self, _button):
        self._finish(False)
        self.close()

    @Gtk.Template.Callback()
    def on_confirm_clicked(self, _button):
        self._finish(True)
        self.close()

    def _on_closed(self, _dialog):
        self._finish(False)


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/update-plan-dialog.ui")
class UpdatePlanDialog(Adw.Dialog):
    """Plan affiché avant une mise à jour ou une réparation."""

    __gtype_name__ = "UpdatePlanDialog"

    application_group = Gtk.Template.Child()
    dependencies_group = Gtk.Template.Child()
    changes_group = Gtk.Template.Child()
    details_group = Gtk.Template.Child()
    plan_title = Gtk.Template.Child()
    confirm_button = Gtk.Template.Child()

    def __init__(self, plan, on_result, **kwargs):
        super().__init__(**kwargs)
        self._on_result = on_result
        self._finished = False
        model = ui_model.update_plan_model(plan)
        self.set_title(model["window_title"])
        self.plan_title.set_title(model["window_title"])
        self.confirm_button.set_label(model["confirm_label"])
        self.application_group.set_description(model["description"])
        _clear_group(self.application_group)
        for label, value in model["application_rows"]:
            _add_action_row(self.application_group, label, value)
        _fill_dependency_group(self.dependencies_group, model["dependencies"])
        _fill_dependency_group(self.changes_group, model["changes"])
        _clear_group(self.details_group)
        scripts = _add_action_row(
            self.details_group, _("Installation scripts"), model["scripts"]
        )
        if plan.has_install_scripts:
            warning = Gtk.Image.new_from_icon_name("dialog-warning-symbolic")
            warning.set_valign(Gtk.Align.CENTER)
            scripts.add_suffix(warning)
        _add_action_row(self.details_group, _("Application data"), model["data"])
        self.connect("closed", self._on_closed)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_result(bool(value))

    @Gtk.Template.Callback()
    def on_cancel_clicked(self, _button):
        self._finish(False)
        self.close()

    @Gtk.Template.Callback()
    def on_confirm_clicked(self, _button):
        self._finish(True)
        self.close()

    def _on_closed(self, _dialog):
        self._finish(False)


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/uninstall-dialog.ui")
class UninstallDialog(Adw.Dialog):
    """Confirmation affichée avant une désinstallation."""

    __gtype_name__ = "UninstallDialog"

    packages_group = Gtk.Template.Child()
    data_group = Gtk.Template.Child()
    new_data_group = Gtk.Template.Child()
    info_group = Gtk.Template.Child()

    def __init__(self, plan, on_result, **kwargs):
        super().__init__(**kwargs)
        self._on_result = on_result
        self._finished = False
        self._checks = {}
        model = ui_model.uninstall_plan_model(plan)
        _clear_group(self.packages_group)
        for item in model["packages"]:
            _add_action_row(
                self.packages_group, item.get("title", ""), item.get("subtitle", "")
            )
        name_folders = model.get("name_folders", model["folders"])
        new_folders = model.get("new_folders", [])
        _clear_group(self.data_group)
        self.data_group.set_visible(bool(name_folders))
        for folder in name_folders:
            check = Gtk.CheckButton()
            check.set_active(False)
            check.set_valign(Gtk.Align.CENTER)
            _add_action_row(
                self.data_group, folder["path"], folder["subtitle"], prefix=check
            )
            self._checks[folder["path"]] = check
        _clear_group(self.new_data_group)
        self.new_data_group.set_visible(bool(new_folders))
        for folder in new_folders:
            check = Gtk.CheckButton()
            check.set_active(False)
            check.set_valign(Gtk.Align.CENTER)
            _add_action_row(
                self.new_data_group, folder["path"], folder["subtitle"], prefix=check
            )
            self._checks[folder["path"]] = check
        self.info_group.set_visible(True)
        self.connect("closed", self._on_closed)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_result(value)

    @Gtk.Template.Callback()
    def on_cancel_clicked(self, _button):
        self._finish(None)
        self.close()

    @Gtk.Template.Callback()
    def on_confirm_clicked(self, _button):
        paths = [
            path for path, check in self._checks.items() if check.get_active()
        ]
        self._finish(paths)
        self.close()

    def _on_closed(self, _dialog):
        self._finish(None)


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/remove-all-dialog.ui")
class RemoveAllDialog(Adw.Dialog):
    """Confirmation affichée avant la suppression totale."""

    __gtype_name__ = "RemoveAllDialog"

    summary_group = Gtk.Template.Child()
    data_group = Gtk.Template.Child()

    def __init__(self, plan, on_result, **kwargs):
        super().__init__(**kwargs)
        self._on_result = on_result
        self._finished = False
        self._checks = {}
        model = ui_model.remove_all_plan_model(plan)
        _clear_group(self.summary_group)
        for label, value in model["summary_rows"]:
            _add_action_row(self.summary_group, label, value)
        _clear_group(self.data_group)
        if not model["folders"]:
            _add_action_row(self.data_group, _("None"))
        for folder in model["folders"]:
            check = Gtk.CheckButton()
            check.set_active(False)
            check.set_valign(Gtk.Align.CENTER)
            _add_action_row(
                self.data_group, folder["path"], folder["subtitle"], prefix=check
            )
            self._checks[folder["path"]] = check
        self.connect("closed", self._on_closed)

    def _finish(self, value):
        if self._finished:
            return
        self._finished = True
        self._on_result(value)

    @Gtk.Template.Callback()
    def on_cancel_clicked(self, _button):
        self._finish(None)
        self.close()

    @Gtk.Template.Callback()
    def on_confirm_clicked(self, _button):
        paths = [
            path for path, check in self._checks.items() if check.get_active()
        ]
        self._finish(paths)
        self.close()

    def _on_closed(self, _dialog):
        self._finish(None)


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/orphan-containers-dialog.ui")
class OrphanContainersDialog(Adw.Dialog):
    """Choix affichés pour les conteneurs DebLauncher non suivis."""

    __gtype_name__ = "OrphanContainersDialog"

    containers_group = Gtk.Template.Child()

    def __init__(self, orphans, on_action, **kwargs):
        super().__init__(**kwargs)
        self._on_action = on_action
        self._action_chosen = False
        _clear_group(self.containers_group)
        for orphan in orphans or []:
            if not isinstance(orphan, dict):
                continue
            name = str(orphan.get("name") or "")
            if not name:
                continue
            size = ui_model.format_size(orphan.get("size"))
            created = str(orphan.get("created") or "").strip()
            subtitle = size if not created else "%s — %s" % (size, created)
            row = Adw.ActionRow(title=name, subtitle=subtitle)
            choices = [
                ("delete", _("_Delete")),
                ("ignore", _("_Ignore")),
            ]
            if orphan.get("adoptable", True):
                choices.insert(0, ("adopt", _("_Adopt")))
            for action, label in choices:
                button = Gtk.Button(label=label)
                button.set_use_underline(True)
                button.set_valign(Gtk.Align.CENTER)
                if action == "adopt":
                    button.add_css_class("suggested-action")
                elif action == "delete":
                    button.add_css_class("destructive-action")
                button.connect(
                    "clicked",
                    lambda _b, orphan_name=name, choice=action: self._choose(
                        orphan_name, choice
                    ),
                )
                row.add_suffix(button)
            _add_group_row(self.containers_group, row)
        self.connect("closed", self._on_closed)

    def _choose(self, name, action):
        self._action_chosen = True
        self.close()
        GLib.idle_add(self._invoke_action, name, action)

    def _invoke_action(self, name, action):
        self._on_action(name, action)
        return False

    def _on_closed(self, _dialog):
        if self._action_chosen:
            return
        self._action_chosen = True
        self._on_action(None, "close")

    @Gtk.Template.Callback()
    def on_close_clicked(self, _button):
        self._action_chosen = True
        self.close()
        self._on_action(None, "close")


@Gtk.Template(resource_path=config.RESOURCE_UI_PATH + "/settings-dialog.ui")
class SettingsDialog(Adw.PreferencesDialog):
    """Réglages de l'application."""

    __gtype_name__ = "SettingsDialog"

    container_idle_stop_seconds = Gtk.Template.Child()
    deb_association_switch = Gtk.Template.Child()

    def __init__(self, controller, on_error, **kwargs):
        super().__init__(**kwargs)
        self._controller = controller
        self._on_error = on_error
        self._updating = True
        settings = controller.state.get("settings", {}) if controller.state else {}
        seconds = settings.get("container_idle_stop_seconds", 120)
        try:
            seconds = max(MIN_IDLE_SECONDS, min(MAX_IDLE_SECONDS, int(seconds)))
        except (TypeError, ValueError):
            seconds = 120
        self.container_idle_stop_seconds.set_value(seconds)
        self.deb_association_switch.set_active(
            bool(settings.get("deb_association_enabled", False))
        )
        self._updating = False
        self.container_idle_stop_seconds.connect(
            "notify::value", self._on_idle_changed
        )
        self.deb_association_switch.connect(
            "notify::active", self._on_association_changed
        )

    def _on_idle_changed(self, spin, _pspec):
        if self._updating:
            return
        value = int(spin.get_value())
        try:
            saved = self._controller.set_idle_timeout(value)
        except Exception as error:
            self._updating = True
            try:
                spin.set_value(
                    int(
                        self._controller.state["settings"].get(
                            "container_idle_stop_seconds", 120
                        )
                    )
                )
            except Exception:
                pass
            self._updating = False
            self._on_error(error)
            return
        if saved != value:
            self._updating = True
            spin.set_value(saved)
            self._updating = False

    def _on_association_changed(self, switch, _pspec):
        if self._updating:
            return
        wanted = bool(switch.get_active())
        try:
            saved = self._controller.set_deb_association(wanted)
        except Exception as error:
            self._updating = True
            try:
                switch.set_active(
                    bool(
                        self._controller.state["settings"].get(
                            "deb_association_enabled", False
                        )
                    )
                )
            except Exception:
                pass
            self._updating = False
            self._on_error(error)
            return
        if bool(saved) != wanted:
            self._updating = True
            switch.set_active(bool(saved))
            self._updating = False
