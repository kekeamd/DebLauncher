<!-- Fichier réalisé avec une assistance IA. -->

# Tests de DebLauncher

Ce document sépare deux niveaux de vérification :

1. les tests automatisés, exécutés avec un faux hôte ou des simulations ;
2. les tests réels à faire sur une machine Bazzite ou Fedora avec Flatpak, Distrobox, Podman et une session systemd utilisateur.

## 1. Tests automatisés

### Commande

Les commandes pour lancer les tests sont dans [HOWTOCOMPILE.md](HOWTOCOMPILE.md#lancer-les-tests). Le lanceur `tests/run_tests.py` refuse les tests sautés, les échecs attendus et les erreurs. Le nombre de tests passés s'affiche à la fin de la commande.

### Ce qui est vérifié

- Le socle : comparaison des versions Debian, état local atomique, verrous et références d'activité, analyse des simulations APT, fichiers `.desktop` et pont vers l'hôte.
- Le contrôleur : démarrage, reprise d'un journal interrompu, installation, mise à jour, réparation de lanceur, désinstallation, suppression totale, conflits de conteneurs, espace disque, conteneurs orphelins et conteneurs de secours.
- Les scripts hôte `deblauncher-host` et `deblauncher-run` : validation des arguments, commandes Distrobox, Podman et APT, amorçage de la minuterie, verrouillage et notifications.
- Les tests de cohérence : ressources, traductions, empaquetage et squelette de l'interface.

### Ce qui n'est pas couvert par ces tests

Ces tests utilisent un faux hôte et des simulations. Ils ne remplacent pas les vérifications sur une vraie machine. En particulier, ils ne peuvent pas vérifier :

- l'exécution réelle de `flatpak-spawn --host` depuis le bac à sable Flatpak ;
- le lien stable `active/files` d'une vraie installation Flatpak ;
- la création et l'utilisation réelle de conteneurs Distrobox et Podman ;
- les installations et désinstallations réelles avec APT et dpkg ;
- le fonctionnement réel de `systemd-run --user` et de la minuterie ;
- l'affichage réel de l'interface GTK dans le Flatpak.

## 2. Tests à faire par l'humain sur une machine réelle

Ces tests modifient des conteneurs, des applications et des fichiers dans le dossier personnel. Utiliser de préférence un compte de test ou un `.deb` sans enjeu.

### Vue d'ensemble

| Test | Ce qu'il vérifie | Interface nécessaire | Outil d'aide |
|---|---|---|---|
| H1 | Chemin stable vu depuis le Flatpak | Non | `aide_tests_hote.py verifier` |
| H2 | Minuterie d'inactivité et arrêt du conteneur | Non | `aide_tests_hote.py` |
| H7 | Ouverture de chaque écran de l'interface | Oui (section 3) | aide_test_interface.py |
| H6 | Désinstallation directe du Flatpak | Non | `aide_test_h6.py` |
| H1 (suite), H3, H4, H5 | Comportement réel de l'application | Oui (section 3) | — |

Les numéros ne se suivent pas : ils sont rangés selon que le test demande ou non l'interface.

### Prérequis

- Suivre [HOWTOCOMPILE.md](HOWTOCOMPILE.md) pour installer les outils et compiler le Flatpak.
- Une machine Bazzite ou Fedora immuable, avec une session graphique et une session systemd utilisateur.
- `distrobox`, `podman`, `python3` et `systemd-run` disponibles sur l'hôte.
- Le Flatpak compilé et installé.

### Outils d'aide aux tests manuels

Des scripts aident à faire les tests manuels sur l'hôte. Ils se lancent depuis la racine du dépôt.

#### `tests/aide_tests_hote.py` (H1 et H2)

```bash
python3 tests/aide_tests_hote.py verifier
```

Commandes principales :

- `verifier` : vérifie le chemin stable `active/files/bin` et les scripts depuis l'hôte et depuis le Flatpak (H1).
- `etat` : affiche l'état du conteneur `deblauncher`, le processus de test, la présence de `tail` dans le conteneur, les minuteries et le journal.
- `preparer` : crée et démarre le conteneur `deblauncher`. Il démarre le conteneur via `start-container`, comme l'application ; le premier démarrage peut prendre plusieurs minutes. Il lance ensuite un processus détaché `tail -f /dev/null` dans le conteneur.
- `armer 30` : arme une minuterie d'inactivité de 30 s.
- `double` : arme successivement 300 s puis 30 s pour vérifier qu'une seule minuterie reste.
- `attendre 35` : attend le délai indiqué, puis affiche l'état.
- `verrou 60` : tient le verrou du conteneur pendant 60 s (à faire après `arreter-processus`) ; lancer `armer 30` dans un autre terminal pendant ce temps pour vérifier le réarmement.
- `arreter-processus` : arrête le processus `tail` lancé par `preparer`, y compris celui qui tourne dans le conteneur.
- `nettoyer` : annule la minuterie, arrête le processus de test et détruit le conteneur `deblauncher`.

Exemple de déroulé pour H2 :

```bash
python3 tests/aide_tests_hote.py verifier
python3 tests/aide_tests_hote.py preparer
python3 tests/aide_tests_hote.py armer 30
python3 tests/aide_tests_hote.py attendre 35      # conteneur démarré, une seule minuterie, raison "processes"
python3 tests/aide_tests_hote.py double           # une seule minuterie, celle de 30 s
python3 tests/aide_tests_hote.py arreter-processus
python3 tests/aide_tests_hote.py attendre 40      # conteneur arrêté, raison "stopped"
python3 tests/aide_tests_hote.py preparer         # redémarre le conteneur et relance tail
python3 tests/aide_tests_hote.py arreter-processus
python3 tests/aide_tests_hote.py verrou 60        # dans un 2e terminal : armer 30
python3 tests/aide_tests_hote.py etat             # conteneur démarré, raison "locked"
python3 tests/aide_tests_hote.py nettoyer
```

L'essai du verrou se fait conteneur démarré **et** sans `tail`, sinon il ne prouve rien.

Si l'on interrompt le script avec Ctrl+C, le conteneur ou le processus de test peut rester actif. Lancer alors `python3 tests/aide_tests_hote.py nettoyer`.

#### `tests/aide_test_h6.py` (H6)

Ses commandes et son déroulé sont décrits dans la section H6.

#### `tests/aide_test_interface.py` (H7)

```bash
python3 tests/aide_test_interface.py
python3 tests/aide_test_interface.py --lent
```

L'outil relance le script dans le Flatpak installé et ouvre chaque écran de l'interface avec des données d'exemple, sans appeler l'hôte ni Podman. L'option `--lent` garde chaque écran affiché 1 s au lieu de 0,3 s.

### H1 — Chemin stable vu depuis le bac à sable Flatpak

1. Ouvrir un shell dans le Flatpak :

```bash
flatpak run --command=sh io.github.kekeamd.DebLauncher
```

2. Dans ce shell :

```bash
APP_PATH=$(sed -n 's/^app-path=//p' /.flatpak-info)
DEPLOY=$(dirname "$(dirname "$APP_PATH")")
ls -la "$DEPLOY"
readlink -f "$DEPLOY/active"
ls -l "$DEPLOY/active/files/bin/deblauncher-host" "$DEPLOY/active/files/bin/deblauncher-run"
```

3. Résultat attendu : `active` est visible, pointe vers le dossier du commit de `APP_PATH`, et les deux scripts sont exécutables.
4. **Si `ls` répond « No such file or directory »**, le problème V1 est confirmé : le bac à sable ne voit pas ce dossier, et DebLauncher bloquera son ouverture. Le signaler.

Le même contrôle est fait automatiquement par `python3 tests/aide_tests_hote.py verifier`.

### H2 — Réarmement de la minuterie depuis le service en cours

Ces commandes se lancent **sur l'hôte**, pas dans le Flatpak :

```bash
HOST="$(dirname "$(flatpak info --show-location io.github.kekeamd.DebLauncher)")/active/files/bin/deblauncher-host"
echo '{"name": "deblauncher", "image": "debian:stable"}' | "$HOST" create-container
echo '{"name": "deblauncher"}' | "$HOST" start-container
distrobox enter deblauncher -- tail -f /dev/null &
echo '{"container": "deblauncher", "seconds": 30}' | "$HOST" arm-idle-timer
```

Le premier `start-container` peut prendre plusieurs minutes (initialisation de la Distrobox) : attendre qu'il rende la main. Une fois le conteneur démarré, `distrobox enter deblauncher -- sudo -n true` doit réussir sans mot de passe (configuré par la Distrobox). Sinon, l'application ne pourra installer aucun paquet : le signaler.

- Après 30 s : le conteneur tourne toujours, et `systemctl --user list-timers 'deblauncher-idle-deblauncher--*'` montre une seule minuterie, nouvelle. C'est la preuve que le réarmement fonctionne depuis le service en cours.
- Armer deux fois de suite (`arm-idle-timer` avec `"seconds": 300`, puis avec `"seconds": 30`) : `systemctl --user list-timers 'deblauncher-idle-deblauncher--*'` ne montre qu'une minuterie, celle de 30 s.
- Arrêter le processus de test avec `python3 tests/aide_tests_hote.py arreter-processus`, vérifier avec `etat` qu'aucun `tail` ne tourne dans le conteneur, puis attendre l'échéance suivante (jusqu'à 120 s par défaut) : le conteneur s'arrête.
- Essai avec le verrou du conteneur tenu : redémarrer le conteneur (`start-container`), réarmer, puis lancer `flock ~/.var/app/io.github.kekeamd.DebLauncher/locks/container-deblauncher.lock sleep 60` pendant l'échéance. La minuterie se réarme et le conteneur n'est pas arrêté.
- Nettoyage final : `echo '{"name": "deblauncher"}' | "$HOST" destroy-container`.

### H6 — Désinstallation du Flatpak

But : vérifier ce qui reste et ce qui disparaît quand on désinstalle le Flatpak **directement**, sans passer par « Supprimer tout » dans l'application.

⚠️ Ce test désinstalle le Flatpak et supprime ses données. Le faire sur un compte de test, ou après « Supprimer tout ». Lancer `python3 tests/aide_tests_hote.py nettoyer` avant (H2 crée aussi le conteneur `deblauncher`).

#### Préparation

```bash
python3 tests/aide_test_h6.py preparer
```

L'outil crée le conteneur `deblauncher`, y installe `xterm`, crée ses entrées de menu avec la commande de l'application (`install-menu-entry`), enregistre cette installation dans `state.json` comme le ferait l'application, arme une minuterie d'inactivité de 180 s, puis enregistre une photo de l'état. L'outil affiche les noms des entrées dans le menu : le paquet `xterm` fournit deux entrées : DebLauncher crée les deux. Vérifier que **XTerm** et **UXTerm** apparaissent dans le menu. Aucune entrée « Terminal entering deblauncher » ne doit apparaître dans le menu : DebLauncher crée ses conteneurs sans raccourci Distrobox.

#### Étape A — Désinstaller en gardant les données

```bash
flatpak uninstall --user io.github.kekeamd.DebLauncher
```

```bash
python3 tests/aide_test_h6.py apres sans-donnees
```

Résultat attendu :
- le Flatpak n'est plus installé ;
- les fichiers `.desktop` des entrées de test (XTerm et UXTerm) sont toujours dans `~/.local/share/applications/`, mais leur `TryExec` pointe vers un fichier absent ;
- `~/.var/app/io.github.kekeamd.DebLauncher/state.json` est toujours là ;
- le conteneur `deblauncher` existe toujours, avec son étiquette, et `xterm` y est toujours installé.

Se déconnecter puis se reconnecter (ou, sur KDE, lancer `kbuildsycoca6 --noincremental`) : **les entrées de test (XTerm et UXTerm) n'apparaissent plus dans le menu**.

Après l'échéance de la minuterie (3 min après `preparer`), relancer `python3 tests/aide_test_h6.py apres sans-donnees` : le journal montre que la minuterie a échoué parce que le script n'existe plus. C'est attendu : rien n'est cassé, le conteneur reste simplement démarré.

#### Étape B — Réinstaller

Réinstaller le Flatpak comme dans [HOWTOCOMPILE.md](HOWTOCOMPILE.md), puis :

```bash
python3 tests/aide_test_h6.py apres-reinstallation
```

Résultat attendu : les `TryExec` des `.desktop` des entrées de test pointent de nouveau vers un fichier exécutable, et `state.json` est intact (même contenu qu'avant la désinstallation). Après déconnexion et reconnexion (ou `kbuildsycoca6`), les entrées de test (XTerm et UXTerm) réapparaissent dans le menu et se lancent. Une fois le Flatpak réinstallé, `apres sans-donnees` échoue normalement (Flatpak présent, `TryExec` exécutable) : ne pas le relancer à cette étape.

#### Étape C — Désinstaller en supprimant les données

```bash
flatpak uninstall --user --delete-data io.github.kekeamd.DebLauncher
```

```bash
python3 tests/aide_test_h6.py apres avec-donnees
```

Résultat attendu :
- le dossier `~/.var/app/io.github.kekeamd.DebLauncher/` n'existe plus (état, icônes, verrous) ;
- les `.desktop` des entrées de test (XTerm et UXTerm) sont toujours sur le disque, mais masqués (même vérification qu'en A) ;
- le conteneur `deblauncher` existe toujours, avec `xterm` : rien n'est supprimé dans les conteneurs sans accord ;
- `podman ps -a --filter label=io.github.kekeamd.DebLauncher=1` le liste.

#### Nettoyage

```bash
python3 tests/aide_test_h6.py nettoyer
```

L'outil supprime les entrées de menu de test, retire les entrées du test dans `state.json`, arrête les minuteries restantes et supprime le conteneur `deblauncher`, sans passer par le Flatpak. Réinstaller ensuite le Flatpak pour les autres tests.

## 3. Tests de l'interface reliée au contrôleur

Ces tests vérifient le comportement réel de l'interface reliée au contrôleur. Ils demandent une machine avec GTK4, Libadwaita, Flatpak, Distrobox, Podman et une session systemd utilisateur.

### H7 — Test fumée de l'interface

À lancer avant les autres tests de la section 3, et après chaque modification de l'interface.

```bash
python3 tests/aide_test_interface.py
```

L'outil ouvre chaque écran dans le Flatpak installé et vérifie qu'aucun message GTK d'avertissement ou d'erreur, et aucune exception, n'apparaissent. Résultat attendu : un bilan sans échec. En cas d'échec, envoyer la sortie complète.

### H1 (suite) — Appel réel du pont et écran d'erreur

1. Vérifier que le pont peut appeler l'hôte par `flatpak-spawn --host`, par exemple avec une commande de prérequis ou un lancement réel depuis l'application.
2. Résultat attendu : le chemin stable est valide, les deux scripts sont exécutables et l'ouverture n'est pas bloquée. Une erreur doit s'afficher clairement si le lien `active` est cassé ou ne pointe pas vers le commit courant.

### H3 — Prérequis et démarrage réel

1. Lancer l'application Flatpak sur une machine où tous les outils sont présents.
2. Vérifier que l'écran de démarrage ne bloque pas et que l'état local est lu ou créé dans `~/.var/app/io.github.kekeamd.DebLauncher/`.
3. Retirer temporairement un prérequis, par exemple en masquant `systemd-run --user` ou en utilisant un environnement sans session systemd utilisateur.
4. Relancer l'application.
5. Résultat attendu : un écran explique ce qui manque et comment le corriger, et aucune action n'est proposée.

### H4 — Cycle de vie réel des conteneurs et des applications

- [ ] Installer un `.deb` simple dans le conteneur principal `deblauncher`. Vérifier l'entrée dans le menu, l'icône et le lancement.
- [ ] Installer un `.deb` en conflit avec le premier. Vérifier la création d'un conteneur de secours `deblauncher-2` après accord, ou le refus sans création.
- [ ] Installer un paquet sans entrée de menu. Vérifier l'avertissement, l'accord explicite et l'absence de lancement depuis DebLauncher.
- [ ] Mettre à jour une application avec un `.deb` plus récent. Vérifier que l'ancienne version reste intacte si l'installation échoue.
- [ ] Réinstaller une application à réparer avec la même version, puis tenter une version plus ancienne pour vérifier le refus.
- [ ] Régénérer le lanceur après un changement de chemin, sans `.deb`, puis vérifier que le lancement fonctionne.
- [ ] Désinstaller une application en conservant ses données, puis une autre en cochant la suppression des données. Vérifier les dossiers proposés et leur suppression.
- [ ] Supprimer DebLauncher et tout ce qu'il a créé depuis l'application. Vérifier les conteneurs, entrées de menu, icônes et données restants.
- [ ] Rendre un conteneur étiqueté non suivi (sauvegarder puis retirer `~/.var/app/io.github.kekeamd.DebLauncher/state.json`), relancer DebLauncher, puis choisir Adopter, Supprimer ou Ignorer et vérifier le résultat.
- [ ] Vérifier qu'un conteneur de secours vide est supprimé tout de suite, sauf s'il est encore utilisé ; dans ce cas, vérifier que la suppression est retentée à la reprise.
- [ ] Interrompre une opération en cours, puis relancer DebLauncher. Vérifier l'annulation ou la reprise annoncée par le journal et l'absence de doublon.
- [ ] Pendant une installation, fermer la fenêtre → elle reste ouverte et un message demande d'attendre.

### H5 — Minuterie, lancement et arrêt d'un conteneur

- [ ] Lancer une application depuis le menu. Vérifier que le conteneur démarre seulement à ce moment.
- [ ] Fermer l'application et attendre la fin de la durée d'inactivité. Vérifier que le conteneur s'arrête.
- [ ] Lancer une application pendant la minuterie. Vérifier que la minuterie est annulée.
- [ ] Lancer une application pendant un arrêt. Vérifier qu'elle attend la libération du verrou puis redémarre le conteneur.
- [ ] Vérifier qu'aucun conteneur ne démarre à l'ouverture de la session.
- [ ] Vérifier que `flatpak update` ne casse pas les entrées de menu existantes.
