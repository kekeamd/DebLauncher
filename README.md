<!-- Fichier réalisé avec une assistance IA. -->

# DebLauncher

DebLauncher est un gestionnaire graphique de paquets `.deb` pour Bazzite et Fedora immuable. Il s'inspire de Gear Lever.

Il installe chaque paquet `.deb` dans un conteneur Distrobox Debian. Il ajoute l'application au menu des applications. Il permet ensuite de la lancer, de la mettre à jour avec un `.deb` plus récent et de la désinstaller. Le système de base n'est pas modifié.

## État du projet

Le projet est en phase de conception. Les diagrammes sont proposés à la validation. Le code n'a pas encore commencé.

Il n'existe pas encore de version installable de DebLauncher.

## Fonctionnalités prévues pour la v1

- Installer un `.deb` depuis l'interface ou par double-clic.
- Installer dans un conteneur Debian `deblauncher`. En cas de conflit, essayer les conteneurs de secours `deblauncher-2`, `deblauncher-3`, etc. Créer un nouveau conteneur si aucun conteneur existant ne convient.
- Détruire tout de suite un nouveau conteneur si son installation échoue.
- Démarrer un conteneur seulement quand une application ou une opération en a besoin. Ne jamais démarrer de conteneur à l'ouverture de la session.
- Arrêter un conteneur après une période d'inactivité de 2 minutes par défaut. Cette durée est réglable.
- Ne pas arrêter brutalement une application en cours. Partager le compteur d'activité avec le lanceur `deblauncher-run`.
- Simuler l'installation avec `apt-get --simulate` avant de modifier le conteneur.
- Marquer le paquet comme installé manuellement avec `apt-mark manual`. Garder les dépendances et nettoyer le cache APT.
- Ne conserver aucun fichier `.deb` après une installation ou une mise à jour.
- Mettre à jour une application avec un `.deb` fourni par l'utilisateur. Comparer le nom du paquet et la version avec les règles de version Debian. Demander confirmation, puis réinstaller dans le même conteneur. Garder l'ancienne version si l'installation échoue.
- Désinstaller un paquet avec `apt-get remove --purge`, `apt-get autoremove --purge` et le nettoyage du cache APT.
- Proposer de supprimer ou de conserver les données de l'application. Ne supprimer que les dossiers XDG confirmés par l'utilisateur.
- Arrêter et détruire un conteneur de secours devenu vide.
- Ajouter les applications au menu avec un fichier `.desktop`, une icône et un lanceur.
- Suivre le thème clair ou sombre du système. Afficher l'interface en français ou en anglais selon la langue du système.
- Proposer l'association des fichiers `.deb` avec DebLauncher après accord de l'utilisateur.

La mise à jour automatique des applications n'est pas dans la v1. Elle est notée dans les [pistes futures](docs/ROADMAP.md).

## Principe de fonctionnement

- L'application principale est un Flatpak GTK4 et Libadwaita, avec des interfaces Blueprint et un identifiant `io.github.kekeamd.DebLauncher`.
- La logique métier est séparée de l'interface. Elle gère les versions, l'état local, les conteneurs et les commandes APT.
- Le Flatpak appelle l'hôte avec `flatpak-spawn --host`. Un assistant hôte, `deblauncher-host`, exécute Distrobox, Podman et APT.
- Le lanceur `deblauncher-run` démarre une application depuis le menu et partage le compteur d'activité avec DebLauncher.
- L'état des applications et des conteneurs est conservé dans un fichier JSON local, sous `~/.var/app/io.github.kekeamd.DebLauncher/`.
- Les fichiers `.desktop` et les icônes sont placés dans `~/.local/share/`.

## Documentation

- [Aperçu des diagrammes](docs/diagrams/preview.md) : diagrammes Mermaid affichés par GitHub.
- [Documentation des diagrammes](docs/diagrams/README.md) : rôle de `current/` et `initial/`, liste des diagrammes.
- [Pistes futures](docs/ROADMAP.md) : évolutions hors v1.

## Prérequis prévus

- Bazzite ou Fedora immuable.
- Flatpak.
- Distrobox et Podman sur l'hôte.

## Licence

DebLauncher est publié sous licence GPL-3.0-only, sans modification.

## Assistance IA

Le projet est réalisé avec une assistance IA. Chaque fichier source porte l'en-tête « Fichier réalisé avec une assistance IA. ».
