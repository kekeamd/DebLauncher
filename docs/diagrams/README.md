<!-- Fichier réalisé avec une assistance IA. -->

# Diagrammes de DebLauncher

Ces diagrammes sont des sources Mermaid. `initial/` décrit l'architecture validée avant le début du code. `current/` décrit l'architecture actuelle et suit le code.

## Cycle de vie

- `current/` contient les diagrammes proposés et évolutifs.
- Après validation, une copie est placée dans `initial/`. Cette copie ne change plus.
- Chaque changement ultérieur modifie seulement `current/`. `initial/` reste la référence validée.
- `preview.md` est une copie des diagrammes de `current/` pour GitHub. Il se régénère à chaque changement d'un diagramme.

## Contenu

| Fichier | Sujet |
| --- | --- |
| `use-cases.mmd` | Cas d'utilisation |
| `components.mmd` | Composants de l'application, de l'hôte et des conteneurs |
| `data-model.mmd` | Modèle des données conservées |
| `activity-startup-reconcile.mmd` | Vérifications et reprise à l'ouverture de l'application |
| `sequence-install.mmd` | Installation d'un `.deb` |
| `sequence-update.mmd` | Mise à jour par un `.deb` plus récent |
| `sequence-repair-launcher.mmd` | Régénération d'un lanceur après un changement de chemin |
| `sequence-uninstall.mmd` | Désinstallation et choix des données |
| `sequence-remove-all.mmd` | Suppression de DebLauncher et de tout ce qu'il a créé |
| `sequence-launch-stop.mmd` | Démarrage et arrêt d'un conteneur |
| `activity-conflict.mmd` | Choix du conteneur en cas de conflit |
| `activity-rollback.mmd` | Annulation ou reprise après un échec ou une interruption |
| `states-container.mmd` | États d'un conteneur |

## Points clés

- Le conteneur principal s'appelle `deblauncher`. Les conteneurs de secours s'appellent `deblauncher-2`, `deblauncher-3`, etc.
- Chaque conteneur créé par DebLauncher porte une étiquette Podman. Si l'état local est perdu, les conteneurs étiquetés sont retrouvés par inspection, sans rien démarrer. L'utilisateur choisit pour chacun de l'adopter, de le supprimer ou de l'ignorer.
- Un conteneur démarre seulement quand une application ou une opération en a besoin.
- Un conteneur s'arrête après une période d'inactivité de 2 minutes par défaut, réglable entre 30 secondes et 1 heure. Aucun conteneur ne démarre à l'ouverture de la session.
- Les conteneurs de secours vides sont arrêtés et détruits tout de suite, sauf s'ils sont encore utilisés : ils sont alors gardés et leur suppression est retentée à la reprise.
- Aucun fichier `.deb` n'est conservé après une installation ou une mise à jour.
- Rien n'est installé et aucun conteneur n'est créé sans l'accord de l'utilisateur. Avant d'installer ou de mettre à jour, DebLauncher affiche les paquets concernés : le paquet, ses dépendances, les paquets mis à jour ou retirés, et la taille. Avant de désinstaller, il affiche les paquets qui seront retirés, dépendances devenues inutiles comprises (simulation APT).
- Un paquet sans entrée de menu n'est installé qu'après un avertissement et un accord explicite. Il ne peut pas être lancé depuis DebLauncher.
- Une application à réparer pour la raison `launcher_path_changed` peut être réparée par régénération de ses `.desktop`, sans `.deb`. Les autres raisons demandent une réinstallation avec un `.deb`.
- Le Flatpak appelle Distrobox et les outils de l'hôte avec `flatpak-spawn --host`, ce qui demande la permission Flatpak `--talk-name=org.freedesktop.Flatpak`.
- Les scripts `deblauncher-host` et `deblauncher-run` sont écrits en Python 3 standard, version 3.9 minimum, sans module externe : cela évite le shell et permet de valider strictement les arguments. Ils restent dans le Flatpak. L'hôte les exécute sans copie depuis le chemin stable `active/files`, déduit de `app-path` dans `/.flatpak-info`. Le lien `active` est vérifié vers le commit courant avant usage, sinon l'ouverture est bloquée.
- La minuterie d'inactivité utilise `systemd-run --user` et la session systemd de l'utilisateur. Au démarrage, DebLauncher vérifie aussi cet outil et Python 3.9 ou plus. S'il manque un prérequis, un écran explique quoi corriger et aucune action n'est proposée.
- Le dossier de travail, l'état, les verrous et les icônes sont sous `~/.var/app/io.github.kekeamd.DebLauncher/`. L'hôte et le conteneur peuvent lire le même chemin.
- Les fichiers `.desktop` sont dans `~/.local/share/applications/`. Leurs clés `TryExec` et `Exec` pointent vers les scripts du Flatpak par le chemin stable `active/files`, sans hash de commit : les entrées restent valides après `flatpak update`. Si le chemin enregistré diffère du chemin stable actuel au démarrage, l'application passe `needs_repair` avec la raison `launcher_path_changed` et DebLauncher propose de régénérer le lanceur. Les autres raisons de réparation demandent une réinstallation avec un `.deb`. Si le Flatpak est désinstallé, les entrées disparaissent du menu.
- La suppression des données est toujours proposée. Seuls les dossiers confirmés par l'utilisateur sont supprimés.
- Les dossiers de données présents avant l'installation sont relevés dans `data_folders_before`. À la désinstallation, les dossiers sont cherchés par nom et variantes de nom dans `~/.config`, `~/.cache`, `~/.local/share` et `~/.local/state`, et les dossiers apparus depuis sont proposés dans un second groupe. Tous sont affichés avec leur taille et leur date de dernière modification, décochés par défaut.

## Désinstaller DebLauncher

Un Flatpak ne peut pas exécuter de code quand on le désinstalle. Il y a donc un ordre à suivre :

1. Dans DebLauncher, choisir « Supprimer DebLauncher et tout ce qu'il a créé ». Les conteneurs (y compris ceux qui ne sont plus suivis mais portent l'étiquette DebLauncher), les entrées de menu et les icônes sont supprimés. Les données des applications ne le sont que si l'utilisateur les coche.
2. Désinstaller le Flatpak avec `flatpak uninstall --delete-data io.github.kekeamd.DebLauncher`.

Si le Flatpak est désinstallé en premier, les entrées de menu disparaissent seules, mais les conteneurs `deblauncher*` restent dans Podman. Il faut alors les supprimer à la main avec `distrobox rm`. Pour les lister : `podman ps -a --filter label=io.github.kekeamd.DebLauncher=1`.

## Règles à respecter

Ces règles s'appliquent pendant tout le développement et pendant toute l'exécution du programme.

1. Un seul changement à la fois. Une installation, une mise à jour, une réparation de lanceur, une désinstallation ou une suppression totale prend le verrou d'opération.
2. Le journal d'opération est écrit avant la première modification et effacé après la dernière. S'il reste au démarrage, l'opération a été interrompue.
3. L'état local n'est jamais écrit à moitié : fichier temporaire, renommage, copie `.bak`.
4. DebLauncher ne modifie ou ne supprime que ce qu'il a créé : les fichiers listés dans l'enregistrement, les `.desktop` marqués DebLauncher, et les conteneurs de l'état local ou portant l'étiquette Podman `io.github.kekeamd.DebLauncher=1`. Un conteneur sans cette étiquette n'est jamais touché, même s'il s'appelle `deblauncher`.
5. Aucune suppression de données sans accord explicite, dossier par dossier, décochés par défaut. Chaque chemin est revérifié juste avant la suppression.
6. Jamais de shell, jamais de texte libre dans une commande. L'assistant hôte lance seulement des commandes prévues, avec des arguments validés.
7. Un conteneur utilisé n'est jamais arrêté ni supprimé automatiquement.
8. Pendant une opération active (verrou d'opération tenu), aucune application du conteneur concerné ne se lance, et aucune application ne se lance si l'opération n'a pas de conteneur. Sans verrou, un journal d'opération interrompue n'empêche que le lancement de l'application concernée, sauf à l'étape `cleanup`. Pour une suppression totale interrompue, le lancement est aussi refusé si le conteneur reste à supprimer, ou si la liste des conteneurs restants est absente ou vide hors de l'étape `cleanup`. Une mise à jour, une réparation de lanceur ou une désinstallation ne démarre pas pendant que l'application concernée tourne.
9. Une erreur est toujours expliquée : ce qui s'est passé, si quelque chose a été modifié, et que faire ensuite.
10. Toute modification du projet est vérifiée avant et après : contrôle croisé entre README, roadmap, diagrammes `current/`, `preview.md`, modèle de données et règles, pour éviter toute nouvelle incohérence.
