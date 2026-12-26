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

### L'ouverture d'un lien web depuis une application échoue parfois

- **Symptôme :** dans une application, cliquer sur un lien web n'ouvre rien. Par exemple, Freebuff propose d'ouvrir une prévisualisation dans un site web : l'action n'aboutit pas. L'erreur est silencieuse et l'application ne plante pas.
- **Cause supposée :** non connue. Le lien est peut-être transmis au navigateur de l'hôte par `xdg-open`, et ce passage échoue dans le conteneur.

## Performances

### Les opérations sont lentes

- **Cause :** chaque simulation d'installation relance `apt-get update`. Une opération fait aussi beaucoup d'appels `distrobox enter`, chacun prend environ une seconde.
- **Pistes :**
  - ne relancer `apt-get update` que si les listes APT ont plus de quelques minutes ;
  - regrouper plusieurs commandes dans un seul `distrobox enter`.

## Conteneurs

### Paquets sans entrée de menu perdus après une adoption

Après la perte de l'état local, l'adoption ne retrouve que les applications qui ont une entrée de menu. Dans le parcours de test, `dl-test-cache` et `dl-test-cli` disparaissent. Voir [ROADMAP.md, « Reprise d'un état perdu ou inconnu »](ROADMAP.md#reprise-dun-état-perdu-ou-inconnu).

## Mises à jour

### Retour arrière et entrées de menu de même nom

- **Symptôme :** si plusieurs entrées d'un paquet écrivent le même nom de fichier, un retour arrière pendant une mise à jour peut supprimer les anciens fichiers au lieu de les garder.
- **Impact :** rare, les paquets ont en général des noms d'entrée distincts.
