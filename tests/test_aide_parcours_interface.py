# Fichier réalisé avec une assistance IA.
"""Tests légers de l'outil guidé du parcours interface."""

import contextlib
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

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

    def test_orphelins_avant_les_desinstallations(self):
        identifiants = [etape["id"] for etape in parcours.ETAPES]
        index_orphelins = identifiants.index("H4.12")
        self.assertLess(index_orphelins, identifiants.index("H4.14"))
        self.assertLess(index_orphelins, identifiants.index("H4.15"))
        self.assertEqual(
            parcours.ETAPES_PAR_ID["H4.12"]["titre"],
            "Conteneurs orphelins",
        )
        self.assertIn("H4.13", identifiants)
        self.assertEqual(
            parcours.ETAPES_PAR_ID["H4.13"]["titre"],
            "Réinstaller une application récupérée",
        )

    def test_instruction_h417_donne_le_bon_deb(self):
        self.assertIn(
            "dl-test-app_1.0_all.deb",
            parcours.instruction_h417({"apps": []}),
        )
        installee = {
            "apps": [
                {
                    "package_name": "dl-test-app",
                    "version": "1.0",
                    "status": "ok",
                    "repair_reason": "",
                }
            ]
        }
        self.assertIn(
            "dl-test-app_2.0_all.deb",
            parcours.instruction_h417(installee),
        )
        a_reparer = {
            "apps": [
                {
                    "package_name": "dl-test-app",
                    "version": "2.0",
                    "status": "needs_repair",
                    "repair_reason": "recovered",
                }
            ]
        }
        texte = parcours.instruction_h417(a_reparer)
        self.assertIn("Réinstaller", texte)
        self.assertIn("dl-test-app_2.0_all.deb", texte)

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


class RaccourciRapportTest(unittest.TestCase):
    def test_lien_cree_vers_la_cible(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            cible = dossier / "rapport.md"
            cible.write_text("rapport", encoding="utf-8")
            lien = dossier / "raccourci.md"
            parcours.creer_raccourci_rapport(lien=lien, cible=cible)
            self.assertTrue(lien.is_symlink())
            self.assertEqual(lien.resolve(), cible.resolve())

    def test_deuxieme_appel_ne_change_rien(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            cible = dossier / "rapport.md"
            cible.write_text("rapport", encoding="utf-8")
            lien = dossier / "raccourci.md"
            parcours.creer_raccourci_rapport(lien=lien, cible=cible)
            avant = os.lstat(lien)
            parcours.creer_raccourci_rapport(lien=lien, cible=cible)
            apres = os.lstat(lien)
            self.assertEqual(avant.st_ino, apres.st_ino)
            self.assertEqual(os.readlink(lien), str(cible))

    def test_lien_vers_autre_cible_est_remplace(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            autre = dossier / "autre.md"
            autre.write_text("autre", encoding="utf-8")
            cible = dossier / "rapport.md"
            cible.write_text("rapport", encoding="utf-8")
            lien = dossier / "raccourci.md"
            os.symlink(autre, lien)
            parcours.creer_raccourci_rapport(lien=lien, cible=cible)
            self.assertTrue(lien.is_symlink())
            self.assertEqual(lien.resolve(), cible.resolve())

    def test_vrai_fichier_non_modifie(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            cible = dossier / "rapport.md"
            cible.write_text("rapport", encoding="utf-8")
            lien = dossier / "raccourci.md"
            lien.write_text("contenu conservé", encoding="utf-8")
            sortie = io.StringIO()
            with contextlib.redirect_stdout(sortie):
                parcours.creer_raccourci_rapport(lien=lien, cible=cible)
            self.assertFalse(lien.is_symlink())
            self.assertEqual(lien.read_text(encoding="utf-8"), "contenu conservé")
            self.assertIn("Avertissement", sortie.getvalue())


class DeplacementEtatH412Test(unittest.TestCase):
    def _lancer_action(self, dossier, en_cours=False):
        data = dossier / "data"
        cache = dossier / "cache"
        data.mkdir()
        cache.mkdir()
        with mock.patch.multiple(
            parcours,
            STATE_PATH=data / "state.json",
            STATE_BACKUP_PATH=cache / "state-sauvegarde.json",
            STATE_BAK_PATH=data / "state.json.bak",
            STATE_BAK_BACKUP_PATH=cache / "state-sauvegarde.json.bak",
            CACHE_DIR=cache,
            _flatpak_en_cours=mock.Mock(return_value=en_cours),
            _attendre_entree=mock.Mock(),
        ):
            sortie = io.StringIO()
            with contextlib.redirect_stdout(sortie):
                parcours.action_h412({})
        return data, cache, sortie.getvalue()

    def test_action_h412_deplace_state_et_copie_bak(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            data = dossier / "data"
            cache = dossier / "cache"
            data.mkdir()
            cache.mkdir()
            (data / "state.json").write_text("etat", encoding="utf-8")
            (data / "state.json.bak").write_text("copie", encoding="utf-8")
            with mock.patch.multiple(
                parcours,
                STATE_PATH=data / "state.json",
                STATE_BACKUP_PATH=cache / "state-sauvegarde.json",
                STATE_BAK_PATH=data / "state.json.bak",
                STATE_BAK_BACKUP_PATH=cache / "state-sauvegarde.json.bak",
                CACHE_DIR=cache,
                _flatpak_en_cours=mock.Mock(return_value=False),
                _attendre_entree=mock.Mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    parcours.action_h412({})
            self.assertFalse((data / "state.json").exists())
            self.assertFalse((data / "state.json.bak").exists())
            self.assertEqual(
                (cache / "state-sauvegarde.json").read_text(encoding="utf-8"),
                "etat",
            )
            self.assertEqual(
                (cache / "state-sauvegarde.json.bak").read_text(
                    encoding="utf-8"
                ),
                "copie",
            )

    def test_action_h412_sans_fichier_etat(self):
        with tempfile.TemporaryDirectory() as dossier:
            _data, cache, sortie = self._lancer_action(Path(dossier))
            self.assertIn("déjà absents", sortie)
            self.assertFalse((cache / "state-sauvegarde.json").exists())
            self.assertFalse((cache / "state-sauvegarde.json.bak").exists())

    def test_action_h412_refuse_si_deblauncher_ouvert(self):
        with tempfile.TemporaryDirectory() as dossier:
            dossier = Path(dossier)
            data = dossier / "data"
            cache = dossier / "cache"
            data.mkdir()
            cache.mkdir()
            (data / "state.json").write_text("etat", encoding="utf-8")
            (data / "state.json.bak").write_text("copie", encoding="utf-8")
            with mock.patch.multiple(
                parcours,
                STATE_PATH=data / "state.json",
                STATE_BACKUP_PATH=cache / "state-sauvegarde.json",
                STATE_BAK_PATH=data / "state.json.bak",
                STATE_BAK_BACKUP_PATH=cache / "state-sauvegarde.json.bak",
                CACHE_DIR=cache,
                _flatpak_en_cours=mock.Mock(return_value=True),
                _attendre_entree=mock.Mock(),
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    parcours.action_h412({})
            self.assertEqual(
                (data / "state.json").read_text(encoding="utf-8"), "etat"
            )
            self.assertEqual(
                (data / "state.json.bak").read_text(encoding="utf-8"),
                "copie",
            )


class DossiersVarianteH414Test(unittest.TestCase):
    def test_h414_cree_le_dossier_variante_et_le_demande(self):
        etape = parcours.ETAPES_PAR_ID["H4.14"]
        self.assertIs(etape["avant"], parcours.action_avant_h414)
        self.assertIn("Données de l'application", etape["faire"])
        self.assertIn("~/.config/dl-test-app-desktop", etape["faire"])
        self.assertTrue(
            any(
                "~/.config/dl-test-app-desktop" in question
                and "Données de l'application" in question
                for question in etape["questions"]
            )
        )
        self.assertTrue(
            any(
                "avertissement" in question
                and "Emplacements à vérifier" in question
                and "6 emplacements" in question
                for question in etape["questions"]
            )
        )
        self.assertNotIn("Dossiers trouvés par nom", etape["faire"])
        self.assertFalse(
            any("Dossiers trouvés par nom" in question for question in etape["questions"])
        )
        with tempfile.TemporaryDirectory() as dossier:
            with mock.patch.object(
                parcours.Path, "home", return_value=Path(dossier)
            ):
                parcours.action_avant_h414({})
            cible = Path(dossier) / ".config" / "dl-test-app-desktop"
            self.assertTrue(cible.is_dir())
            self.assertEqual(list(cible.iterdir()), [])

    def test_h414_verifie_la_disparition_du_dossier_variante(self):
        with tempfile.TemporaryDirectory() as dossier:
            cible = Path(dossier) / ".config" / "dl-test-app-desktop"
            cible.mkdir(parents=True)
            with mock.patch.object(
                parcours.Path, "home", return_value=Path(dossier)
            ), mock.patch.object(
                parcours, "lire_etat", return_value={}
            ), mock.patch.object(
                parcours, "conteneurs_deblauncher", return_value=[]
            ), mock.patch.object(
                parcours,
                "_version_paquet",
                side_effect=lambda _conteneur, paquet: (
                    (True, "") if paquet == "figlet" else (True, "xterm")
                ),
            ):
                verifications = parcours.verif_h414({})
                par_label = {
                    verification["label"]: verification["ok"]
                    for verification in verifications
                }
                self.assertFalse(
                    par_label["dossier de données variante supprimé"]
                )
                cible.rmdir()
                verifications = parcours.verif_h414({})
                par_label = {
                    verification["label"]: verification["ok"]
                    for verification in verifications
                }
                self.assertTrue(
                    par_label["dossier de données variante supprimé"]
                )


class BibliothequesAudioH41Test(unittest.TestCase):
    def test_libpulse0_et_libasound2t64_presents(self):
        with mock.patch.object(
            parcours,
            "_version_paquet",
            side_effect=[(True, "1.2.12"), (True, "1.2.12")],
        ) as version:
            resultat = parcours._verif_bibliotheques_audio()
        self.assertTrue(resultat["ok"])
        self.assertIn("libpulse0", resultat["detail"])
        self.assertIn("libasound2*", resultat["detail"])
        self.assertEqual(
            version.call_args_list[0][0], ("deblauncher", "libpulse0")
        )
        self.assertEqual(
            version.call_args_list[1][0], ("deblauncher", "libasound2t64")
        )

    def test_libasound2_utilise_si_libasound2t64_absent(self):
        with mock.patch.object(
            parcours,
            "_version_paquet",
            side_effect=[(True, "1.2.12"), (True, ""), (True, "1.2.12")],
        ) as version:
            resultat = parcours._verif_bibliotheques_audio()
        self.assertTrue(resultat["ok"])
        self.assertEqual(version.call_count, 3)
        self.assertEqual(
            version.call_args_list[2][0], ("deblauncher", "libasound2")
        )

    def test_bibliotheque_absente_marque_echec(self):
        with mock.patch.object(
            parcours,
            "_version_paquet",
            side_effect=[(True, ""), (True, ""), (True, "")],
        ):
            resultat = parcours._verif_bibliotheques_audio()
        self.assertFalse(resultat["ok"])
        self.assertIn("absent", resultat["detail"])

    def test_requete_impossible_marque_echec(self):
        with mock.patch.object(
            parcours, "_version_paquet", return_value=(False, "podman indisponible")
        ):
            resultat = parcours._verif_bibliotheques_audio()
        self.assertFalse(resultat["ok"])
        self.assertIn("requête impossible", resultat["detail"])


class NoteH57Test(unittest.TestCase):
    def test_h57_contient_la_note_et_l_affiche(self):
        etape = parcours.ETAPES_PAR_ID["H5.7"]
        note = (
            "Si DebLauncher a été installé avec un fichier .flatpak (autre PC), "
            "ne recompilez pas : réinstallez le même fichier, sans "
            "--delete-data, avec : flatpak install --user --reinstall "
            "DebLauncher.flatpak"
        )
        self.assertEqual(etape["notes"], [note])
        sortie = io.StringIO()
        with mock.patch.object(
            parcours, "_attendre_action", return_value="q"
        ), contextlib.redirect_stdout(sortie):
            resultat = parcours._executer_etape(etape, 6, 7, {}, {})
        self.assertEqual(resultat, "quitter")
        self.assertIn("Note : %s" % note, sortie.getvalue())


class VerrouH55Test(unittest.TestCase):
    def test_h55_n_a_plus_de_fonction_avant(self):
        etape = parcours.ETAPES_PAR_ID["H5.5"]
        self.assertIsNone(etape["avant"])
        self.assertFalse(hasattr(parcours, "action_avant_h55"))

    def test_prise_et_liberation_du_verrou(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = (
                Path(dossier) / "locks" / "container-deblauncher.lock"
            )
            fd = parcours.prendre_verrou(chemin)
            self.assertIsNotNone(fd)
            self.assertIsNone(parcours.prendre_verrou(chemin, delai=0))
            ctx = {"verrou_fd": fd}
            self.assertTrue(parcours.liberer_verrou(ctx))
            self.assertIsNone(ctx["verrou_fd"])
            self.assertTrue(ctx["verrou_libere"])
            autre = parcours.prendre_verrou(chemin, delai=0)
            self.assertIsNotNone(autre)
            self.assertTrue(parcours.liberer_verrou({"verrou_fd": autre}))

    def test_verrou_indisponible_marque_la_verification_en_echec(self):
        ctx = {
            "verrou_pris": False,
            "verrou_erreur": "Verrou indisponible : réessayez l'étape.",
        }
        verifications = parcours.verif_h55(ctx)
        self.assertEqual(len(verifications), 1)
        self.assertFalse(verifications[0]["ok"])
        self.assertIn("indisponible", verifications[0]["detail"])

    def test_entree_h55_libere_le_verrou_si_interrompue(self):
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "container-deblauncher.lock"
            ctx = {}
            with mock.patch.object(
                parcours, "LOCKS_DIR", Path(dossier)
            ), mock.patch.object(
                parcours.time, "sleep", side_effect=KeyboardInterrupt
            ):
                with self.assertRaises(KeyboardInterrupt):
                    parcours.entree_h55(ctx)
            self.assertIsNone(ctx["verrou_fd"])
            self.assertTrue(ctx["verrou_libere"])
            fd = parcours.prendre_verrou(chemin, delai=0)
            self.assertIsNotNone(fd)
            parcours.liberer_verrou({"verrou_fd": fd})


if __name__ == "__main__":
    unittest.main()
