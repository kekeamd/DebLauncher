# Fichier réalisé avec une assistance IA.
"""Tests légers de l'outil guidé du parcours interface."""

import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest

import aide_parcours_interface as parcours


class ListeEtapesTest(unittest.TestCase):
    def test_identifiants_uniques_et_ordre_attendu(self):
        identifiants = [etape["id"] for etape in parcours.ETAPES]
        self.assertEqual(len(identifiants), len(set(identifiants)))
        self.assertEqual(identifiants, parcours.TITRES_ATTENDUS)

    def test_chaque_etape_a_un_titre_et_un_texte_a_faire(self):
        for etape in parcours.ETAPES:
            with self.subTest(etape=etape["id"]):
                self.assertTrue(etape["titre"].strip())
                self.assertTrue(etape["faire"].strip())
                self.assertIsInstance(etape["questions"], list)
                self.assertIsInstance(etape["notes"], list)

    def test_depuis_inconnu_echoue_avec_message(self):
        sortie = io.StringIO()
        with contextlib.redirect_stderr(sortie), \
             contextlib.redirect_stdout(io.StringIO()):
            code = parcours.main(["demarrer", "--depuis", "H0.0"])
        self.assertNotEqual(code, 0)
        self.assertIn("Étape inconnue", sortie.getvalue())


class ReecritureLanceurTest(unittest.TestCase):
    TEXTE = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=DL Test App\n"
        "TryExec=/chemin/stable/deblauncher-run\n"
        "Exec=/chemin/stable/deblauncher-run --container deblauncher "
        "--app-id dl-test-app -- dl-test-app\n"
        "Icon=/chemin/icone.svg\n"
        "Comment=Ne pas toucher /chemin/stable/deblauncher-run ici\n"
    )

    def test_reecriture_limitee_a_tryexec_et_exec(self):
        nouveau = parcours.reecrire_lanceur(
            self.TEXTE, "/chemin/stable/deblauncher-run",
            "/ancien/chemin/deblauncher-run",
        )
        self.assertIn("TryExec=/ancien/chemin/deblauncher-run\n", nouveau)
        self.assertIn(
            "Exec=/ancien/chemin/deblauncher-run --container deblauncher",
            nouveau,
        )
        self.assertIn("Icon=/chemin/icone.svg\n", nouveau)
        self.assertIn(
            "Comment=Ne pas toucher /chemin/stable/deblauncher-run ici\n",
            nouveau,
        )
        self.assertIn("Name=DL Test App\n", nouveau)
        self.assertEqual(
            nouveau.replace("/ancien/chemin/deblauncher-run",
                            "/chemin/stable/deblauncher-run"),
            self.TEXTE,
        )

    def test_sauvegarde_et_restauration_a_l_octet_pres(self):
        with tempfile.TemporaryDirectory() as dossier:
            lanceur = Path(dossier) / "entree.desktop"
            originale = self.TEXTE.replace("\n", "\r\n").encode("utf-8")
            lanceur.write_bytes(originale)
            sauvegarde = Path(dossier) / "sauvegarde"
            parcours.sauvegarder_lanceur(lanceur, sauvegarde)
            texte = originale.decode("utf-8")
            nouveau = parcours.reecrire_lanceur(
                texte, "/chemin/stable/deblauncher-run",
                parcours.ANCIEN_CHEMIN_LANCEUR,
            )
            lanceur.write_bytes(nouveau.encode("utf-8"))
            self.assertNotEqual(lanceur.read_bytes(), originale)
            chemin = parcours.restaurer_lanceur(sauvegarde)
            self.assertEqual(chemin, lanceur)
            self.assertEqual(lanceur.read_bytes(), originale)


class RapportTest(unittest.TestCase):
    def test_rapport_contient_une_section_par_etape(self):
        resultats = [
            {
                "id": etape["id"],
                "titre": etape["titre"],
                "statut": "ok" if index % 2 == 0 else "echec",
                "verifications": [
                    {
                        "label": "vérification %d" % index,
                        "ok": index % 2 == 0,
                        "detail": "détail",
                    }
                ],
                "questions": [
                    {
                        "question": "Voyez-vous l'écran ?",
                        "oui": index % 2 == 0,
                        "commentaire": "commentaire %d" % index,
                    }
                ],
            }
            for index, etape in enumerate(parcours.ETAPES)
        ]
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "rapport.md"
            parcours.ecrire_rapport(
                chemin, resultats, date_texte="2026-12-19 10:00:00"
            )
            texte = chemin.read_text(encoding="utf-8")
        self.assertIn("# Rapport du parcours guidé DebLauncher", texte)
        self.assertIn("Date : 2026-12-19 10:00:00", texte)
        self.assertEqual(
            texte.count("## "),
            len(parcours.ETAPES),
        )
        for etape in parcours.ETAPES:
            self.assertIn(
                "## %s — %s" % (etape["id"], etape["titre"]), texte
            )
        self.assertIn("- [OK] vérification 0", texte)
        self.assertIn("- [ÉCHEC] vérification 1", texte)
        self.assertIn("- [o] Voyez-vous l'écran ?", texte)
        self.assertIn("- [n] Voyez-vous l'écran ?", texte)
        self.assertIn("Commentaire : commentaire 1", texte)


if __name__ == "__main__":
    unittest.main()
