# Fichier réalisé avec une assistance IA.
"""Vérifie qu'aucun texte anglais n'atteint une interface en français.

Chaque scénario construit le texte affiché avec les fonctions réelles de
l'interface, sous une traduction française compilée depuis `po/fr.po`.
"""

import gettext
import os
import re
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)
ROOT = os.path.dirname(TESTS_DIR)

from langue_fr import InterfaceEnFrancais, mots_anglais  # noqa: E402
from test_controller import (  # noqa: E402
    ControllerTestBase,
    FakePrompts,
    base_state,
    configure_install_responses,
    make_app,
    make_container,
)

from deblauncher import ui_messages, ui_model  # noqa: E402
from deblauncher.controller import ControllerError  # noqa: E402
from deblauncher.core.constants import (  # noqa: E402
    OP_UPDATE,
    PRIMARY_CONTAINER,
)
from deblauncher.core.host_bridge import HostBridgeError  # noqa: E402
from deblauncher.error_texts import host_error_text  # noqa: E402

DESKTOP_PATH = "/home/user/.local/share/applications/io.github.kekeamd.DebLauncher.gimp.desktop"
DATA_PATH = "/home/user/.config/gimp"


def texte_messages(messages):
    """Rassemble les textes affichés par les fonctions de l'interface."""
    lines = []
    for message in messages:
        for item in message:
            lines.append(str(item))
    return "\n".join(lines)


def texte_notices(notices):
    """Rassemble les textes des avis de démarrage."""
    lines = []
    for notice in notices:
        lines.append(str(notice.get("heading", "")))
        lines.append(str(notice.get("body", "")))
    return "\n".join(lines)


class LangueBaseTest(ControllerTestBase):
    """Socle des tests avec une interface en français."""

    def setUp(self):
        super().setUp()
        self.interface = InterfaceEnFrancais()
        self.interface.__enter__()
        self.addCleanup(self.interface.__exit__, None, None, None)

    def gimp_app(self, **overrides):
        values = {
            "app_id": "gimp",
            "package": "gimp",
            "version": "2.0-1",
            "desktop_paths": [DESKTOP_PATH],
            "icon_paths": [],
            "hints": ["gimp", "GIMP"],
        }
        values.update(overrides)
        return make_app(**values)

    def erreur_affichee(self, action):
        with self.assertRaises(ControllerError) as context:
            action()
        heading, body = ui_model.error_message(context.exception)
        return heading + "\n" + body


class CasLangueTest(LangueBaseTest):
    def test_mise_a_jour_meme_version(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.0-1")
        texte = self.erreur_affichee(
            lambda: self.controller.update_app("gimp", self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "La version 2.0-1 n'est pas plus récente que la version installée 2.0-1.",
            texte,
        )

    def test_mise_a_jour_version_plus_ancienne(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="1.9-1")
        texte = self.erreur_affichee(
            lambda: self.controller.update_app("gimp", self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "La version 1.9-1 est plus ancienne que la version installée 2.0-1.",
            texte,
        )

    def test_version_enregistree_illisible(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.1-1")
        self.controller.state["apps"][0]["version"] = "2.0 beta"
        texte = self.erreur_affichee(
            lambda: self.controller.update_app("gimp", self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "La version 2.1-1 ne peut pas être comparée avec la version installée.",
            texte,
        )

    def test_metadonnees_deb_invalides(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.1-1")
        self.host.responses["read-deb-metadata"] = {
            "package": "gimp",
            "version": "1.0 beta",
            "architecture": "amd64",
            "has_install_scripts": False,
            "has_menu_entry": True,
        }
        texte = self.erreur_affichee(
            lambda: self.controller.update_app("gimp", self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn("Métadonnées du paquet .deb invalides.", texte)

    def test_architecture_incompatible(self):
        app = self.gimp_app(version="2.0-1")
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        configure_install_responses(self.host, package="gimp", version="2.1-1")
        self.host.responses["read-deb-metadata"] = {
            "package": "gimp",
            "version": "2.1-1",
            "architecture": "arm64",
            "has_install_scripts": False,
            "has_menu_entry": True,
        }
        texte = self.erreur_affichee(
            lambda: self.controller.update_app("gimp", self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "L'architecture du paquet ne correspond pas à l'application.", texte
        )

    def test_echec_demarrage_conteneur_garde_la_sortie_brute(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.set_container_running(PRIMARY_CONTAINER, False)
        self.host.responses["start-container"] = HostBridgeError(
            "start_failed", "english message", "STDERR-BRUT"
        )
        texte = self.erreur_affichee(
            lambda: self.controller.install_deb(self.make_source(), FakePrompts())
        )
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn("Le conteneur n'a pas pu être démarré.", texte)
        self.assertEqual(texte.split("Détails techniques :", 1)[1].strip(), "STDERR-BRUT")

    def test_echec_minuterie_avertissement_traduit(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["arm-idle-timer"] = HostBridgeError(
            "timer_failed", "english message", "BRUT"
        )
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        texte = texte_messages(ui_messages.warning_messages(result))
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "L'arrêt automatique du conteneur deblauncher n'a pas pu être programmé.",
            texte,
        )
        self.assertEqual(texte.split("Détails techniques :", 1)[1].strip(), "BRUT")

    def test_bibliotheques_audio_echec_non_bloquant(self):
        self.startup_with(base_state(containers=[make_container()]))
        configure_install_responses(self.host)
        self.host.responses["install-deb"]["base_libraries"] = {
            "installed": ["libasound2t64"],
            "result": {
                "returncode": 100,
                "stdout": "",
                "stderr": "E: audio brut\n",
            },
        }
        result = self.controller.install_deb(self.make_source(), FakePrompts())
        self.assertEqual(result["status"], "installed")
        texte = texte_messages(ui_messages.warning_messages(result))
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn(
            "Les bibliothèques audio de base n'ont pas pu être installées "
            "dans le conteneur. Certaines applications risquent de ne pas "
            "démarrer ou de ne pas avoir de son.",
            texte,
        )
        self.assertEqual(
            texte.split("Détails techniques :", 1)[1].strip(),
            "E: audio brut",
        )

    def test_desinstallation_partielle(self):
        containers = [
            make_container(PRIMARY_CONTAINER, True, 0),
            make_container("deblauncher-2", False, 1),
        ]
        app = self.gimp_app(container="deblauncher-2")
        self.startup_with(base_state(apps=[app], containers=containers))
        self.host.responses["uninstall-package"] = {
            "remove": {"returncode": 0, "stdout": "", "stderr": ""},
            "autoremove": {"returncode": 0, "stdout": "", "stderr": ""},
            "clean": {"returncode": 0, "stdout": "", "stderr": ""},
        }

        def remove_file(payload):
            raise HostBridgeError("invalid_path", "english message")

        self.host.responses["remove-managed-file"] = remove_file

        def check_running(payload):
            if payload.get("app_id"):
                return {"running": False, "references": []}
            return {
                "running": True,
                "references": [
                    {
                        "pid": 99,
                        "container": "deblauncher-2",
                        "app_id": "leftover",
                    }
                ],
            }

        self.host.responses["check-app-running"] = check_running
        result = self.controller.uninstall_app("gimp", [])
        self.assertEqual(result["status"], "partial")
        texte = texte_messages(ui_messages.uninstall_messages(result))
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn("Désinstallation incomplète", texte)
        self.assertIn(
            "Le conteneur secondaire deblauncher-2 est encore utilisé.", texte
        )

    def test_suppression_totale_partielle(self):
        app = self.gimp_app()
        self.startup_with(base_state(apps=[app], containers=[make_container()]))
        self.host.responses["destroy-container"] = HostBridgeError(
            "destroy_failed", "english message", "RAW-REMOVE"
        )
        result = self.controller.remove_all([], confirmed=True)
        self.assertEqual(result["status"], "partial")
        texte = texte_messages(ui_messages.remove_all_messages(result))
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn("Suppression incomplète", texte)
        self.assertIn("RAW-REMOVE", texte)

    def test_operation_interrompue_non_resolue(self):
        app = self.gimp_app()
        state = base_state(apps=[app], containers=[make_container()])
        state["pending_operation"] = {
            "type": OP_UPDATE,
            "container_name": PRIMARY_CONTAINER,
            "package_name": "gimp",
            "previous_version": "1.0-1",
            "step": "updating",
            "created_paths": [DESKTOP_PATH],
            "data_paths_to_delete": [DATA_PATH],
            "started_at": "2026-12-17T11:55:00+00:00",
        }
        self.store.save(state)
        self.host.responses["repair-dpkg"] = HostBridgeError(
            "host_error", "english message"
        )
        report = self.controller.startup()
        self.assertIsNotNone(report.unresolved_operation)
        notices = ui_model.startup_notices(report)
        texte = texte_notices(notices)
        self.assertEqual(mots_anglais(texte), [])
        self.assertIn("fichiers du bureau", texte)
        self.assertIn("dossiers de données", texte)

    def test_avertissement_des_donnees_traduit(self):
        self.assertEqual(
            gettext.gettext(
                "Some application data may not be listed and may remain after "
                "uninstalling."
            ),
            "Certaines données de l'application ne sont peut-être pas listées "
            "et peuvent rester après la désinstallation.",
        )
        translations = {
            "Places to check": "Emplacements à vérifier",
            "Settings": "Réglages",
            "Cache": "Cache",
            "Data": "Données",
            "History and logs": "Historique et journaux",
            "Keyring (KWallet, GNOME Keyring)": (
                "Trousseau de clés (KWallet, GNOME Keyring)"
            ),
            "Passwords and sign-in tokens": (
                "Mots de passe et jetons de connexion"
            ),
            "Project folders": "Dossiers de vos projets",
            "Hidden folders that the application may create in a project": (
                "Dossiers cachés que l'application peut créer dans un projet"
            ),
        }
        for msgid, expected in translations.items():
            with self.subTest(msgid=msgid):
                self.assertEqual(gettext.gettext(msgid), expected)

    def test_erreur_pont_au_demarrage(self):
        heading, body = ui_model.error_message(
            HostBridgeError("flatpak_active_missing", "english message", "détail")
        )
        texte = heading + "\n" + body
        self.assertEqual(mots_anglais(texte), [])
        self.assertEqual(heading, "Échec de l'opération")
        self.assertIn(
            "Le lien stable du Flatpak est absent ou invalide.", texte
        )
        self.assertIn("détail", texte.split("Détails techniques :", 1)[1])


class TextesErreurTest(unittest.TestCase):
    def _codes(self):
        host_path = os.path.join(ROOT, "src", "bin", "deblauncher-host")
        bridge_path = os.path.join(
            ROOT, "src", "deblauncher", "core", "host_bridge.py"
        )
        codes = set()
        for path in (host_path, bridge_path):
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            codes.update(
                re.findall(r'(?:HostError|HostBridgeError)\(\s*"([^"]+)"', text)
            )
        with open(host_path, encoding="utf-8") as handle:
            host_text = handle.read()
        codes.update(re.findall(r'"code"\s*:\s*"([^"]+)"', host_text))
        return sorted(codes)

    def test_chaque_code_erreur_a_sa_phrase(self):
        codes = self._codes()
        self.assertTrue(codes)
        default = host_error_text("code_inconnu")
        with InterfaceEnFrancais():
            for code in codes:
                with self.subTest(code=code):
                    phrase = host_error_text(code)
                    self.assertTrue(phrase)
                    self.assertNotEqual(phrase, default)
                    self.assertEqual(mots_anglais(phrase), [])
        for code in codes:
            with self.subTest(code=code):
                self.assertTrue(host_error_text(code))

    def test_outil_traduit_les_messages(self):
        with InterfaceEnFrancais():
            self.assertEqual(
                gettext.gettext("Operation failed"), "Échec de l'opération"
            )


class TextesStatiquesTest(unittest.TestCase):
    def test_aucun_texte_brut_dans_les_modules_ui(self):
        sources = [
            os.path.join(ROOT, "src", "deblauncher", "ui_messages.py"),
            os.path.join(ROOT, "src", "deblauncher", "ui_model.py"),
        ]
        for name in sorted(os.listdir(os.path.join(ROOT, "src", "deblauncher"))):
            if name.startswith("controller") and name.endswith(".py"):
                sources.append(
                    os.path.join(ROOT, "src", "deblauncher", name)
                )
        pattern = re.compile(r"\bstr\(\s*(?:error|exc|err)\s*\)")
        problems = []
        for path in sources:
            with open(path, encoding="utf-8") as handle:
                for lineno, line in enumerate(handle, 1):
                    if pattern.search(line) or "_host_error_detail" in line:
                        problems.append(
                            "%s:%d: %s"
                            % (
                                os.path.relpath(path, ROOT),
                                lineno,
                                line.strip(),
                            )
                        )
        self.assertEqual(problems, [], "\n".join(problems))


if __name__ == "__main__":
    unittest.main()
