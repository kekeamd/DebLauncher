# Fichier réalisé avec une assistance IA.

project(
  'deblauncher',
  version: '0.1.0',
  meson_version: '>= 1.0.0',
  license: 'GPL-3.0-only',
)

gnome = import('gnome')
i18n = import('i18n')
python = import('python')

# GTK4 et Libadwaita ne sont pas liés à la compilation : l'application est en
# Python et ces bibliothèques viennent du runtime Flatpak org.gnome.Platform//51.
# Les fichiers de développement et pkg-config ne sont pas nécessaires.

py = python.find_installation('python3')

app_id = 'io.github.kekeamd.DebLauncher'

prefix = get_option('prefix')
bindir = get_option('bindir')
pkgdatadir = get_option('datadir') / meson.project_name()
localedir = get_option('localedir')

subdir('data')
subdir('src')
subdir('po')

gnome.post_install(
  update_desktop_database: true,
  gtk_update_icon_cache: true,
)

test(
  'unit-tests',
  py,
  args: [
    '-m', 'unittest', 'discover',
    '-s', meson.current_source_dir() + '/tests',
  ],
  workdir: meson.current_source_dir(),
)
