<!-- Fichier réalisé avec une assistance IA. -->

# DebLauncher

DebLauncher est un gestionnaire graphique de paquets `.deb` pour Bazzite et Fedora immuable. Il s'inspire de Gear Lever.

Il installe chaque paquet `.deb` dans un conteneur Distrobox Debian. Il ajoute l'application au menu des applications. Il permet ensuite de la lancer, de la mettre à jour avec un `.deb` plus récent et de la désinstaller. Le système de base n'est pas modifié.

## État du projet

Les diagrammes sont validés : `initial/` est la copie gelée de référence et `current/` évolue.

L'interface GTK4 et Libadwaita est en place et reliée au contrôleur : démarrage, prérequis, liste des applications, réglages, installation, mise à jour, réparation de lanceur, désinstallation, suppression totale, conteneurs orphelins et association des fichiers `.deb`.

Le socle fonctionnel indépendant de l'interface est en place : comparaison des versions Debian, état local atomique, verrous et références d'activité, analyse des simulations APT, fichiers de lanceur, pont vers l'hôte, assistant hôte et lanceur.

Le contrôleur qui relie l'interface au socle orchestre les opérations, les verrous, les journaux de reprise et les erreurs.

Toutes les fonctionnalités de la v1 sont en place. Il reste les tests finaux avant la publication.

Il n'existe pas encore de version installable de DebLauncher.

## Fonctionnalités de la v1

- Installer un `.deb` depuis l'interface ou par double-clic.
- Installer dans un conteneur Debian `deblauncher`. En cas de conflit, essayer les conteneurs de secours `deblauncher-2`, `deblauncher-3`, etc. Créer un nouveau conteneur si aucun conteneur existant ne convient.
- Détruire tout de suite un nouveau conteneur si son installation échoue.
- Démarrer un conteneur seulement quand une application ou une opération en a besoin. Ne jamais démarrer de conteneur à l'ouverture de la session.
- Arrêter un conteneur après une période d'inactivité de 2 minutes par défaut. Cette durée est réglable entre 30 secondes et 1 heure.
- Ne pas arrêter brutalement une application en cours. Partager le compteur d'activité avec le lanceur `deblauncher-run`.
- Simuler l'installation avec `apt-get --simulate` avant de modifier le conteneur.
- Afficher le résultat de la simulation avant d'installer ou de mettre à jour : le paquet, ses dépendances, les paquets mis à jour ou retirés, la taille. Installer seulement après l'accord de l'utilisateur. Demander aussi son accord avant de créer un conteneur.
- Marquer le paquet comme installé manuellement avec `apt-mark manual`. Garder les dépendances et nettoyer le cache APT.
- Ne conserver aucun fichier `.deb` après une installation ou une mise à jour.
- Mettre à jour une application avec un `.deb` fourni par l'utilisateur. Lire les métadonnées dans le conteneur de l'application. Comparer le nom du paquet et la version avec les règles de version Debian. Pour une application en bon état, accepter seulement une version plus récente. Pour une application « à réparer », accepter une version égale ou plus récente, avec priorité à la même version. Demander confirmation, puis réinstaller dans le même conteneur. Garder l'ancienne version si l'installation échoue. Si elle est abîmée, marquer l'application « à réparer ».
- Simuler la désinstallation et afficher les paquets qui seront retirés, dépendances devenues inutiles comprises. Désinstaller ensuite avec `apt-get remove --purge`, `apt-get autoremove --purge` et le nettoyage du cache APT.
- Proposer de supprimer ou de conserver les données de l'application. Ne supprimer que les dossiers XDG confirmés par l'utilisateur. Ces dossiers sont cherchés à la désinstallation par nom et variantes de nom dans `~/.config`, `~/.cache`, `~/.local/share` et `~/.local/state`, affichés avec leur taille et leur date de dernière modification, et décochés par défaut. Un avertissement en bas de la fenêtre signale que des données peuvent rester, et liste les emplacements à vérifier.
- Arrêter et détruire un conteneur de secours devenu vide.
- Ajouter les applications au menu avec un fichier `.desktop`, une icône et un lanceur. Les entrées disparaissent du menu si le Flatpak est désinstallé.
- Avertir quand un paquet n'a pas d'entrée de menu. Ne l'installer qu'après un accord explicite. Il ne pourra pas être lancé depuis DebLauncher.
- Supprimer DebLauncher et tout ce qu'il a créé depuis l'interface, avant de désinstaller le Flatpak.
- Si l'état local est perdu, retrouver les conteneurs DebLauncher grâce à leur étiquette Podman et proposer de les adopter, de les supprimer ou de les ignorer.
- Régénérer un lanceur dont le chemin a changé, sans fichier `.deb`. Les autres applications à réparer demandent une réinstallation avec un `.deb`.
- Suivre le thème clair ou sombre du système. Afficher l'interface en français ou en anglais selon la langue du système.
- Proposer l'association des fichiers `.deb` avec DebLauncher après accord de l'utilisateur. Ce choix reste modifiable dans les réglages.

La mise à jour automatique des applications n'est pas dans la v1. Elle est notée dans les [pistes futures](ROADMAP.md).

## Principe de fonctionnement

- L'application principale est un Flatpak GTK4 et Libadwaita, avec des interfaces Blueprint et un identifiant `io.github.kekeamd.DebLauncher`.
- La logique métier est séparée de l'interface. Elle gère les versions, l'état local, les conteneurs et les commandes APT.
- Le Flatpak appelle l'hôte avec `flatpak-spawn --host`. Un assistant hôte, `deblauncher-host`, exécute Distrobox, Podman et APT. Les scripts `deblauncher-host` et `deblauncher-run` sont écrits en Python 3 standard, version 3.9 minimum, sans module externe : cela évite le shell et permet de valider strictement les arguments. Ils restent dans le Flatpak. L'hôte les exécute sans copie depuis le chemin stable `active/files`, jamais depuis le dossier d'un commit.
- Le lanceur `deblauncher-run` démarre une application depuis le menu et partage le compteur d'activité avec DebLauncher. Il reste simple pour limiter son temps de démarrage.
- La minuterie d'inactivité utilise `systemd-run --user` et la session systemd de l'utilisateur.
- L'état des applications et des conteneurs est conservé dans un fichier JSON local, sous `~/.var/app/io.github.kekeamd.DebLauncher/`. Le dossier de travail, les verrous et les icônes sont au même endroit.
- Chaque conteneur créé par DebLauncher porte une étiquette Podman. C'est la preuve qu'il lui appartient : un conteneur sans cette étiquette n'est jamais touché.
- Les fichiers `.desktop` sont placés dans `~/.local/share/applications/`. Leurs clés `TryExec` et `Exec` pointent vers les scripts du Flatpak par le chemin stable `active/files`, sans hash de commit : les entrées restent valides après `flatpak update`. Si ce chemin enregistré diffère du chemin stable actuel au démarrage (passage d'une installation utilisateur à une installation système, par exemple), l'application passe « à réparer » (raison `launcher_path_changed`) et DebLauncher propose de régénérer le lanceur. Pour les autres raisons, il faut réinstaller avec un `.deb`. Si le Flatpak est désinstallé, les entrées disparaissent du menu.
- Les règles à respecter décrites dans la [documentation des diagrammes](docs/diagrams/README.md) s'appliquent pendant tout le développement et pendant toute l'exécution du programme.

## Langues et conventions

- Le code et les identifiants techniques sont en anglais.
- Les commentaires du code sont en français.
- L'interface suit la langue du système : français ou anglais.
- La documentation du projet est en français.

## Désinstaller DebLauncher

Un Flatpak ne peut pas exécuter de code quand on le désinstalle. L'ordre à suivre :

1. Dans DebLauncher, choisir « Supprimer DebLauncher et tout ce qu'il a créé ». Les conteneurs (y compris ceux qui ne sont plus suivis mais portent l'étiquette DebLauncher), les entrées de menu et les icônes sont supprimés. Les données des applications ne le sont que si l'utilisateur les coche.
2. Désinstaller le Flatpak avec `flatpak uninstall --delete-data io.github.kekeamd.DebLauncher`.

Si le Flatpak est désinstallé en premier, les entrées de menu disparaissent seules, mais les conteneurs `deblauncher*` restent dans Podman. Il faut alors les supprimer à la main avec `distrobox rm`. Pour les lister : `podman ps -a --filter label=io.github.kekeamd.DebLauncher=1`.

## Sécurité

Un conteneur Distrobox isole les paquets du système de base, mais pas les données de l'utilisateur : il partage le dossier personnel. N'installez que des `.deb` de sources de confiance. DebLauncher affiche ce qui sera installé et demande l'accord avant d'agir. Un indicateur de confiance pour les paquets est noté dans les [pistes futures](ROADMAP.md).

DebLauncher est un Flatpak et appelle l'hôte avec `flatpak-spawn --host`. Il demande pour cela la permission Flatpak `--talk-name=org.freedesktop.Flatpak`, qui donne à l'application un accès complet à l'hôte. Le bac à sable Flatpak ne protège donc pas l'utilisateur contre DebLauncher lui-même. Les portails ne permettent pas de lancer des commandes sur l'hôte : DebLauncher, BoxBuddy et Podman Desktop font le même choix.

Pour limiter ce pouvoir, DebLauncher n'exécute que des commandes prévues, avec des arguments validés et jamais de shell. Les scripts exécutés sur l'hôte, `deblauncher-host` et `deblauncher-run`, sont lus dans le dossier du Flatpak, en lecture seule et non modifiables par l'application.

Ces garde-fous protègent contre les erreurs et les entrées malveillantes venant des `.deb`. Ils ne protègent pas contre un DebLauncher compromis.

## Documentation

- [Compiler, tester et lancer DebLauncher](HOWTOCOMPILE.md) : commandes de compilation, de test, de lancement et de création d'un fichier `.flatpak`.
- [Aperçu des diagrammes](docs/diagrams/preview.md) : diagrammes Mermaid affichés par GitHub.
- [Documentation des diagrammes](docs/diagrams/README.md) : rôle de `current/` et `initial/`, liste des diagrammes.
- [Pistes futures](ROADMAP.md) : évolutions hors v1.

## Prérequis prévus

- Bazzite ou Fedora immuable.
- Flatpak.
- La permission Flatpak `--talk-name=org.freedesktop.Flatpak`, nécessaire à `flatpak-spawn --host`.
- Distrobox et Podman sur l'hôte.
- `systemd-run --user` et une session systemd utilisateur accessible, pour la minuterie d'inactivité.
- Python 3.9 ou plus sur l'hôte, sans module externe, pour les scripts `deblauncher-host` et `deblauncher-run`.

Au démarrage, DebLauncher vérifie ces prérequis sans démarrer de conteneur. S'il en manque un, un écran indique ce qui manque et comment le corriger. Aucune action n'est proposée.

## Licence

DebLauncher est publié sous licence GPL-3.0-only, sans modification. Le texte complet est dans [LICENSE](LICENSE).

## Assistance IA

Le projet est réalisé avec une assistance IA. Chaque fichier source porte l'en-tête « Fichier réalisé avec une assistance IA. ».
