# Fichier réalisé avec une assistance IA.
"""Tests du générateur de paquets .deb de test."""

import gzip
import io
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest

import paquets_test

FICHIERS_ATTENDUS = {
    "dl-test-app_1.0_all.deb",
    "dl-test-app_2.0_all.deb",
    "dl-test-app_0.9_all.deb",
    "dl-test-app_3.0-casse_all.deb",
    "dl-test-conflit_1.0_all.deb",
    "dl-test-multi_1.0_all.deb",
    "dl-test-cache_1.0_all.deb",
    "dl-test-cli_1.0_all.deb",
}


def lire_ar(chemin):
    """Lit une archive ar simple et renvoie la liste des membres."""
    contenu = chemin.read_bytes()
    if not contenu.startswith(b"!<arch>\n"):
        raise ValueError("En-tête ar absent")
    position = 8
    membres = []
    while position < len(contenu):
        entete = contenu[position:position + 60]
        if len(entete) < 60 or entete[58:60] != b"`\n":
            raise ValueError("En-tête de membre ar invalide")
        nom = entete[:16].decode("ascii").strip()
        taille = int(entete[48:58].decode("ascii").strip())
        position += 60
        donnees = contenu[position:position + taille]
        if len(donnees) != taille:
            raise ValueError("Membre ar tronqué")
        membres.append((nom, donnees))
        position += taille
        if taille % 2:
            if contenu[position:position + 1] != b"\n":
                raise ValueError("Complément ar absent")
            position += 1
    return membres


def lire_tar_gz(donnees):
    with tarfile.open(fileobj=io.BytesIO(donnees), mode="r:gz") as archive:
        resultat = {}
        for membre in archive.getmembers():
            contenu = b""
            if membre.isfile():
                handle = archive.extractfile(membre)
                contenu = handle.read()
            resultat[membre.name] = (membre, contenu)
        return resultat


def lire_control(donnees):
    champs = {}
    for ligne in donnees.decode("utf-8").splitlines():
        if ":" in ligne:
            cle, valeur = ligne.split(":", 1)
            champs[cle.strip()] = valeur.strip()
    return champs


class GenererPaquetsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.chemins = paquets_test.generer_tous(self.temp.name)
        self.par_nom = {
            os.path.basename(chemin): chemin for chemin in self.chemins
        }

    def test_tous_les_paquets_sont_generes(self):
        self.assertEqual(set(self.par_nom), FICHIERS_ATTENDUS)
        for chemin in self.chemins:
            self.assertTrue(os.path.isfile(chemin), chemin)

    def test_ar_est_valide_et_dans_le_bon_ordre(self):
        for nom_fichier, chemin in self.par_nom.items():
            with self.subTest(fichier=nom_fichier):
                membres = lire_ar(__import__("pathlib").Path(chemin))
                self.assertEqual(
                    [nom for nom, _ in membres],
                    ["debian-binary", "control.tar.gz", "data.tar.gz"],
                )
                self.assertEqual(membres[0][1], b"2.0\n")
                for _nom, donnees in membres[1:]:
                    self.assertTrue(donnees.startswith(b"\x1f\x8b"))
                    self.assertTrue(gzip.decompress(donnees))

    def test_control_et_droits(self):
        for nom_fichier, chemin in self.par_nom.items():
            with self.subTest(fichier=nom_fichier):
                membres = dict(lire_ar(__import__("pathlib").Path(chemin)))
                control = lire_tar_gz(membres["control.tar.gz"])
                self.assertIn("./control", control)
                champs = lire_control(control["./control"][1])
                self.assertIn("Package", champs)
                self.assertEqual(champs["Architecture"], "all")
                self.assertEqual(
                    champs["Maintainer"], "DebLauncher tests <tests@invalid>"
                )
                self.assertTrue(champs["Description"])
                if nom_fichier == "dl-test-app_3.0-casse_all.deb":
                    self.assertIn("./preinst", control)
                    self.assertEqual(control["./preinst"][0].mode, 0o755)
                else:
                    self.assertNotIn("./preinst", control)

                data = lire_tar_gz(membres["data.tar.gz"])
                binaires = [
                    nom for nom in data if nom.startswith("./usr/bin/")
                ]
                self.assertTrue(binaires, nom_fichier)
                for nom in binaires:
                    self.assertEqual(data[nom][0].mode, 0o755)
                for nom, (membre, _contenu) in data.items():
                    if membre.isdir() or nom.startswith("./usr/bin/"):
                        self.assertEqual(membre.mode, 0o755)
                    elif membre.isfile():
                        self.assertEqual(membre.mode, 0o644)
                    self.assertEqual(membre.uid, 0)
                    self.assertEqual(membre.gid, 0)
                    self.assertEqual(membre.uname, "root")
                    self.assertEqual(membre.gname, "root")
                    self.assertEqual(membre.mtime, 0)

    def test_control_des_paquets_particuliers(self):
        for nom_fichier in (
            "dl-test-app_1.0_all.deb",
            "dl-test-app_2.0_all.deb",
            "dl-test-app_0.9_all.deb",
            "dl-test-app_3.0-casse_all.deb",
        ):
            with self.subTest(fichier=nom_fichier):
                app = dict(lire_ar(
                    __import__("pathlib").Path(self.par_nom[nom_fichier])
                ))
                champs = lire_control(
                    lire_tar_gz(app["control.tar.gz"])["./control"][1]
                )
                self.assertEqual(champs["Package"], "dl-test-app")
                self.assertEqual(champs["Depends"], "xterm, figlet")
            for autre_fichier, autre_chemin in self.par_nom.items():
                if autre_fichier.startswith("dl-test-app_"):
                    continue
                with self.subTest(fichier=autre_fichier, sans_figlet=True):
                    autre = dict(lire_ar(__import__("pathlib").Path(autre_chemin)))
                    autre_champs = lire_control(
                        lire_tar_gz(autre["control.tar.gz"])["./control"][1]
                    )
                    self.assertNotIn(
                        "figlet", autre_champs.get("Depends", "")
                    )

        app = dict(lire_ar(
            __import__("pathlib").Path(self.par_nom["dl-test-app_1.0_all.deb"])
        ))
        champs = lire_control(
            lire_tar_gz(app["control.tar.gz"])["./control"][1]
        )
        self.assertEqual(champs["Package"], "dl-test-app")
        self.assertEqual(champs["Version"], "1.0")

        conflit = dict(lire_ar(__import__("pathlib").Path(
            self.par_nom["dl-test-conflit_1.0_all.deb"]
        )))
        champs = lire_control(
            lire_tar_gz(conflit["control.tar.gz"])["./control"][1]
        )
        self.assertEqual(champs["Conflicts"], "dl-test-app")

        casse = dict(lire_ar(__import__("pathlib").Path(
            self.par_nom["dl-test-app_3.0-casse_all.deb"]
        )))
        self.assertEqual(
            lire_tar_gz(casse["control.tar.gz"])["./preinst"][1],
            b"#!/bin/sh\nexit 1\n",
        )

    def test_fichiers_des_paquets(self):
        app = dict(lire_ar(
            __import__("pathlib").Path(self.par_nom["dl-test-app_1.0_all.deb"])
        ))
        data = lire_tar_gz(app["data.tar.gz"])
        self.assertIn("./usr/bin/dl-test-app", data)
        self.assertIn("./usr/share/applications/dl-test-app.desktop", data)
        self.assertIn(
            "./usr/share/icons/hicolor/scalable/apps/dl-test-app.svg", data
        )
        script = data["./usr/bin/dl-test-app"][1].decode("utf-8")
        self.assertIn("~/.config", script.replace("$HOME", "~"))
        self.assertIn(".config/dl-test-app", script)
        self.assertIn("lancement.txt", script)
        self.assertIn("xterm", script)
        desktop = data["./usr/share/applications/dl-test-app.desktop"][1].decode(
            "utf-8"
        )
        self.assertIn("Name=DL Test App", desktop)
        self.assertIn("Exec=dl-test-app", desktop)
        self.assertIn("Icon=dl-test-app", desktop)
        self.assertIn("Terminal=false", desktop)

        multi = dict(lire_ar(__import__("pathlib").Path(
            self.par_nom["dl-test-multi_1.0_all.deb"]
        )))
        data = lire_tar_gz(multi["data.tar.gz"])
        self.assertIn("./usr/bin/dl-test-multi", data)
        self.assertIn(
            "./usr/share/applications/dl-test-multi-un.desktop", data
        )
        self.assertIn(
            "./usr/share/applications/dl-test-multi-deux.desktop", data
        )
        cache_multi = data[
            "./usr/share/applications/dl-test-multi-cache.desktop"
        ][1].decode("utf-8")
        self.assertIn("NoDisplay=true", cache_multi)
        un = data["./usr/share/applications/dl-test-multi-un.desktop"][1].decode(
            "utf-8"
        )
        deux = data["./usr/share/applications/dl-test-multi-deux.desktop"][1].decode(
            "utf-8"
        )
        self.assertIn("Name=DL Test Multi Un", un)
        self.assertIn("Name=DL Test Multi Deux", deux)
        self.assertNotIn("NoDisplay=true", un)
        self.assertNotIn("NoDisplay=true", deux)

        cache = dict(lire_ar(__import__("pathlib").Path(
            self.par_nom["dl-test-cache_1.0_all.deb"]
        )))
        data = lire_tar_gz(cache["data.tar.gz"])
        desktops = [nom for nom in data if nom.endswith(".desktop")]
        self.assertEqual(len(desktops), 1)
        self.assertIn("NoDisplay=true", data[desktops[0]][1].decode("utf-8"))

        cli = dict(lire_ar(__import__("pathlib").Path(
            self.par_nom["dl-test-cli_1.0_all.deb"]
        )))
        data = lire_tar_gz(cli["data.tar.gz"])
        self.assertIn("./usr/bin/dl-test-cli", data)
        self.assertEqual(
            [nom for nom in data if nom.endswith(".desktop")], []
        )

    def test_paquets_reproductibles(self):
        second = tempfile.TemporaryDirectory()
        self.addCleanup(second.cleanup)
        autres = paquets_test.generer_tous(second.name)
        for chemin in self.chemins:
            nom = os.path.basename(chemin)
            autre = next(c for c in autres if os.path.basename(c) == nom)
            with open(chemin, "rb") as gauche, open(autre, "rb") as droite:
                self.assertEqual(gauche.read(), droite.read(), nom)

    def test_dpkg_deb_si_disponible(self):
        dpkg_deb = shutil.which("dpkg-deb")
        if dpkg_deb is None:
            return
        for nom_fichier, chemin in self.par_nom.items():
            for option in ("-I", "-c"):
                with self.subTest(fichier=nom_fichier, option=option):
                    resultat = subprocess.run(
                        [dpkg_deb, option, chemin],
                        text=True,
                        capture_output=True,
                        timeout=30,
                    )
                    self.assertEqual(
                        resultat.returncode,
                        0,
                        (resultat.stdout or "") + (resultat.stderr or ""),
                    )


if __name__ == "__main__":
    unittest.main()
