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

dependency('gtk4', version: '>= 4.24')
dependency('libadwaita-1', version: '>= 1.10')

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
