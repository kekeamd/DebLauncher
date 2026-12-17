<!-- Fichier réalisé avec une assistance IA. -->

# Compiler, tester et lancer DebLauncher

Ce guide donne les commandes pour tester, compiler et lancer DebLauncher dans son état actuel. L'interface est une démonstration statique : les boutons et les menus ouvrent des écrans d'exemple, sans fonctionnalités réelles.

Sur Bazzite ou Fedora immuable, la méthode Flatpak est recommandée : le SDK fournit tous les outils de compilation. La méthode Meson locale reste possible si les outils listés en bas du guide sont installés, par exemple dans un conteneur Distrobox.

## Lancer les tests

Les tests unitaires vérifient la cohérence des fichiers (Blueprints, Python, ressources, traductions et empaquetage). Ils n'ont besoin ni de GTK, ni de Flatpak, ni de compilation.

Depuis la racine du dépôt :

```bash
python3 -m unittest discover -s tests
```

Pour afficher le détail de chaque test :

```bash
python3 -m unittest discover -s tests -v
```

Après une configuration Meson, les mêmes tests se lancent aussi avec :

```bash
meson test -C _build --print-errorlogs
```

## Lancer le programme sans compilation ?

Ce n'est pas possible directement depuis les sources. L'application a besoin de fichiers générés à la compilation :

- `src/deblauncher/config.py`, généré par Meson depuis `src/deblauncher/config.py.in` ;
- les fichiers `.ui` compilés depuis les Blueprints ;
- `deblauncher.gresource`, qui regroupe ces fichiers `.ui`.

Il faut donc compiler avec Flatpak (méthode recommandée) ou avec Meson.

## Compiler et lancer avec Flatpak (recommandé)

C'est la méthode prévue pour Bazzite et Fedora immuable. Le manifeste `io.github.kekeamd.DebLauncher.yml` utilise le runtime `org.gnome.Platform//51` et le SDK `org.gnome.Sdk//51`.

### 1. Installer les outils et le runtime

```bash
flatpak remote-add --if-not-exists --user flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.gnome.Platform//51 org.gnome.Sdk//51
```

Le paquet système `flatpak-builder` doit aussi être installé.

### 2. Compiler et installer

Depuis la racine du dépôt :

```bash
flatpak-builder --user --install --force-clean builddir io.github.kekeamd.DebLauncher.yml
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

## Compiler et lancer avec Meson (build local)

Cette méthode sert au développement local avec les outils listés en bas du guide. Aucun fichier de développement GTK4 ou Libadwaita et aucun `pkg-config` ne sont nécessaires : l'application est en Python, et la compilation ne fait que compiler les Blueprints, générer les ressources et les traductions. GTK4 et Libadwaita restent nécessaires à l'exécution, avec leurs typelibs GObject utilisés par PyGObject et Blueprint.

Sur un système classique, PyGObject s'installe plutôt avec le paquet système (`python3-gi` sur Debian/Ubuntu, `python3-gobject` sur Fedora) qu'avec `pip`, car il dépend de GTK4 et de Libadwaita.

### 1. Configurer et compiler

Depuis la racine du dépôt :

```bash
meson setup _build --prefix="$HOME/.local"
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
~/.local/bin/io.github.kekeamd.DebLauncher
```

Si Python ne trouve pas le module `deblauncher`, ajouter le dossier des paquets Python installés (affiché par `meson install`) à `PYTHONPATH` avant de lancer, par exemple :

```bash
PYTHONPATH="$HOME/.local/lib/python3/dist-packages" ~/.local/bin/io.github.kekeamd.DebLauncher
```

Adapter le chemin et la version de Python au système.

## Outils nécessaires à la compilation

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
- GTK4 et Libadwaita installés avec leurs typelibs GObject (l'interface a été validée avec GTK 4.14 et Libadwaita 1.5 ; le runtime Flatpak cible GTK 4.24 et Libadwaita 1.10) ; sur Fedora/Bazzite, `libadwaita` fournit `Adw-1.typelib` et `gtk4` fournit `Gtk-4.0.typelib` ; sur Debian/Ubuntu, les paquets sont `gir1.2-adw-1` et `gir1.2-gtk-4.0` ;
- pour `meson install` (optionnels, ignorés s'ils sont absents) : `update-desktop-database` et `gtk4-update-icon-cache`.

### Tests

- Python 3 uniquement (bibliothèque standard : `unittest`, `ast`, etc.) ; aucune dépendance externe.
