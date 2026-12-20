#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Outil d'aide au test manuel H7 : test fumée de l'interface.

Le script se relance dans le Flatpak installé et ouvre chaque écran de
l'interface avec un faux contrôleur. Il n'appelle ni l'hôte, ni
flatpak-spawn, ni Podman.
"""

import argparse
import ctypes
from pathlib import Path
import subprocess
import sys
import time
import traceback

APP_ID = "io.github.kekeamd.DebLauncher"
TEST_APP_ID = "io.github.kekeamd.DebLauncher.TestInterface"
TESTS_DIR = Path(__file__).resolve().parent
SCRIPT_PATH = Path(__file__).resolve()


def _flatpak_available():
    try:
        completed = subprocess.run(
            ["flatpak", "info", APP_ID],
            text=True,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def launch_outer(lent):
    """Relance le script dans le Flatpak installé."""
    if not _flatpak_available():
        print(
            "Le Flatpak %s n'est pas installé. Voir HOWTOCOMPILE.md pour "
            "le compiler et l'installer." % APP_ID
        )
        return 1
    argv = [
        "flatpak",
        "run",
        "--filesystem=%s:ro" % TESTS_DIR,
        "--command=python3",
        APP_ID,
        str(SCRIPT_PATH),
        "--dans-flatpak",
    ]
    if lent:
        argv.append("--lent")
    try:
        completed = subprocess.run(argv)
    except OSError as error:
        print("Impossible de lancer le Flatpak : %s" % error)
        return 1
    return completed.returncode


def _prepare_python_path():
    """Ajoute les modules Python installés dans /app au chemin d'import."""
    lib_dir = Path("/app/lib")
    if not lib_dir.is_dir():
        return
    for base in sorted(lib_dir.glob("python3*")):
        for name in ("site-packages", "dist-packages"):
            candidate = base / name
            if candidate.is_dir() and str(candidate) not in sys.path:
                sys.path.insert(0, str(candidate))


GTK_MESSAGES = []
PYTHON_ERRORS = []


def _install_error_capture():
    """Capture les messages GLib et les exceptions Python des rappels."""
    from gi.repository import GLib

    def field_text(value, length=None):
        """Décode un champ GLib en texte, même si sa valeur est un pointeur."""
        if isinstance(value, str):
            return value
        if isinstance(value, (bytes, bytearray)):
            data = bytes(value)
            if isinstance(length, int) and 0 <= length <= len(data):
                data = data[:length]
            return data.split(b"\0", 1)[0].decode("utf-8", "replace")
        if isinstance(value, int) and value:
            try:
                if isinstance(length, int) and length > 0:
                    data = ctypes.string_at(value, length)
                else:
                    data = ctypes.string_at(value)
            except Exception:
                return ""
            return data.split(b"\0", 1)[0].decode("utf-8", "replace")
        if value is None:
            return ""
        return str(value)

    def message_from_fields(fields):
        if isinstance(fields, dict):
            for key, value in fields.items():
                if field_text(key) == "MESSAGE":
                    return field_text(value)
            return str(fields)
        try:
            items = list(fields or [])
        except TypeError:
            return field_text(fields)
        for item in items:
            if isinstance(item, (tuple, list)) and len(item) >= 2:
                key, value = item[0], item[1]
                length = item[2] if len(item) > 2 else None
            else:
                key = getattr(item, "key", None)
                value = getattr(item, "value", None)
                length = getattr(item, "length", None)
            if field_text(key) == "MESSAGE":
                return field_text(value, length)
        return field_text(fields)

    def log_writer(log_level, fields, *_args):
        try:
            wanted = (
                GLib.LogLevelFlags.LEVEL_WARNING
                | GLib.LogLevelFlags.LEVEL_CRITICAL
                | GLib.LogLevelFlags.LEVEL_ERROR
            )
            if log_level & wanted:
                message = message_from_fields(fields)
                GTK_MESSAGES.append(str(message))
        except Exception:
            GTK_MESSAGES.append(str(fields))
        return GLib.LogWriterOutput.HANDLED

    try:
        GLib.log_set_writer_func(log_writer)
    except TypeError:
        GLib.log_set_writer_func(log_writer, None)

    def excepthook(exc_type, exc_value, exc_tb):
        PYTHON_ERRORS.append(
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        )

    sys.excepthook = excepthook


def _walk(widget):
    yield widget
    child = widget.get_first_child()
    while child is not None:
        yield from _walk(child)
        child = child.get_next_sibling()


def _pump(seconds):
    """Laisse tourner la boucle GTK pendant la durée demandée."""
    from gi.repository import GLib

    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    while True:
        while context.pending():
            context.iteration(False)
        if time.monotonic() >= deadline:
            break
        time.sleep(0.01)


class _Runner:
    """Affiche le résultat de chaque écran et compte les échecs."""

    def __init__(self, delay):
        self.delay = delay
        self.ok = 0
        self.failed = 0

    def pump(self, seconds=None):
        _pump(self.delay if seconds is None else seconds)

    def screen(self, name, action):
        GTK_MESSAGES.clear()
        PYTHON_ERRORS.clear()
        try:
            action()
        except Exception:
            PYTHON_ERRORS.append(traceback.format_exc())
        _pump(0.05)
        messages = list(GTK_MESSAGES)
        errors = list(PYTHON_ERRORS)
        if messages or errors:
            self.failed += 1
            print("ÉCHEC — %s" % name)
            for message in messages:
                print("  GTK : %s" % message.strip())
            for error in errors:
                print("  Exception : %s" % error.strip())
        else:
            self.ok += 1
            print("OK — %s" % name)


def _run_inside(lent):
    """Exécute le test fumée dans le Flatpak."""
    _prepare_python_path()

    try:
        from deblauncher import main as app_main
    except Exception as error:
        print("Impossible d'importer DebLauncher : %s" % error)
        return 1

    app_main._setup_translations()
    app_main._load_resources()

    import gi

    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")

    from gi.repository import Adw, Gio, GLib, Gtk

    _install_error_capture()

    from deblauncher import dialogs as app_dialogs
    from deblauncher import prerequisites_window as app_prerequisites
    from deblauncher import window as app_window
    from deblauncher.controller import (
        InstallPlan,
        RemoveAllPlan,
        StartupReport,
        UninstallPlan,
        UpdatePlan,
    )
    from deblauncher.core.apt import AptEntry, AptPlan
    from deblauncher.core.constants import (
        REPAIR_LAUNCHER_PATH_CHANGED,
        STATUS_NEEDS_REPAIR,
        STATUS_OK,
    )

    class FakeController:
        """Faux contrôleur : aucune action réelle, aucun appel à l'hôte."""

        def __init__(self):
            self.calls = []
            self.readonly = False
            self.state = {
                "settings": {
                    "container_idle_stop_seconds": 120,
                    "deb_association_enabled": False,
                }
            }
            self._apps = [
                {
                    "id": "gimp",
                    "display_name": "GIMP",
                    "package_name": "gimp",
                    "version": "2.10.36-2",
                    "container_name": "deblauncher",
                    "status": STATUS_OK,
                    "repair_reason": "",
                    "desktop_entry_paths": [
                        "/home/user/.local/share/applications/"
                        "io.github.kekeamd.DebLauncher.gimp--gimp.desktop"
                    ],
                    "icon_paths": [],
                    "data_name_hints": ["gimp", "GIMP"],
                },
                {
                    "id": "inkscape",
                    "display_name": "Inkscape",
                    "package_name": "inkscape",
                    "version": "1.2-1",
                    "container_name": "deblauncher",
                    "status": STATUS_NEEDS_REPAIR,
                    "repair_reason": REPAIR_LAUNCHER_PATH_CHANGED,
                    "desktop_entry_paths": [
                        "/home/user/.local/share/applications/"
                        "io.github.kekeamd.DebLauncher.inkscape--inkscape.desktop"
                    ],
                    "icon_paths": [],
                    "data_name_hints": ["inkscape", "Inkscape"],
                },
                {
                    "id": "outil",
                    "display_name": "Outil",
                    "package_name": "outil",
                    "version": "1.0-1",
                    "container_name": "deblauncher",
                    "status": STATUS_OK,
                    "repair_reason": "",
                    "desktop_entry_paths": [],
                    "icon_paths": [],
                    "data_name_hints": ["outil", "Outil"],
                },
            ]

        def _record(self, name, *args, **kwargs):
            self.calls.append((name, args, kwargs))

        def list_apps(self):
            return [dict(app) for app in self._apps]

        def list_orphan_containers(self):
            return [
                {
                    "name": "deblauncher-2",
                    "size": 1200000000,
                    "created": "2026-12-17T10:00:00Z",
                    "adoptable": True,
                },
                {
                    "name": "deblauncher-3",
                    "size": None,
                    "created": "",
                    "adoptable": False,
                },
            ]

        def install_deb(self, *args, **kwargs):
            self._record("install_deb", *args, **kwargs)
            return {"status": "cancelled", "warnings": []}

        def update_app(self, *args, **kwargs):
            self._record("update_app", *args, **kwargs)
            return {"status": "cancelled", "warnings": []}

        def repair_launcher(self, *args, **kwargs):
            self._record("repair_launcher", *args, **kwargs)
            return {}

        def prepare_uninstall(self, *args, **kwargs):
            self._record("prepare_uninstall", *args, **kwargs)
            return None

        def uninstall_app(self, *args, **kwargs):
            self._record("uninstall_app", *args, **kwargs)
            return {"status": "cancelled", "warnings": []}

        def prepare_remove_all(self, *args, **kwargs):
            self._record("prepare_remove_all", *args, **kwargs)
            return None

        def remove_all(self, *args, **kwargs):
            self._record("remove_all", *args, **kwargs)
            return {"status": "cancelled", "warnings": []}

        def adopt_container(self, *args, **kwargs):
            self._record("adopt_container", *args, **kwargs)
            return {}

        def ignore_container(self, *args, **kwargs):
            self._record("ignore_container", *args, **kwargs)
            return None

        def delete_orphan_container(self, *args, **kwargs):
            self._record("delete_orphan_container", *args, **kwargs)
            return {"removed": False}

        def set_idle_timeout(self, value):
            self._record("set_idle_timeout", value)
            return value

        def set_deb_association(self, enabled):
            self._record("set_deb_association", enabled)
            return bool(enabled)

    controller = FakeController()
    report = StartupReport(
        state_status="ok",
        readonly=False,
        apps=controller.list_apps(),
        orphan_containers=[],
        resumed_operation=False,
        show_association_prompt=False,
    )

    def sample_apt_plan():
        return AptPlan(
            installs=[
                AptEntry("gimp", "2.10.36-2", "amd64", size="121.5 MB"),
                AptEntry("libgimp2.0", "2.10.36-2", "amd64", size="5.8 MB"),
            ],
            removes=[AptEntry("oldpkg", "", "")],
            download_size="127.3 MB",
            disk_space="300 MB",
        )

    install_plan = InstallPlan(
        app_id="gimp",
        package="gimp",
        version="2.10.36-2",
        architecture="amd64",
        container="deblauncher",
        apt_plan=sample_apt_plan(),
        has_install_scripts=True,
        has_menu_entry=True,
    )
    update_plan = UpdatePlan(
        app_id="gimp",
        display_name="GIMP",
        package="gimp",
        current_version="2.10.34-1",
        new_version="2.10.36-2",
        architecture="amd64",
        container="deblauncher",
        apt_plan=sample_apt_plan(),
        has_install_scripts=False,
        reinstall=False,
    )
    data_folders = [
        {
            "path": "/home/user/.config/gimp",
            "size_bytes": 1200000,
            "mtime": 1797000000,
        },
        {
            "path": "/home/user/.cache/gimp",
            "size_bytes": 500,
            "mtime": 1797000000,
        },
    ]
    uninstall_plan = UninstallPlan(
        app_id="gimp",
        display_name="GIMP",
        package="gimp",
        container="deblauncher",
        apt_plan=AptPlan(
            removes=[
                AptEntry("gimp", "", ""),
                AptEntry("gimp-data", "", ""),
            ]
        ),
        data_folders=data_folders,
    )
    remove_all_plan = RemoveAllPlan(
        apps=controller.list_apps(),
        containers=[{"name": "deblauncher", "primary": True}],
        untracked_containers=[{"name": "deblauncher-2"}],
        data_folders=data_folders,
    )

    def header_buttons(dialog):
        root = dialog.get_child()
        if root is None:
            root = dialog
        buttons = []

        def visit(widget, in_header=False):
            if isinstance(widget, Adw.HeaderBar):
                in_header = True
            if (
                in_header
                and isinstance(widget, Gtk.Button)
                and widget.get_label()
            ):
                buttons.append(widget)
            child = widget.get_first_child()
            while child is not None:
                visit(child, in_header)
                child = child.get_next_sibling()

        visit(root)
        return buttons

    def cancel_button(dialog):
        buttons = [
            button
            for button in header_buttons(dialog)
            if not button.has_css_class("suggested-action")
            and not button.has_css_class("destructive-action")
        ]
        if not buttons:
            raise AssertionError("bouton Annuler ou Fermer introuvable")
        return buttons[0]

    def confirm_button(dialog):
        buttons = [
            button
            for button in header_buttons(dialog)
            if button.has_css_class("suggested-action")
            or button.has_css_class("destructive-action")
        ]
        if not buttons:
            raise AssertionError("bouton de confirmation introuvable")
        return buttons[0]

    runner = _Runner(1.0 if lent else 0.3)
    context = {"parent": None}

    def parent_or_fail():
        parent = context["parent"]
        if parent is None:
            raise AssertionError("fenêtre principale absente")
        return parent

    def check_template_dialog(name, factory, cancel_result, confirm_result):
        def action():
            parent = parent_or_fail()
            for select, expected in (
                (cancel_button, cancel_result),
                (confirm_button, confirm_result),
            ):
                events = []
                dialog = factory(lambda value, events=events: events.append(value))
                dialog.present(parent)
                runner.pump()
                button = select(dialog)
                button.emit("clicked")
                runner.pump(0.1)
                if not events:
                    raise AssertionError("le rappel de résultat n'a pas été appelé")
                if events[-1] != expected:
                    raise AssertionError(
                        "résultat inattendu : %r au lieu de %r"
                        % (events[-1], expected)
                    )
                try:
                    dialog.close()
                except Exception:
                    pass
                runner.pump(0.05)

        runner.screen(name, action)

    def check_alert_dialog(name, factory, response_id, expected):
        def action():
            parent = parent_or_fail()
            events = []
            dialog = factory(lambda value: events.append(value))
            dialog.present(parent)
            runner.pump()
            dialog.emit("response", response_id)
            runner.pump(0.1)
            if not events:
                raise AssertionError("le rappel de résultat n'a pas été appelé")
            if events[-1] != expected:
                raise AssertionError(
                    "résultat inattendu : %r au lieu de %r"
                    % (events[-1], expected)
                )
            try:
                dialog.close()
            except Exception:
                pass
            runner.pump(0.05)

        runner.screen(name, action)

    def screen_window():
        window = app_window.DebLauncherWindow(
            application=application,
            controller=controller,
            report=report,
        )
        context["parent"] = window
        window.present()
        runner.pump()
        counts = []
        for _ in range(3):
            rows = sum(
                1
                for widget in _walk(window.app_list_group)
                if isinstance(widget, Adw.ActionRow)
            )
            counts.append(rows)
            if len(counts) < 3:
                window._refresh_apps()
                runner.pump(0.1)
        if counts != [3, 3, 3]:
            raise AssertionError(
                "lignes dans le groupe : %s au lieu de 3 après chaque rafraîchissement"
                % counts
            )

    def screen_prerequisites_missing():
        window = app_prerequisites.PrerequisitesWindow(
            application=application,
            missing={"distrobox": True, "systemd": True, "python": False},
        )
        window.present()
        runner.pump()
        window.close()
        runner.pump(0.05)

    def screen_prerequisites_error():
        window = app_prerequisites.PrerequisitesWindow(
            application=application,
            error=("Démarrage impossible", "Erreur d'exemple pour le test H7."),
        )
        window.present()
        runner.pump()
        window.close()
        runner.pump(0.05)

    def screen_create_container_dialog():
        parent = parent_or_fail()
        events = []
        dialog = app_dialogs.CreateContainerDialog(
            "deblauncher",
            "debian:stable",
            lambda value: events.append(value),
        )
        dialog.present(parent)
        runner.pump()
        dialog.emit("response", "create")
        runner.pump(0.1)
        if events != [True]:
            raise AssertionError("rappel de création non appelé avec True")
        try:
            dialog.close()
        except Exception:
            pass
        runner.pump(0.05)

    def screen_orphan_dialog():
        parent = parent_or_fail()
        events = []
        dialog = app_dialogs.OrphanContainersDialog(
            controller.list_orphan_containers(),
            lambda name, action: events.append((name, action)),
        )
        dialog.present(parent)
        runner.pump()
        rows = {
            widget.get_title(): widget
            for widget in _walk(dialog)
            if isinstance(widget, Adw.ActionRow)
        }
        without_adopt = rows.get("deblauncher-3")
        if without_adopt is None:
            raise AssertionError("ligne deblauncher-3 absente")
        labels = [
            widget.get_label()
            for widget in _walk(without_adopt)
            if isinstance(widget, Gtk.Button)
        ]
        if app_dialogs._("_Adopt") in labels:
            raise AssertionError(
                "deblauncher-3 ne doit pas avoir de bouton Adopter"
            )
        with_adopt = rows.get("deblauncher-2")
        if with_adopt is None:
            raise AssertionError("ligne deblauncher-2 absente")
        labels = [
            widget.get_label()
            for widget in _walk(with_adopt)
            if isinstance(widget, Gtk.Button)
        ]
        if app_dialogs._("_Adopt") not in labels:
            raise AssertionError(
                "deblauncher-2 doit avoir un bouton Adopter"
            )
        button = cancel_button(dialog)
        button.emit("clicked")
        runner.pump(0.1)
        if events != [(None, "close")]:
            raise AssertionError(
                "rappel de fermeture inattendu : %r" % (events,)
            )
        try:
            dialog.close()
        except Exception:
            pass
        runner.pump(0.05)

    def screen_message_dialog_command():
        parent = parent_or_fail()
        dialog = app_dialogs.MessageDialog(
            "Suppression terminée",
            "Message d'exemple avec une commande.",
            command="flatpak uninstall --delete-data io.github.kekeamd.DebLauncher",
        )
        dialog.present(parent)
        runner.pump()
        buttons = [
            widget
            for widget in _walk(dialog)
            if isinstance(widget, Gtk.Button)
            and widget.get_icon_name() == "edit-copy-symbolic"
        ]
        if not buttons:
            raise AssertionError("bouton Copier absent")
        buttons[0].emit("clicked")
        runner.pump(0.1)
        if buttons[0].get_icon_name() != "object-select-symbolic":
            raise AssertionError("icône du bouton Copier non mise à jour")
        try:
            dialog.close()
        except Exception:
            pass
        runner.pump(0.05)

    def screen_settings_dialog():
        parent = parent_or_fail()
        errors = []
        dialog = app_dialogs.SettingsDialog(
            controller, on_error=lambda error: errors.append(error)
        )
        dialog.present(parent)
        runner.pump()
        dialog.close()
        runner.pump(0.05)
        if errors:
            raise AssertionError("erreur du dialogue de réglages : %r" % (errors,))

    def run_all():
        initial_messages = list(GTK_MESSAGES)
        initial_errors = list(PYTHON_ERRORS)
        GTK_MESSAGES.clear()
        PYTHON_ERRORS.clear()
        if initial_messages or initial_errors:
            runner.failed += 1
            print("ÉCHEC — Chargement des modules d'interface")
            for message in initial_messages:
                print("  GTK : %s" % message.strip())
            for error in initial_errors:
                print("  Exception : %s" % error.strip())

        runner.screen("Fenêtre principale avec trois applications", screen_window)
        runner.screen("PrerequisitesWindow avec prérequis manquants", screen_prerequisites_missing)
        runner.screen("PrerequisitesWindow avec erreur", screen_prerequisites_error)

        check_alert_dialog(
            "MessageDialog",
            lambda callback: app_dialogs.MessageDialog(
                "Message d'exemple",
                "Corps du message d'exemple.",
                on_close=lambda: callback("ok"),
            ),
            "ok",
            "ok",
        )
        runner.screen(
            "MessageDialog avec commande", screen_message_dialog_command
        )
        check_alert_dialog(
            "AssociationDialog",
            lambda callback: app_dialogs.AssociationDialog(callback),
            "accept",
            True,
        )
        runner.screen("CreateContainerDialog", screen_create_container_dialog)
        check_alert_dialog(
            "NoMenuEntryDialog",
            lambda callback: app_dialogs.NoMenuEntryDialog(callback),
            "install",
            True,
        )
        check_template_dialog(
            "InstallPlanDialog",
            lambda callback: app_dialogs.InstallPlanDialog(install_plan, callback),
            False,
            True,
        )
        check_template_dialog(
            "UpdatePlanDialog",
            lambda callback: app_dialogs.UpdatePlanDialog(update_plan, callback),
            False,
            True,
        )
        check_template_dialog(
            "UninstallDialog",
            lambda callback: app_dialogs.UninstallDialog(
                uninstall_plan, callback
            ),
            None,
            [],
        )
        check_template_dialog(
            "RemoveAllDialog",
            lambda callback: app_dialogs.RemoveAllDialog(remove_all_plan, callback),
            None,
            [],
        )
        runner.screen("OrphanContainersDialog", screen_orphan_dialog)
        runner.screen("SettingsDialog", screen_settings_dialog)

        parent = context["parent"]
        if parent is not None:
            parent.close()
            runner.pump(0.05)

    application = Adw.Application(
        application_id=TEST_APP_ID,
        flags=Gio.ApplicationFlags.NON_UNIQUE,
    )

    def on_activate(app):
        app.hold()
        GLib.idle_add(run_activation, app)
        return None

    def run_activation(app):
        try:
            run_all()
        finally:
            app.quit()
            app.release()
        return False

    application.connect("activate", on_activate)
    try:
        application.run([TEST_APP_ID])
    except Exception:
        PYTHON_ERRORS.append(traceback.format_exc())
        runner.failed += 1
        print("ÉCHEC — Boucle de l'application")
        for error in PYTHON_ERRORS:
            print("  Exception : %s" % error.strip())

    print("Bilan : %d OK, %d échec(s)." % (runner.ok, runner.failed))
    return 0 if runner.failed == 0 else 1


def build_parser():
    parser = argparse.ArgumentParser(
        description="Aide au test manuel H7 : test fumée de l'interface DebLauncher."
    )
    parser.add_argument(
        "--lent",
        action="store_true",
        help="garde chaque écran affiché 1 s au lieu de 0,3 s",
    )
    parser.add_argument(
        "--dans-flatpak",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.dans_flatpak:
        return _run_inside(args.lent)
    return launch_outer(args.lent)


if __name__ == "__main__":
    sys.exit(main())
