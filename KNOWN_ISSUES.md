<!-- Fichier réalisé avec une assistance IA. -->

# Problèmes connus de DebLauncher

Ce fichier liste les problèmes constatés et pas encore réglés. Les nouvelles fonctions prévues sont dans [ROADMAP.md](ROADMAP.md).

Quand un problème est réglé, le retirer de ce fichier dans le même commit que le correctif.

## Applications réelles

### Discord : le partage d'écran (« live ») se ferme aussitôt

- **Symptôme :** le live démarre puis se ferme tout de suite. Le son fonctionne.
- **Cause supposée :** sous Wayland, le partage d'écran passe par le portail du bureau, puis par PipeWire. Il manque peut-être la bibliothèque PipeWire (`libpipewire-0.3`) dans le conteneur. Non vérifié.
- **Diagnostic à faire :**
  - noter si la fenêtre de KDE pour choisir l'écran apparaît ;
  - lancer `echo $XDG_SESSION_TYPE` sur l'hôte ;
  - lancer `distrobox enter deblauncher -- sh -c 'ldconfig -p | grep -E "libpipewire|libva\.|libgbm"'` ;
  - lancer Discord depuis un terminal (`distrobox enter deblauncher -- discord 2>&1 | tee ~/discord-live.log`), démarrer un live, puis chercher dans le journal les mots `pipewire`, `portal`, `capture`, `error`.

### Discord : le salon vocal se reconnecte en boucle

- **Symptôme :** Discord n'arrive pas à rejoindre un salon vocal et réessaie sans fin.
- **Statut :** constaté avant l'ajout automatique de `libpulse0`. À revérifier. Si le problème reste, comparer avec Discord dans un navigateur et lire la sortie de Discord lancé depuis un terminal.

## Performances

### Les opérations sont lentes

- **Cause :** chaque simulation d'installation relance `apt-get update`. Une opération fait aussi beaucoup d'appels `distrobox enter`, chacun prend environ une seconde.
- **Pistes :**
  - ne relancer `apt-get update` que si les listes APT ont plus de quelques minutes ;
  - regrouper plusieurs commandes dans un seul `distrobox enter`.

## Données des applications

- Pour les applications installées avant ce changement, ou adoptées, DebLauncher n'a pas noté les dossiers existants. Les dossiers au nom imprévisible (par exemple `~/.config/manicode` pour Freebuff) ne sont donc pas proposés : ils sont à supprimer à la main.
- La suppression totale ne propose que les dossiers trouvés par nom.
- Le trousseau de clés (KWallet, GNOME Keyring) et les dossiers créés dans les projets (par exemple `.freebuff/`) ne sont jamais supprimés par DebLauncher.

## Conteneurs

### Le conteneur principal recréé n'est pas essayé en premier (E3)

- **Symptôme :** après l'adoption d'un conteneur de secours (par exemple `deblauncher-2`), puis la recréation du conteneur principal `deblauncher`, une nouvelle installation essaie d'abord le conteneur de secours.
- **Cause :** l'ordre d'essai suit le champ `order` de chaque conteneur. Un conteneur créé ou adopté reçoit le plus grand `order` + 1. Le conteneur principal recréé passe donc après le conteneur adopté.
- **Piste :** toujours essayer `deblauncher` en premier, puis les autres dans l'ordre.

### Dépendances retirées sans être affichées dans le plan

La désinstallation réelle lance un `autoremove` sur tout le conteneur. Elle peut donc retirer des paquets qui n'étaient pas dans le plan affiché. Voir [ROADMAP.md, « Dépendances restantes après désinstallation »](ROADMAP.md#dépendances-restantes-après-désinstallation).

### Paquets sans entrée de menu perdus après une adoption

Après la perte de l'état local, l'adoption ne retrouve que les applications qui ont une entrée de menu. Dans le parcours de test, `dl-test-cache` et `dl-test-cli` disparaissent. Voir [ROADMAP.md, « Reprise d'un état perdu ou inconnu »](ROADMAP.md#reprise-dun-état-perdu-ou-inconnu).

## Lanceur et messages

### Notification trompeuse quand le conteneur est occupé

- **Symptôme :** pendant une opération (installation, mise à jour…), lancer une application affiche « Le conteneur s'arrête, l'application démarrera ensuite. ». Or le conteneur ne s'arrête pas : il est seulement occupé.
- **Piste :** dans `src/bin/deblauncher-run`, remplacer ce texte par « The container is busy, the application will start next. » / « Le conteneur est occupé, l'application démarrera ensuite. ».

### Erreur brute au démarrage du conteneur

- **Symptôme :** si le démarrage du conteneur lève une exception, `deblauncher-run` affiche « Impossible de démarrer le conteneur : » suivi du texte brut de l'exception. Ce texte n'est pas traduit et n'est pas placé sous « Détails techniques : ».
- **Piste :** séparer le message traduit et le détail brut, comme pour les autres erreurs du lanceur.

## Mises à jour

### Retour arrière et entrées de menu de même nom

- **Symptôme :** si plusieurs entrées d'un paquet écrivent le même nom de fichier, un retour arrière pendant une mise à jour peut supprimer les anciens fichiers au lieu de les garder.
- **Impact :** rare, les paquets ont en général des noms d'entrée distincts.
