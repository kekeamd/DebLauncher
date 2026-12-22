<!-- Fichier réalisé avec une assistance IA. -->

# Compiler, tester et lancer DebLauncher

Ce guide donne les commandes pour tester, compiler et lancer DebLauncher ; l'interface reliée au contrôleur appelle l'hôte par le pont Flatpak. L'application ne se lance pas directement depuis les sources : la compilation génère `src/deblauncher/config.py` depuis `src/deblauncher/config.py.in`, les fichiers `.ui` compilés depuis les Blueprints, et `deblauncher.gresource`, qui regroupe ces fichiers `.ui`. Sur Bazzite ou Fedora immuable, la méthode Flatpak est recommandée, car le SDK fournit tous les outils de compilation ; la méthode Meson locale reste possible si les outils de l'annexe sont installés, par exemple dans un conteneur Distrobox.

| Je veux… | Section |
|---|---|
| Vérifier que le code fonctionne | [Lancer les tests](#lancer-les-tests) |
| Installer DebLauncher sur ma machine | [Installer avec Flatpak](#installer-avec-flatpak-recommandé) |
| Installer DebLauncher sur un autre PC | [Créer un fichier .flatpak](#créer-un-fichier-flatpak-pour-un-autre-pc) |
| Développer sans Flatpak (dans une Distrobox) | [Développer avec Meson](#développer-avec-meson-sans-flatpak) |
| Corriger une erreur de compilation ou d'installation | [Dépannage](#dépannage) |

## Lancer les tests

Les tests vérifient la cohérence des fichiers (Blueprints, ressources, traductions, empaquetage), le socle, le contrôleur et les scripts hôte, avec un faux hôte. Ils n'ont besoin ni de GTK, ni de Flatpak, ni de compilation.

Depuis la racine du dépôt :

```bash
python3 tests/run_tests.py
```

Pour voir le détail de chaque test sans les refus de `run_tests.py` :

```bash
python3 -m unittest discover -s tests -v
```

Après une configuration Meson, les mêmes tests se lancent aussi avec :

```bash
meson test -C _build --print-errorlogs
```

Pour les tests sur hôte réel et la liste de ce qui est couvert, voir [TESTS.md](TESTS.md).

## Installer avec Flatpak (recommandé)

C'est la méthode prévue pour Bazzite et Fedora immuable. Le manifeste `io.github.kekeamd.DebLauncher.yml` utilise le runtime `org.gnome.Platform//51` et le SDK `org.gnome.Sdk//51`.

### 1. Préparer les outils

```bash
flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo
```

```bash
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
```

Le paquet système `flatpak-builder` doit aussi être installé.

### 2. Compiler et installer

Depuis la racine du dépôt :

```bash
flatpak-builder --user --install --force-clean builddir io.github.kekeamd.DebLauncher.yml
```

**Dans une Distrobox** (cas habituel sur Bazzite), utiliser cette commande, qui contourne les erreurs FUSE et D-Bus (détails dans [Dépannage](#dépannage)) :

```bash
dbus-run-session -- sh -c 'DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" flatpak-builder --user --install --force-clean --disable-rofiles-fuse builddir io.github.kekeamd.DebLauncher.yml'
```

Le dossier `builddir/` est ignoré par Git (`.gitignore`). Le SDK GNOME fournit Python 3, PyGObject, GTK4, Libadwaita, Meson, Blueprint et gettext : aucun paquet Python séparé n'est à installer pour le Flatpak.

### 3. Lancer

```bash
flatpak run io.github.kekeamd.DebLauncher
```

Pour lancer sans installer le Flatpak localement (avec un dossier `builddir/` déjà compilé) :

```bash
flatpak-builder --run builddir io.github.kekeamd.DebLauncher.yml io.github.kekeamd.DebLauncher
```

### 4. Mettre à jour après une modification du code

Relancer la même commande que l'étape 2 (ou sa version Distrobox) :

```bash
flatpak-builder --user --install --force-clean builddir io.github.kekeamd.DebLauncher.yml
```

`--force-clean` repart d'un dossier de compilation propre, et l'installation remplace la version précédente. Les données de DebLauncher sont gardées.

### 5. Désinstaller

Pour retirer l'application installée pour l'utilisateur courant :

```bash
flatpak uninstall --user io.github.kekeamd.DebLauncher
```

Pour supprimer aussi les données du Flatpak (état local, dossier de travail, icônes et verrous) :

```bash
flatpak uninstall --user --delete-data io.github.kekeamd.DebLauncher
```

Si l'application a été installée pour tout le système, remplacer `--user` par `--system`.

## Créer un fichier .flatpak pour un autre PC

La compilation de la section précédente installe DebLauncher directement : elle ne produit aucun fichier. Pour installer DebLauncher sur un autre PC, on crée un fichier `.flatpak` en deux étapes.

Le dépôt local et le fichier sont créés dans le dossier personnel, hors du projet, pour ne pas les committer par erreur.

### 1. Compiler dans un dépôt local

Depuis la racine du dépôt :

```bash
flatpak-builder --force-clean --repo="$HOME/deblauncher-repo" builddir io.github.kekeamd.DebLauncher.yml
```

**Dans une Distrobox :**

```bash
flatpak-builder --force-clean --repo="$HOME/deblauncher-repo" --disable-rofiles-fuse builddir io.github.kekeamd.DebLauncher.yml
```

### 2. Créer le fichier

```bash
flatpak build-bundle --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo "$HOME/deblauncher-repo" "$HOME/DebLauncher.flatpak" io.github.kekeamd.DebLauncher master
```

- `master` est la branche Flatpak utilisée aujourd'hui par le manifeste.
- Le runtime GNOME n'est pas inclus dans le fichier. `--runtime-repo` permet à l'autre PC de le télécharger tout seul depuis Flathub.
- Les traductions sont incluses dans le fichier (`separate-locales: false` dans le manifeste).

Le fichier obtenu est `~/DebLauncher.flatpak`.

### 3. Installer le fichier sur l'autre PC

Copier le fichier sur l'autre PC, puis :

```bash
flatpak install --user DebLauncher.flatpak
```

Un double-clic sur le fichier ouvre aussi l'installation (Discover sous KDE, Logiciels sous GNOME).

Distrobox et Podman doivent être installés sur cet autre PC. Sinon, DebLauncher affiche l'écran des prérequis.

Si DebLauncher a déjà été installé sur ce PC par `flatpak-builder --install`, le désinstaller d'abord (voir [Désinstaller](#5-désinstaller)), sans `--delete-data` pour garder ses données.

### 4. Installer une nouvelle version du fichier

Créer le nouveau fichier avec les étapes 1 et 2, puis l'installer de la même façon. Si Flatpak répond que l'application est déjà installée :

```bash
flatpak install --user --reinstall DebLauncher.flatpak
```

Les données de DebLauncher, ses conteneurs et les applications installées sont gardés.

## Développer avec Meson (sans Flatpak)

Cette méthode sert au développement local avec les outils listés en annexe. Aucun fichier de développement GTK4 ou Libadwaita et aucun `pkg-config` ne sont nécessaires : l'application est en Python, et la compilation ne fait que compiler les Blueprints, générer les ressources et les traductions. GTK4 et Libadwaita restent nécessaires à l'exécution, avec leurs typelibs GObject utilisés par PyGObject et Blueprint.

Sur un système classique, PyGObject s'installe plutôt avec le paquet système (`python3-gi` sur Debian/Ubuntu, `python3-gobject` sur Fedora) qu'avec `pip`, car il dépend de GTK4 et de Libadwaita.

### 1. Configurer et compiler

Depuis la racine du dépôt :

```bash
meson setup _build --prefix="$HOME/.local"
```

```bash
meson compile -C _build
```

Le dossier `_build/` est ignoré par Git (`.gitignore`).

### 2. Tester

```bash
meson test -C _build --print-errorlogs
```

### 3. Installer et lancer

```bash
meson install -C _build
```

```bash
~/.local/bin/io.github.kekeamd.DebLauncher
```

Si Python ne trouve pas le module `deblauncher`, voir [Dépannage](#dépannage).

**Installation dans une Distrobox** : le dossier personnel est partagé avec l'hôte. L'entrée du menu créée par `meson install` apparaît donc aussi sur l'hôte, mais l'application installée localement ne peut pas s'y lancer : elle a besoin de l'environnement de la Distrobox (PyGObject, GTK4, Libadwaita et chemins du conteneur). C'est normal. L'application se lance dans la Distrobox et l'entrée du menu se retire avec la procédure de désinstallation, ou à la main en cas de problème (voir [Dépannage](#dépannage)).

### 4. Désinstaller

Pour retirer les fichiers installés par `meson install`, sans toucher à l'état ni aux données des applications, lancer les commandes dans la même Distrobox et avec le même dossier `_build` que l'installation :

```bash
meson install -C _build --dry-run
```

```bash
ninja -C _build uninstall
```

La première commande affiche ce qui a été installé. La seconde supprime les fichiers et dossiers créés par `meson install` (programme, ressources, traductions, module Python, données et entrées de menu), à partir du journal d'installation de `_build`. Elle ne supprime pas les fichiers générés par le système dans les dossiers partagés ni les données de l'utilisateur.

Si l'installation a utilisé un autre préfixe que `$HOME/.local`, remettre ce préfixe dans `meson setup` ou `meson configure _build --prefix=...` avant `ninja -C _build uninstall`, pour que Meson retrouve les fichiers installés. Si l'installation a été faite depuis un autre dossier de compilation, lancer `ninja -C <dossier> uninstall` depuis ce dossier.

Pour supprimer ensuite le dossier de compilation :

```bash
rm -rf _build
```

Pour effacer aussi l'état local de DebLauncher et ses éventuels fichiers de travail, icônes et verrous :

```bash
rm -rf "$HOME/.var/app/io.github.kekeamd.DebLauncher"
```

Attention : cette dernière commande supprime l'état de DebLauncher. Elle ne supprime pas les conteneurs Distrobox déjà créés. Pour les supprimer, suivre la section « Désinstaller DebLauncher » du README.

## Dépannage

### `fusermount3: failed to access mountpoint ... Permission denied` (Distrobox)

- **Symptôme :** `flatpak-builder` échoue au nettoyage avec `fusermount3: failed to access mountpoint ... Permission denied`.
- **Cause :** `flatpak-builder` ne peut pas accéder au point de montage FUSE dans une Distrobox.
- **Commande :** ajouter `--disable-rofiles-fuse` à la commande de compilation. Par exemple :

```bash
flatpak-builder --user --install --force-clean --disable-rofiles-fuse builddir io.github.kekeamd.DebLauncher.yml
```

Pour créer un fichier `.flatpak` dans une Distrobox, la commande devient :

```bash
flatpak-builder --force-clean --repo="$HOME/deblauncher-repo" --disable-rofiles-fuse builddir io.github.kekeamd.DebLauncher.yml
```

### `Could not connect: No such file or directory` (Distrobox, pas de bus système D-Bus)

- **Symptôme :** l'installation échoue avec `Could not connect: No such file or directory`.
- **Cause :** le bus système D-Bus n'existe pas dans la Distrobox.
- **Commande :** utiliser une session D-Bus temporaire :

```bash
dbus-run-session -- sh -c 'DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" flatpak-builder --user --install --force-clean --disable-rofiles-fuse builddir io.github.kekeamd.DebLauncher.yml'
```

### Python ne trouve pas le module `deblauncher` (Meson)

- **Symptôme :** Python ne trouve pas le module `deblauncher` au lancement.
- **Cause :** le dossier des paquets Python installés n'est pas dans le chemin de recherche de Python.
- **Commande :** ajouter le dossier des paquets Python installés (affiché par `meson install`) à `PYTHONPATH` avant de lancer, par exemple :

```bash
PYTHONPATH="$HOME/.local/lib/python3/dist-packages" ~/.local/bin/io.github.kekeamd.DebLauncher
```

Adapter le chemin et la version de Python au système.

### DebLauncher reste dans le menu après la désinstallation Meson

- **Symptôme :** `_build` a été supprimé, la Distrobox a été recréée, ou l'application reste dans le menu de l'hôte après `ninja uninstall`.
- **Cause :** le journal d'installation de `_build` n'est plus disponible pour retirer l'entrée, ou le menu garde une entrée en cache.
- **Commande :** supprimer l'entrée et les fichiers associés à la main. Cette commande peut être lancée depuis l'hôte ou depuis la Distrobox : le dossier `$HOME/.local` est le même.

```bash
rm -f "$HOME/.local/share/applications/io.github.kekeamd.DebLauncher.desktop"
```

```bash
rm -f "$HOME/.local/share/metainfo/io.github.kekeamd.DebLauncher.metainfo.xml"
```

```bash
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/io.github.kekeamd.DebLauncher.svg"
```

```bash
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
```

```bash
gtk4-update-icon-cache "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
```

Pour retirer aussi les fichiers du programme et le module Python, compléter si nécessaire (adapter le chemin Python affiché par `meson install --dry-run` avant de supprimer `_build`) :

```bash
rm -f "$HOME/.local/bin/io.github.kekeamd.DebLauncher"
```

```bash
rm -f "$HOME/.local/bin/deblauncher-host"
```

```bash
rm -f "$HOME/.local/bin/deblauncher-run"
```

```bash
rm -rf "$HOME/.local/share/deblauncher"
```

```bash
for dir in "$HOME"/.local/lib/python*/site-packages/deblauncher "$HOME"/.local/lib/python*/dist-packages/deblauncher; do
  [ -e "$dir" ] && rm -rf "$dir"
done
```

Vérifier ensuite :

```bash
ls -l "$HOME/.local/share/applications/io.github.kekeamd.DebLauncher.desktop"
```

```bash
flatpak list --app | grep io.github.kekeamd.DebLauncher
```

Si le fichier n'existe plus, l'entrée du menu peut encore rester en cache : se déconnecter puis se reconnecter à la session. Si le Flatpak apparaît, il est indépendant de l'installation Meson : le désinstaller avec `flatpak uninstall --user io.github.kekeamd.DebLauncher` (ou `--system` s'il a été installé pour tout le système).

## Annexe : outils nécessaires

### Méthode Flatpak

- `flatpak` ;
- `flatpak-builder` ;
- le SDK `org.gnome.Sdk//51` : Meson, Ninja, Blueprint, gettext, Python 3, PyGObject, GTK4 ≥ 4.24, Libadwaita ≥ 1.10, GLib et les outils post-installation ;
- le runtime `org.gnome.Platform//51` pour lancer l'application.

### Méthode Meson locale

- Python 3.9 ou plus récent avec PyGObject (voir `requirements.txt`) ;
- Meson ≥ 1.0 ;
- Ninja ;
- `blueprint-compiler` (Blueprint) ;
- `gettext` (`msgfmt`, `xgettext`, `msgmerge`) ;
- les outils GLib (`glib-compile-resources`) ;
- GTK4 et Libadwaita installés avec leurs typelibs GObject :
  - l'interface a été validée avec GTK 4.14 et Libadwaita 1.5 ;
  - le runtime Flatpak cible GTK 4.24 et Libadwaita 1.10 ;
  - sur Fedora/Bazzite, `libadwaita` fournit `Adw-1.typelib` et `gtk4` fournit `Gtk-4.0.typelib` ;
  - sur Debian/Ubuntu, les paquets sont `gir1.2-adw-1` et `gir1.2-gtk-4.0` ;
- pour `meson install` (optionnels, ignorés s'ils sont absents) : `update-desktop-database` et `gtk4-update-icon-cache`.

### Tests

- Python 3 uniquement (bibliothèque standard : `unittest`, `ast`, etc.) ; aucune dépendance externe.
