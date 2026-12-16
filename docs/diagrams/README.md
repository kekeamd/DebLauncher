<!-- Fichier réalisé avec une assistance IA. -->

# Diagrammes de DebLauncher

Ces diagrammes sont des sources Mermaid. Ils décrivent l'architecture prévue avant le début du code.

## Cycle de vie

- `current/` contient les diagrammes proposés et évolutifs.
- Après validation, une copie est placée dans `initial/`. Cette copie ne change plus.
- Chaque changement ultérieur modifie seulement `current/`. `initial/` reste la référence validée.

## Contenu

| Fichier | Sujet |
| --- | --- |
| `use-cases.mmd` | Cas d'utilisation |
| `components.mmd` | Composants de l'application, de l'hôte et des conteneurs |
| `data-model.mmd` | Modèle des données conservées |
| `sequence-install.mmd` | Installation d'un `.deb` |
| `sequence-update.mmd` | Mise à jour par un `.deb` plus récent |
| `sequence-uninstall.mmd` | Désinstallation et choix des données |
| `sequence-launch-stop.mmd` | Démarrage et arrêt d'un conteneur |
| `activity-conflict.mmd` | Choix du conteneur en cas de conflit |
| `states-container.mmd` | États d'un conteneur |

## Points clés

- Le conteneur principal s'appelle `deblauncher`. Les conteneurs de secours s'appellent `deblauncher-2`, `deblauncher-3`, etc.
- Un conteneur démarre seulement quand une application ou une opération en a besoin.
- Un conteneur s'arrête après une période d'inactivité. Aucun conteneur ne démarre à l'ouverture de la session.
- Les conteneurs de secours vides sont arrêtés et détruits tout de suite.
- Aucun fichier `.deb` n'est conservé après une installation ou une mise à jour.
- Le Flatpak appelle Distrobox et les outils de l'hôte avec `flatpak-spawn --host`.
- Le dossier de travail est sous `~/.var/app/io.github.kekeamd.DebLauncher/`. L'hôte et le conteneur peuvent lire le même chemin.
- La suppression des données est toujours proposée. Seuls les dossiers confirmés par l'utilisateur sont supprimés.

## Aperçu

- Sur GitHub : ouvrir [`preview.md`](preview.md). GitHub affiche les diagrammes.
- Sur le site Mermaid Live Editor : coller le contenu d'un fichier `.mmd`.
- Dans un éditeur compatible Mermaid, par exemple VS Code avec une extension Mermaid : ouvrir le fichier `.mmd`.
