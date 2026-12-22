# Fichier réalisé avec une assistance IA.
"""Tests unitaires de l'interface de DebLauncher.

Ces tests ne demandent ni GTK ni Flatpak. Ils vérifient la cohérence des
fichiers sources : Blueprints, Python, ressources, traductions et empaquetage.
"""

import ast
import glob
import os
import re
import subprocess
import unittest
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_UI = os.path.join(ROOT, "src", "ui")
SRC_PY = os.path.join(ROOT, "src", "deblauncher")
AI_HEADER = "Fichier réalisé avec une assistance IA."

TEMPLATE_RE = re.compile(r"^template \$(\w+) : ([\w.]+) \{", re.MULTILINE)
HANDLER_RE = re.compile(r"=> \$(\w+)\(\)")
ACTION_RE = re.compile(r'action: "win\.(\w+)"')
BLUEPRINT_OBJECT_RE = re.compile(
    r"^[ \t]*(?:[A-Za-z_][\w-]*:[ \t]*)?[A-Z][\w.]*[ \t]+([A-Za-z_]\w*)[ \t]*\{",
    re.MULTILINE,
)
TEMPLATE_CHILD_RE = re.compile(
    r"^[ \t]*(\w+)[ \t]*=[ \t]*Gtk\.Template\.Child\(\)[ \t]*$",
    re.MULTILINE,
)
MSGID_RE = re.compile(r'_\("((?:[^"\\]|\\.)*)"\)')

PY_MSGID_RE = MSGID_RE

# Fichiers sans en-tête : le texte officiel de la licence GPL ne doit pas changer.
HEADER_EXEMPT = {"LICENSE"}


def read(path):
    """Lit un fichier texte en UTF-8."""
    with open(path, encoding="utf-8") as handle:
        return handle.read()


SKIP_DIRS = {
    ".git",
    ".flatpak-builder",
    "build",
    "builddir",
    "_build",
    "__pycache__",
    "initial",
}


def _skip_project_file(relative):
    if relative.endswith((".mo", ".pyc", ".gresource")):
        return True
    parts = relative.split(os.sep)
    return any(part in SKIP_DIRS for part in parts[:-1])


def _tracked_files():
    """Liste les fichiers suivis par Git, ou None si Git ne répond pas."""
    try:
        completed = subprocess.run(
            ["git", "-C", ROOT, "ls-files", "-z"],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    return [
        item.decode("utf-8", "surrogateescape")
        for item in completed.stdout.split(b"\0")
        if item
    ]


def project_files():
    """Liste les fichiers du projet, sans le dossier Git ni la documentation gelée."""
    tracked = _tracked_files()
    if tracked is not None:
        for relative in sorted(tracked):
            if _skip_project_file(relative):
                continue
            if os.path.isfile(os.path.join(ROOT, relative)):
                yield relative
        return
    for folder, dirs, names in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            relative = os.path.relpath(os.path.join(folder, name), ROOT)
            if _skip_project_file(relative):
                continue
            yield relative


def blueprint_files():
    """Liste les chemins des Blueprints."""
    return sorted(glob.glob(os.path.join(SRC_UI, "*.blp")))


def python_source_files():
    """Liste tous les fichiers Python de l'application, cœur compris."""
    return sorted(
        glob.glob(os.path.join(SRC_PY, "*.py"))
        + glob.glob(os.path.join(SRC_PY, "core", "*.py"))
    )


def python_classes():
    """Retourne les classes Python : gtype, fichiers et méthodes."""
    classes = {}
    for path in python_source_files():
        tree = ast.parse(read(path), filename=path)
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            gtype = None
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name)
                    and stmt.targets[0].id == "__gtype_name__"
                    and isinstance(stmt.value, ast.Constant)
                ):
                    gtype = stmt.value.value
            if gtype is None:
                continue
            methods = {
                stmt.name
                for stmt in node.body
                if isinstance(stmt, ast.FunctionDef)
            }
            source = read(path)
            lines = source.splitlines()
            class_source = "\n".join(lines[node.lineno - 1:node.end_lineno])
            match = re.search(
                r'@Gtk\.Template\(resource_path=config\.RESOURCE_UI_PATH \+ "/([^"]+)"\)\s+class '
                + node.name
                + r"\b",
                source,
            )
            resource = match.group(1) if match else None
            classes[gtype] = {
                "file": os.path.relpath(path, ROOT),
                "methods": methods,
                "resource": resource,
                "source": class_source,
            }
    return classes


def template_declarations():
    """Retourne le template de chaque Blueprint : gtype, parent, fichier."""
    declarations = {}
    for path in blueprint_files():
        text = read(path)
        matches = TEMPLATE_RE.findall(text)
        declarations[os.path.basename(path)] = {
            "file": path,
            "matches": matches,
            "text": text,
            "gtype": matches[0][0] if len(matches) == 1 else None,
            "parent": matches[0][1] if len(matches) == 1 else None,
        }
    return declarations


def parse_po(path):
    """Analyse un fichier PO simple : msgid sur une ligne, msgstr sur une ligne."""
    entries = {}
    duplicates = []
    msgid = None
    for raw in read(path).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("msgid "):
            msgid = ast.literal_eval(line[len("msgid "):])
        elif line.startswith("msgstr "):
            msgstr = ast.literal_eval(line[len("msgstr "):])
            if msgid in entries:
                duplicates.append(msgid)
            entries[msgid] = msgstr
            msgid = None
    return entries, duplicates


class GuiSkeletonTest(unittest.TestCase):
    """Vérifie la cohérence de l'interface de démonstration."""

    def test_every_project_file_has_ai_header(self):
        """Chaque fichier du projet porte l'en-tête d'assistance IA."""
        missing = []
        for relative in project_files():
            if os.path.basename(relative) in HEADER_EXEMPT:
                continue
            if relative.startswith("docs/diagrams/initial/"):
                continue
            try:
                beginning = read(os.path.join(ROOT, relative))[:400]
            except UnicodeDecodeError:
                # Un fichier binaire (image, archive) n'a pas d'en-tête texte.
                continue
            if AI_HEADER not in beginning:
                missing.append(relative)
        self.assertEqual(missing, [], "en-tête manquant : %s" % ", ".join(missing))

    def test_message_dialog_body_and_command_copy_button(self):
        """Le corps reste standard et la commande a un bouton Copier."""
        classes = python_classes()
        source = classes["MessageDialog"]["source"]
        self.assertIn("self.set_body(str(body))", source)
        self.assertNotIn("set_selectable(True)", source)
        self.assertIn("edit-copy-symbolic", source)
        self.assertIn("object-select-symbolic", source)

    def test_each_blueprint_has_one_template(self):
        """Chaque Blueprint contient un seul template, avec un parent valide."""
        for name, info in template_declarations().items():
            self.assertEqual(
                len(info["matches"]),
                1,
                "%s doit contenir exactement un template" % name,
            )
            self.assertIn(info["parent"], {"Adw.ApplicationWindow", "Adw.Dialog", "Adw.AlertDialog", "Adw.PreferencesDialog"})

    def test_templates_match_python_classes_and_resources(self):
        """Chaque template correspond à une classe Python et à une ressource déclarée."""
        declarations = template_declarations()
        classes = python_classes()
        resource_xml = ET.parse(os.path.join(SRC_UI, "ui.gresource.xml"))
        resource_files = {
            element.text
            for element in resource_xml.findall(".//gresource/file")
        }

        actual_blp = {os.path.basename(path) for path in blueprint_files()}
        self.assertEqual(set(declarations), actual_blp)
        self.assertEqual(
            {info["gtype"] for info in declarations.values()},
            set(classes),
        )
        for info in declarations.values():
            self.assertTrue(os.path.isfile(info["file"]))
            gtype = info["gtype"]
            cls = classes[gtype]
            expected_ui = os.path.basename(info["file"]).replace(".blp", ".ui")
            self.assertEqual(cls["resource"], expected_ui)
            self.assertRegex(cls["file"], r"^src/deblauncher/.*\.py$")

        actual_ui = {
            os.path.basename(path).replace(".blp", ".ui") for path in blueprint_files()
        }
        self.assertEqual(resource_files, actual_ui)

        meson_text = read(os.path.join(SRC_UI, "meson.build"))
        meson_inputs = set(re.findall(r"'([\w-]+\.blp)'", meson_text))
        self.assertEqual(meson_inputs, {os.path.basename(p) for p in blueprint_files()})

    def test_blueprint_handlers_and_actions_exist_in_python(self):
        """Les signaux et actions déclarés dans les Blueprints existent en Python."""
        declarations = template_declarations()
        classes = python_classes()
        for info in declarations.values():
            gtype = info["gtype"]
            handlers = set(HANDLER_RE.findall(info["text"]))
            self.assertTrue(
                handlers.issubset(classes[gtype]["methods"]),
                "gestionnaires manquants pour %s : %s"
                % (
                    gtype,
                    sorted(handlers - classes[gtype]["methods"]),
                ),
            )

        window_text = declarations["window.blp"]["text"]
        menu_actions = set(ACTION_RE.findall(window_text))
        window_source = read(os.path.join(SRC_PY, "window.py"))
        declared_actions = set(
            re.findall(r'"(\w+)": self\._on_\w+', window_source)
        )
        self.assertEqual(menu_actions, declared_actions)

    def test_template_children_exist_in_blueprint(self):
        """Chaque élément récupéré par Gtk.Template.Child() existe dans son Blueprint."""
        declarations = template_declarations()
        missing = []
        for gtype, cls in python_classes().items():
            resource = cls["resource"]
            if not resource or not resource.endswith(".ui"):
                continue
            blp_name = resource[:-len(".ui")] + ".blp"
            info = declarations.get(blp_name)
            identifiers = (
                set(BLUEPRINT_OBJECT_RE.findall(info["text"]))
                if info is not None
                else set()
            )
            for child in TEMPLATE_CHILD_RE.findall(cls["source"]):
                if child not in identifiers:
                    missing.append("%s:%s" % (blp_name, child))
        self.assertEqual(
            missing,
            [],
            "élément absent du Blueprint : %s" % ", ".join(missing),
        )

    def test_blueprint_handlers_are_template_callbacks(self):
        """Chaque rappel d'un Blueprint est décoré dans la classe associée."""
        declarations = template_declarations()
        classes = python_classes()
        missing = []
        for blp_name, info in declarations.items():
            gtype = info["gtype"]
            cls = classes.get(gtype)
            lines = cls["source"].splitlines() if cls is not None else []
            for name in HANDLER_RE.findall(info["text"]):
                found = any(
                    first.strip() == "@Gtk.Template.Callback()"
                    and second.strip().startswith("def %s(" % name)
                    for first, second in zip(lines, lines[1:])
                )
                if not found:
                    missing.append("%s:%s" % (blp_name, name))
        self.assertEqual(
            missing,
            [],
            "rappel sans @Gtk.Template.Callback() : %s" % ", ".join(missing),
        )

    def test_alert_dialogs_use_response_not_closed(self):
        """Les Adw.AlertDialog décident sur « response », jamais sur « closed »."""
        declarations = template_declarations()
        classes = python_classes()
        for info in declarations.values():
            if info["parent"] != "Adw.AlertDialog":
                continue
            self.assertNotIn(
                'connect("closed"',
                classes[info["gtype"]]["source"],
                "%s ne doit pas écouter closed" % info["gtype"],
            )
        text = read(os.path.join(SRC_PY, "dialogs.py"))
        start = text.index("def present_confirm")
        end = text.index("@Gtk.Template", start)
        self.assertNotIn('connect("closed"', text[start:end])

    def test_aucun_texte_francais_hors_traduction(self):
        """Les chaînes techniques ne contiennent pas de français."""
        paths = sorted(
            glob.glob(os.path.join(SRC_PY, "*.py"))
            + glob.glob(os.path.join(SRC_PY, "core", "*.py"))
        )
        paths += [
            os.path.join(ROOT, "src", "bin", "deblauncher-host"),
            os.path.join(ROOT, "src", "bin", "deblauncher-run"),
        ]
        accents = set("éèêàçùôîâ")
        words = {
            "le", "la", "les", "des", "une", "est", "pas",
            "pour", "avec", "conteneur", "paquet", "impossible",
            "invalide",
        }
        problems = []
        for path in paths:
            tree = ast.parse(read(path))
            excluded = set()
            for node in ast.walk(tree):
                if isinstance(
                    node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    body = node.body
                    if (
                        body
                        and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)
                    ):
                        excluded.add(id(body[0].value))
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == "_"
                ):
                    for argument in node.args:
                        if isinstance(argument, ast.Constant):
                            excluded.add(id(argument))
                if (
                    isinstance(node, ast.Assign)
                    and any(
                        isinstance(target, ast.Name)
                        and target.id == "FRENCH_MESSAGES"
                        for target in node.targets
                    )
                    and isinstance(node.value, ast.Dict)
                ):
                    for value in node.value.values:
                        if isinstance(value, ast.Constant):
                            excluded.add(id(value))
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.Constant)
                    and isinstance(node.value, str)
                    and id(node) not in excluded
                ):
                    continue
                text = node.value
                lowered = text.lower()
                found = set(re.findall(r"[a-zà-ÿ]+", lowered)) & words
                if any(character in accents for character in lowered) or found:
                    problems.append(
                        "%s:%d: %s"
                        % (os.path.relpath(path, ROOT), node.lineno, text)
                    )
        self.assertEqual(problems, [], "\n".join(problems))

    def test_french_translations_are_complete(self):
        """Chaque texte traduisible a une traduction française unique et non vide."""
        msgids = []
        for path in blueprint_files():
            for msgid in MSGID_RE.findall(read(path)):
                if msgid not in msgids:
                    msgids.append(msgid)
        for path in python_source_files():
            for msgid in PY_MSGID_RE.findall(read(path)):
                if msgid not in msgids:
                    msgids.append(msgid)

        entries, duplicates = parse_po(os.path.join(ROOT, "po", "fr.po"))
        entries.pop("", None)
        self.assertEqual(duplicates, [])
        self.assertEqual(set(entries), set(msgids))
        self.assertEqual(
            [msgid for msgid, text in entries.items() if not text],
            [],
        )
        self.assertIn("fr", read(os.path.join(ROOT, "po", "LINGUAS")).split())

    def test_close_request_guard_and_translations(self):
        """La fermeture est refusée pendant une opération, avec un message traduit."""
        window_source = read(os.path.join(SRC_PY, "window.py"))
        self.assertIn(
            'self.connect("close-request", self._on_close_request)', window_source
        )
        self.assertIn('_("Operation in progress")', window_source)
        self.assertIn(
            '_("Wait for the current operation to finish before closing DebLauncher.")',
            window_source,
        )
        entries, _duplicates = parse_po(os.path.join(ROOT, "po", "fr.po"))
        self.assertEqual(entries.get("Operation in progress"), "Opération en cours")
        self.assertEqual(
            entries.get(
                "Wait for the current operation to finish before closing DebLauncher."
            ),
            "Attendez la fin de l'opération en cours avant de fermer DebLauncher.",
        )

    def test_controller_messages_are_translated(self):
        """Chaque message du contrôleur a sa traduction dans po/fr.po."""
        entries, _duplicates = parse_po(os.path.join(ROOT, "po", "fr.po"))
        msgids = []
        for name in (
            "controller_common.py",
            "controller_apps.py",
            "controller_install.py",
        ):
            for msgid in PY_MSGID_RE.findall(read(os.path.join(SRC_PY, name))):
                if msgid not in msgids:
                    msgids.append(msgid)
        self.assertTrue(msgids)
        missing = [msgid for msgid in msgids if not entries.get(msgid)]
        self.assertEqual(missing, [])

    def test_python_sources_compile(self):
        """Les sources Python sont syntaxiquement valides."""
        for path in python_source_files():
            compile(read(path), path, "exec")
        entry = read(os.path.join(ROOT, "src", "io.github.kekeamd.DebLauncher.in"))
        compile(entry, "io.github.kekeamd.DebLauncher", "exec")
        template = read(os.path.join(SRC_PY, "config.py.in"))
        template = re.sub(r"@\w+@", "value", template)
        compile(template, "config.py.in", "exec")

    def test_uninstall_dialog_data_warning_and_none_row(self):
        """La fenêtre de désinstallation garde un groupe et affiche l'avertissement."""
        source = read(os.path.join(SRC_PY, "dialogs.py"))
        self.assertIn('if not model["folders"]:', source)
        self.assertIn('_add_action_row(self.data_group, _("None"))', source)
        self.assertNotIn("new_data_group", source)
        self.assertNotIn("info_group", source)
        self.assertNotIn("name_folders", source)
        self.assertNotIn("new_folders", source)
        blp = read(os.path.join(SRC_UI, "uninstall-dialog.blp"))
        self.assertIn('title: _("Application data")', blp)
        self.assertIn(
            'description: _("Some application data may not be listed and may remain after uninstalling.")',
            blp,
        )
        self.assertEqual(blp.count("Adw.ExpanderRow {"), 1)
        self.assertIn("expanded: false;", blp)
        self.assertIn('title: _("Places to check")', blp)
        self.assertEqual(blp.count("Adw.ActionRow {"), 6)
        for path in ("~/.config", "~/.cache", "~/.local/share", "~/.local/state"):
            self.assertIn('title: "%s";' % path, blp)
        self.assertNotIn('_("~/.', blp)
        self.assertNotIn("new_data_group", blp)
        self.assertNotIn("info_group", blp)
        self.assertNotIn("CheckButton", blp)

    def test_settings_defaults_match_specification(self):
        """Le réglage d'inactivité reste borné entre 30 secondes et 1 heure, 120 par défaut."""
        text = read(os.path.join(SRC_UI, "settings-dialog.blp"))
        marker = "Adw.SpinRow container_idle_stop_seconds {"
        start = text.index(marker)
        opening = text.index("{", start)
        depth = 0
        end = None
        for index in range(opening, len(text)):
            if text[index] == "{":
                depth += 1
            elif text[index] == "}":
                depth -= 1
                if depth == 0:
                    end = index + 1
                    break
        self.assertIsNotNone(end)
        widget = text[start:end]
        self.assertIn("adjustment: Gtk.Adjustment", widget)
        self.assertIn("lower: 30;", widget)
        self.assertIn("upper: 3600;", widget)
        self.assertIn("value: 120;", widget)

    def test_packaging_files_are_consistent(self):
        """Le manifeste, le fichier .desktop et le metainfo utilisent le même identifiant."""
        app_id = "io.github.kekeamd.DebLauncher"
        manifest = read(os.path.join(ROOT, app_id + ".yml"))
        self.assertIn("app-id: " + app_id, manifest)
        self.assertIn("command: " + app_id, manifest)
        self.assertIn("org.gnome.Platform", manifest)
        self.assertIn("--talk-name=org.freedesktop.Flatpak", manifest)
        self.assertIn(
            "--filesystem=~/.local/share/flatpak/app/" + app_id + ":ro",
            manifest,
        )
        self.assertIn("--filesystem=/var/lib/flatpak/app/" + app_id + ":ro", manifest)

        desktop = read(os.path.join(ROOT, "data", app_id + ".desktop"))
        self.assertIn("Exec=" + app_id, desktop)
        self.assertIn("Icon=" + app_id, desktop)

        metainfo = ET.parse(
            os.path.join(ROOT, "data", app_id + ".metainfo.xml")
        ).getroot()
        self.assertEqual(metainfo.findtext("id"), app_id)
        self.assertEqual(metainfo.findtext("project_license"), "GPL-3.0-only")
        launchable = metainfo.find("launchable")
        self.assertEqual(launchable.text, app_id + ".desktop")

        icon = os.path.join(
            ROOT, "data", "icons", "hicolor", "scalable", "apps", app_id + ".svg"
        )
        self.assertTrue(os.path.exists(icon))

        meson = read(os.path.join(ROOT, "src", "meson.build"))
        src_root = os.path.join(ROOT, "src")
        for path in python_source_files():
            relative = os.path.relpath(path, src_root).replace(os.sep, "/")
            self.assertIn("'%s'" % relative, meson)


if __name__ == "__main__":
    unittest.main()
