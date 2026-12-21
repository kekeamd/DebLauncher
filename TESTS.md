<!-- Fichier réalisé avec une assistance IA. -->

# Tests de DebLauncher

## 1. Vue d'ensemble

Les tests se font dans cet ordre. Les numéros H ne se suivent pas : ils sont rangés selon que le test demande ou non l'interface.

| Ordre | Test | Ce qui est vérifié | Outil | Durée approx. |
|---|---|---|---|---|
| 1 | Tests automatiques | Socle, contrôleur, scripts hôte, cohérence des fichiers | `python3 tests/run_tests.py` | 10 s |
| 2 | H1 | Chemin stable vu depuis le Flatpak | `python3 tests/aide_tests_hote.py verifier` | 1 min |
| 3 | H2 | Minuterie d'inactivité et arrêt du conteneur | `python3 tests/aide_tests_hote.py` | 5 min |
| 4 | H6 | Désinstallation directe du Flatpak | `python3 tests/aide_test_h6.py` | 10 min |
| 5 | H7 | Ouverture de chaque écran de l'interface | `python3 tests/aide_test_interface.py` | 1 min |
| 6 | H1 (suite), H3, H4, H5 | Comportement réel de l'application | `python3 tests/aide_parcours_interface.py demarrer` | 30 à 45 min |

Les tests H1 (suite), H3, H4 et H5 modifient des conteneurs, des applications et des fichiers dans le dossier personnel. Utiliser de préférence un compte de test ou un `.deb` sans enjeu.

## 2. Tests automatiques

**Commande**

```bash
python3 tests/run_tests.py
```

La commande est aussi décrite dans [HOWTOCOMPILE.md](HOWTOCOMPILE.md#lancer-les-tests). Le lanceur refuse les tests sautés, les échecs attendus et les erreurs. Le nombre de tests passés s'affiche à la fin.

**Ce qui est couvert**

- Le socle : versions Debian, état local atomique, verrous et références d'activité, simulations APT, fichiers `.desktop`, pont vers l'hôte.
- Le contrôleur : démarrage, reprise d'un journal interrompu, installation, mise à jour, réparation, désinstallation, suppression totale, conflits, espace disque, orphelins et conteneurs de secours.
- Les scripts hôte `deblauncher-host` et `deblauncher-run` : arguments, commandes Distrobox, Podman et APT, minuterie, verrouillage et notifications.
- La cohérence : ressources, traductions, empaquetage et squelette de l'interface.

Ces tests utilisent un faux hôte et des simulations. Ils ne remplacent pas les vérifications sur une vraie machine : `flatpak-spawn --host`, le lien stable `active/files`, les vrais conteneurs, APT, `systemd-run --user` et l'interface GTK réelle ne sont pas vérifiés ici.

**Règle**

Aucun test n'est ignoré. Un test sauté, un échec attendu ou une erreur fait échouer la commande.

## 3. Préparer la machine

**Prérequis**

- Une machine Bazzite ou Fedora immuable, avec une session graphique et une session systemd utilisateur.
- `distrobox`, `podman`, `python3` et `systemd-run` disponibles sur l'hôte.
- `sudo -n true` doit réussir dans le conteneur créé par Distrobox.
- Le Flatpak compilé et installé.

**Compiler et installer**

Suivre [HOWTOCOMPILE.md](HOWTOCOMPILE.md) pour installer les outils et compiler le Flatpak.

**Outils d'aide**

| Outil | Tests | Commande de départ |
|---|---|---|
| `tests/aide_tests_hote.py` | H1 et H2 | `python3 tests/aide_tests_hote.py verifier` |
| `tests/aide_test_h6.py` | H6 | `python3 tests/aide_test_h6.py preparer` |
| `tests/aide_test_interface.py` | H7 | `python3 tests/aide_test_interface.py` |
| `tests/aide_parcours_interface.py` | H1 (suite), H3, H4, H5 | `python3 tests/aide_parcours_interface.py demarrer` |

## 4. Tests sans l'interface

### H1 — Hôte et lanceur

**But**

Vérifier que le bac à sable Flatpak voit le chemin stable `active/files/bin` et ses deux scripts.

**Commande**

```bash
python3 tests/aide_tests_hote.py verifier
```

Le même contrôle se fait à la main dans un shell du Flatpak :

```bash
flatpak run --command=sh io.github.kekeamd.DebLauncher
```

Puis, dans ce shell :

```bash
APP_PATH=$(sed -n 's/^app-path=//p' /.flatpak-info)
DEPLOY=$(dirname "$(dirname "$APP_PATH")")
ls -la "$DEPLOY"
readlink -f "$DEPLOY/active"
ls -l "$DEPLOY/active/files/bin/deblauncher-host" "$DEPLOY/active/files/bin/deblauncher-run"
```

**Résultat attendu**

- `active` est visible, pointe vers le dossier du commit de `APP_PATH`, et les deux scripts sont exécutables.
- Si `ls` répond « No such file or directory », le problème V1 est confirmé : le bac à sable ne voit pas ce dossier. Le signaler.
- La commande `python3 tests/aide_tests_hote.py verifier` doit afficher `Vérification H1 OK.`

### H2 — Arrêt automatique

**But**

Vérifier le réarmement de la minuterie d'inactivité depuis le service en cours, l'unicité de la minuterie, l'arrêt du conteneur et le verrou.

**Commande**

Le parcours complet avec l'outil :

```bash
python3 tests/aide_tests_hote.py verifier
python3 tests/aide_tests_hote.py preparer
python3 tests/aide_tests_hote.py armer 30
python3 tests/aide_tests_hote.py attendre 35
python3 tests/aide_tests_hote.py double
python3 tests/aide_tests_hote.py arreter-processus
python3 tests/aide_tests_hote.py attendre 40
python3 tests/aide_tests_hote.py preparer
python3 tests/aide_tests_hote.py arreter-processus
python3 tests/aide_tests_hote.py verrou 60
python3 tests/aide_tests_hote.py etat
python3 tests/aide_tests_hote.py nettoyer
```

Pendant `verrou 60`, lancer dans un deuxième terminal :

```bash
python3 tests/aide_tests_hote.py armer 30
```

Les commandes manuelles équivalentes sont en annexe A.

**Commandes de l'outil**

- `preparer` crée et démarre le conteneur `deblauncher` via `start-container`, comme l'application. Le premier démarrage peut prendre plusieurs minutes. Il lance ensuite un processus détaché `tail -f /dev/null` dans le conteneur.
- `armer 30` arme une minuterie d'inactivité de 30 s.
- `double` arme successivement 300 s puis 30 s pour vérifier qu'une seule minuterie reste.
- `attendre 35` attend le délai indiqué, puis affiche l'état.
- `verrou 60` tient le verrou du conteneur pendant 60 s (à faire après `arreter-processus`).
- `arreter-processus` arrête le processus `tail`, y compris celui qui tourne dans le conteneur.
- `etat` affiche le conteneur, le processus de test, la présence de `tail`, les minuteries et le journal.
- `nettoyer` annule la minuterie, arrête le processus de test et détruit le conteneur `deblauncher`.

**Résultat attendu**

- Après 30 s, le conteneur tourne toujours et `systemctl --user list-timers 'deblauncher-idle-deblauncher--*'` montre une seule minuterie, nouvelle. C'est la preuve que le réarmement fonctionne depuis le service en cours.
- Après `double`, une seule minuterie reste : celle de 30 s.
- Après l'arrêt du processus de test et l'échéance, le conteneur s'arrête (`raison "stopped"`).
- Avec le verrou tenu, la minuterie se réarme et le conteneur n'est pas arrêté (`raison "locked"`). L'essai du verrou se fait conteneur démarré **et** sans `tail`, sinon il ne prouve rien.
- Le premier `start-container` peut prendre plusieurs minutes (initialisation de la Distrobox). Une fois le conteneur démarré, `distrobox enter deblauncher -- sudo -n true` doit réussir sans mot de passe. Sinon, l'application ne pourra installer aucun paquet : le signaler.

Si le script est interrompu avec Ctrl+C, le conteneur ou le processus de test peut rester actif. Lancer alors `python3 tests/aide_tests_hote.py nettoyer`.

### H6 — Désinstallation du Flatpak

**But**

Vérifier ce qui reste et ce qui disparaît quand on désinstalle le Flatpak **directement**, sans passer par « Supprimer tout » dans l'application.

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

**Résultat attendu**

- Le Flatpak n'est plus installé.
- Les fichiers `.desktop` des entrées de test (XTerm et UXTerm) sont toujours dans `~/.local/share/applications/`, mais leur `TryExec` pointe vers un fichier absent.
- `~/.var/app/io.github.kekeamd.DebLauncher/state.json` est toujours là.
- Le conteneur `deblauncher` existe toujours, avec son étiquette, et `xterm` y est toujours installé.

Se déconnecter puis se reconnecter (ou, sur KDE, lancer `kbuildsycoca6 --noincremental`) : **les entrées de test (XTerm et UXTerm) n'apparaissent plus dans le menu**.

Après l'échéance de la minuterie (3 min après `preparer`), relancer `python3 tests/aide_test_h6.py apres sans-donnees` : le journal montre que la minuterie a échoué parce que le script n'existe plus. C'est attendu : rien n'est cassé, le conteneur reste simplement démarré.

#### Étape B — Réinstaller

Réinstaller le Flatpak comme dans [HOWTOCOMPILE.md](HOWTOCOMPILE.md), puis :

```bash
python3 tests/aide_test_h6.py apres-reinstallation
```

**Résultat attendu**

Les `TryExec` des `.desktop` des entrées de test pointent de nouveau vers un fichier exécutable, et `state.json` est intact (même contenu qu'avant la désinstallation). Après déconnexion et reconnexion (ou `kbuildsycoca6`), les entrées de test (XTerm et UXTerm) réapparaissent dans le menu et se lancent. Une fois le Flatpak réinstallé, `apres sans-donnees` échoue normalement (Flatpak présent, `TryExec` exécutable) : ne pas le relancer à cette étape.

#### Étape C — Désinstaller en supprimant les données

```bash
flatpak uninstall --user --delete-data io.github.kekeamd.DebLauncher
```

```bash
python3 tests/aide_test_h6.py apres avec-donnees
```

**Résultat attendu**

- Le dossier `~/.var/app/io.github.kekeamd.DebLauncher/` n'existe plus (état, icônes, verrous).
- Les `.desktop` des entrées de test (XTerm et UXTerm) sont toujours sur le disque, mais masqués (même vérification qu'en A).
- Le conteneur `deblauncher` existe toujours, avec `xterm` : rien n'est supprimé dans les conteneurs sans accord.
- `podman ps -a --filter label=io.github.kekeamd.DebLauncher=1` le liste.

#### Nettoyage

```bash
python3 tests/aide_test_h6.py nettoyer
```

L'outil supprime les entrées de menu de test, retire les entrées du test dans `state.json`, arrête les minuteries restantes et supprime le conteneur `deblauncher`, sans passer par le Flatpak. Réinstaller ensuite le Flatpak pour les autres tests.

## 5. Tests avec l'interface

Ces tests demandent une machine avec GTK4, Libadwaita, Flatpak, Distrobox, Podman et une session systemd utilisateur.

### H7 — Test de fumée de l'interface

À lancer avant les autres tests de la section 5, et après chaque modification de l'interface.

**Commande**

```bash
python3 tests/aide_test_interface.py
```

L'option `--lent` garde chaque écran affiché 1 s au lieu de 0,3 s :

```bash
python3 tests/aide_test_interface.py --lent
```

**But**

L'outil relance le script dans le Flatpak installé et ouvre chaque écran de l'interface avec des données d'exemple, sans appeler l'hôte ni Podman.

**Résultat attendu**

Un bilan sans échec : aucun message GTK d'avertissement ou d'erreur, et aucune exception. En cas d'échec, envoyer la sortie complète.

### H1 (suite), H3, H4, H5 — parcours guidé

L'outil indique quoi faire dans l'interface, vérifie l'état de la machine, pose des questions oui/non et écrit un rapport.

**Commande**

```bash
python3 tests/aide_parcours_interface.py demarrer
```

Autres commandes :

- Reprendre à une étape : `python3 tests/aide_parcours_interface.py demarrer --depuis H4.6`
- Voir la liste des étapes : `python3 tests/aide_parcours_interface.py liste`
- Voir l'état actuel : `python3 tests/aide_parcours_interface.py etat`
- Nettoyer ce que les tests ont laissé : `python3 tests/aide_parcours_interface.py nettoyer`

Avant de commencer, l'outil vérifie que le Flatpak est installé et génère les paquets `.deb` de test dans `~/.cache/deblauncher-tests/debs/`. DebLauncher doit être fermé. Le parcours dure environ 30 à 45 minutes.

Pendant une étape, appuyer sur Entrée quand l'action est faite, sur `p` pour passer ou sur `q` pour quitter. Si une vérification automatique échoue, choisir `r` pour la refaire, `c` pour continuer ou `q` pour quitter.

**Étapes**

| Numéro | Titre | Ce qui est vérifié |
|---|---|---|
| H1.1 | Premier lancement | État local vide, aucun conteneur démarré, fenêtre principale et page sans application |
| H3.1 | Aucun conteneur au démarrage | Aucun conteneur DebLauncher en état `running` |
| H4.1 | Installer une première application | Installation de `dl-test-app` 1.0, xterm et figlet, menu, icône et lanceur |
| H4.2 | Lancement depuis le menu | Icône et lancement réel depuis le menu |
| H4.3 | Plusieurs entrées | Deux entrées visibles pour `dl-test-multi`, entrée `NoDisplay` ignorée |
| H4.4 | Entrée cachée seulement | Avertissement pour `dl-test-cache`, aucune entrée de menu |
| H4.5 | Paquet sans entrée de menu | Confirmation demandée pour `dl-test-cli`, aucune entrée de menu |
| H4.6 | Conflit vers un deuxième conteneur | Création de `deblauncher-2` pour `dl-test-conflit` |
| H4.7 | Mise à jour | Version 2.0 dans l'état et le conteneur, une seule entrée |
| H4.8 | Mise à jour qui échoue | Version 2.0 conservée, message d'erreur, état vide |
| H4.9 | Même version et version plus ancienne refusées | Même version et version 0.9 refusées |
| H4.10 | Lanceur déplacé | Réparation du lanceur après changement du chemin |
| H4.11 | Désinstaller en gardant les données | Application et paquet retirés, dossier de données conservé |
| H4.12 | Conteneurs orphelins | Adoption des deux conteneurs, applications avec entrée récupérées |
| H4.13 | Réinstaller une application récupérée | Réinstallation de DL Test App 2.0 depuis l'état à réparer |
| H4.14 | Désinstaller avec les données | Dossier de données supprimé, figlet retiré, xterm gardé, conteneur conservé |
| H4.15 | Dernière application d'un conteneur | Conteneur `deblauncher-2` supprimé |
| H4.16 | Interruption pendant une installation | Reprise après arrêt forcé, sans doublon |
| H4.17 | Fermeture pendant une opération | Fermeture refusée tant que l'opération tourne |
| H5.1 | Délai court | Délai d'arrêt réglé à 30 s |
| H5.2 | Démarrage par le menu | Conteneur démarré au lancement depuis le menu |
| H5.3 | Arrêt après fermeture | Minuterie créée puis conteneur arrêté |
| H5.4 | Relance avant le délai | Relance dans les 30 s, minuterie annulée, conteneur démarré pendant 40 s |
| H5.5 | Verrou occupé | Lancement en attente de la libération du verrou |
| H5.6 | Déconnexion | Aucun conteneur démarré, aucune minuterie après reconnexion |
| H5.7 | Mise à jour de DebLauncher | Entrées de menu intactes après réinstallation du Flatpak |
| H4.18 | Supprimer tout | Conteneurs, entrées, icônes et minuteries supprimés |

**Résultat attendu**

À la fin, l'outil affiche `N étapes OK, M en échec` et le chemin du rapport :

```bash
~/.cache/deblauncher-tests/rapport-parcours.md
```

Le rapport contient la date, puis chaque étape avec ses vérifications et les commentaires. Le rapport est aussi accessible par le raccourci `tests/rapport-parcours.md`. En cas d'échec, envoyer ce rapport et la sortie complète de l'outil.

## Annexes

### A. Commandes manuelles de H2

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
- Nettoyage final :

```bash
echo '{"name": "deblauncher"}' | "$HOST" destroy-container
```

### B. En cas de problème

- **L'outil est bloqué** : appuyer sur Ctrl+C, puis lancer `python3 tests/aide_parcours_interface.py nettoyer`.
- **L'application n'apparaît pas dans le menu** : lancer `kbuildsycoca6` (ou `kbuildsycoca6 --noincremental` sur KDE), ou se déconnecter puis se reconnecter.
- **Une entrée « Terminal » Distrobox en trop** : elle vient d'un ancien conteneur créé sans `--no-entry`. Supprimer ce conteneur.
- **Repartir de zéro** : lancer `nettoyer` avec les outils, puis réinstaller le Flatpak. Ajouter `--delete-data` à `flatpak uninstall` pour effacer aussi `state.json`.
