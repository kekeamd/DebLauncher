<!-- Fichier réalisé avec une assistance IA. -->

# Tests de DebLauncher

Ce document sépare deux niveaux de vérification :

1. les tests automatisés, exécutés avec un faux hôte ou des simulations ;
2. les tests réels à faire sur une machine Bazzite ou Fedora avec Flatpak, Distrobox, Podman et une session systemd utilisateur.

## 1. Tests déjà exécutés de mon côté

### Commande

Depuis la racine du dépôt :

```bash
python3 tests/run_tests.py
```

Ce lanceur refuse les tests sautés, les échecs attendus et les erreurs. Au moment de ce document, il passe **619 tests**.

Pour voir le détail de chaque test, sans les refus de `run_tests.py` :

```bash
python3 -m unittest discover -s tests -v
```

### Ce qui est vérifié

- Le socle : comparaison des versions Debian, état local atomique, verrous et références d'activité, analyse des simulations APT, fichiers `.desktop` et pont vers l'hôte.
- Le contrôleur : démarrage, reprise d'un journal interrompu, installation, mise à jour, réparation de lanceur, désinstallation, suppression totale, conflits de conteneurs, espace disque, conteneurs orphelins et conteneurs de secours.
- Les scripts hôte `deblauncher-host` et `deblauncher-run` : validation des arguments, commandes Distrobox, Podman et APT, amorçage de la minuterie, verrouillage et notifications.
- Les tests de cohérence : ressources, traductions, empaquetage et squelette de l'interface.
- La copie `docs/diagrams/preview.md` par rapport aux diagrammes de `docs/diagrams/current/`.
- L'absence de modification de `docs/diagrams/initial/`.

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

### Prérequis

- Bazzite ou Fedora immuable, avec une session graphique et une session systemd utilisateur.
- `flatpak`, `flatpak-builder`, le runtime et le SDK GNOME indiqués dans [HOWTOCOMPILE.md](HOWTOCOMPILE.md).
- `distrobox`, `podman`, `python3` et `systemd-run` disponibles sur l'hôte.
- Le Flatpak compilé et installé avec la commande de `HOWTOCOMPILE.md` :

```bash
flatpak-builder --user --install --force-clean builddir io.github.kekeamd.DebLauncher.yml
```

### H1 — Chemin stable vu depuis le bac à sable Flatpak

Ce test correspond au point V1, non vérifiable dans mon environnement.

1. Ouvrir un shell dans le Flatpak compilé :

```bash
flatpak run --command=sh io.github.kekeamd.DebLauncher
```

2. Dans ce shell, lire `/.flatpak-info` et vérifier le chemin stable :

```bash
sed -n 's/^app-path=//p' /.flatpak-info
```

3. Vérifier que le lien `active` est un lien symbolique vers le dossier du commit courant, que `active/files/bin/deblauncher-host` et `active/files/bin/deblauncher-run` existent et sont exécutables. Le dossier `active` est le frère du dossier du commit, pas le dossier du commit lui-même.
4. Vérifier que le pont peut appeler l'hôte par `flatpak-spawn --host`, par exemple avec une commande de prérequis ou un lancement réel depuis l'application.
5. Résultat attendu : le chemin stable est valide, les deux scripts sont exécutables et l'ouverture n'est pas bloquée. Une erreur doit s'afficher clairement si le lien `active` est cassé ou ne pointe pas vers le commit courant.

### H2 — Réarmement de la minuterie depuis le service en cours

Ce test correspond au point E6, vérifié dans le code et les tests simulés, mais pas avec un vrai service systemd.

1. Démarrer un conteneur `deblauncher` réel et vérifier qu'il tourne.
2. Régler la durée d'inactivité sur la valeur minimale, 30 secondes, ou armer la minuterie avec cette durée.
3. Lancer dans le conteneur un processus détaché qui n'est pas un processus de base, par exemple :

```bash
distrobox enter deblauncher -- tail -f /dev/null &
```

4. Attendre la première échéance. La minuterie doit se réarmer toute seule et le conteneur doit rester en marche.
5. Vérifier qu'une nouvelle unité de minuterie existe :

```bash
systemctl --user list-timers 'deblauncher-idle-deblauncher*'
```

6. Arrêter le processus détaché, puis attendre l'échéance suivante. Le conteneur doit alors s'arrêter.
7. Refaire le même essai en tenant le verrou du conteneur au moment de l'échéance. La minuterie doit se réarmer, le conteneur ne doit pas être arrêté, et aucun lancement ne doit être bloqué durablement.

Résultat attendu : le réarmement fonctionne depuis le service `systemd-run --user` en cours, sans arrêter un conteneur utilisé.

### H3 — Prérequis et démarrage réel

1. Lancer l'application Flatpak sur une machine où tous les outils sont présents.
2. Vérifier que l'écran de démarrage ne bloque pas et que l'état local est lu ou créé dans `~/.var/app/io.github.kekeamd.DebLauncher/`.
3. Retirer temporairement un prérequis, par exemple en masquant `systemd-run --user` ou en utilisant un environnement sans session systemd utilisateur.
4. Relancer l'application.
5. Résultat attendu : un écran explique ce qui manque et comment le corriger, et aucune action n'est proposée.

### H4 — Cycle de vie réel des conteneurs et des applications

Ces tests demandent que l'interface soit reliée au contrôleur, ce qui n'est pas encore le cas dans l'état actuel du projet. Ils sont à faire dès que l'interface est branchée.

- [ ] Installer un `.deb` simple dans le conteneur principal `deblauncher`. Vérifier l'entrée dans le menu, l'icône et le lancement.
- [ ] Installer un `.deb` en conflit avec le premier. Vérifier la création d'un conteneur de secours `deblauncher-2` après accord, ou le refus sans création.
- [ ] Installer un paquet sans entrée de menu. Vérifier l'avertissement, l'accord explicite et l'absence de lancement depuis DebLauncher.
- [ ] Mettre à jour une application avec un `.deb` plus récent. Vérifier que l'ancienne version reste intacte si l'installation échoue.
- [ ] Réinstaller une application à réparer avec la même version, puis tenter une version plus ancienne pour vérifier le refus.
- [ ] Régénérer le lanceur après un changement de chemin, sans `.deb`, puis vérifier que le lancement fonctionne.
- [ ] Désinstaller une application en conservant ses données, puis une autre en cochant la suppression des données. Vérifier les dossiers proposés et leur suppression.
- [ ] Supprimer DebLauncher et tout ce qu'il a créé depuis l'application. Vérifier les conteneurs, entrées de menu, icônes et données restants.
- [ ] Supprimer un conteneur portant l'étiquette DebLauncher mais absent de l'état local : choisir Adopter, Supprimer ou Ignorer et vérifier le résultat.
- [ ] Vérifier qu'un conteneur de secours vide est supprimé tout de suite, sauf s'il est encore utilisé ; dans ce cas, vérifier que la suppression est retentée à la reprise.
- [ ] Interrompre une opération en cours, puis relancer DebLauncher. Vérifier l'annulation ou la reprise annoncée par le journal et l'absence de doublon.

### H5 — Minuterie, lancement et arrêt d'un conteneur

- [ ] Lancer une application depuis le menu. Vérifier que le conteneur démarre seulement à ce moment.
- [ ] Fermer l'application et attendre la fin de la durée d'inactivité. Vérifier que le conteneur s'arrête.
- [ ] Lancer une application pendant la minuterie. Vérifier qu'elle est annulée.
- [ ] Lancer une application pendant un arrêt. Vérifier qu'elle attend la libération du verrou puis redémarre le conteneur.
- [ ] Vérifier qu'un lancement ne démarre pas de conteneur à l'ouverture de la session.
- [ ] Vérifier que `flatpak update` ne casse pas les entrées de menu existantes.

### H6 — Désinstallation du Flatpak

1. Désinstaller le Flatpak avec l'option de suppression des données.
2. Vérifier que les entrées de menu disparaissent.
3. Vérifier que les conteneurs `deblauncher*` ne sont pas supprimés automatiquement et qu'ils peuvent être listés par :

```bash
podman ps -a --filter label=io.github.kekeamd.DebLauncher=1
```

Résultat attendu : les entrées de menu disparaissent, les conteneurs restent visibles et aucune donnée n'est supprimée sans accord.
