# Fichier réalisé avec une assistance IA.

subdir('ui')

config = configuration_data()
config.set('APP_ID', app_id)
config.set('VERSION', meson.project_version())
config.set('PKGDATADIR', prefix / pkgdatadir)
config.set('LOCALEDIR', prefix / localedir)

configure_file(
  input: 'deblauncher/config.py.in',
  output: 'config.py',
  configuration: config,
  install: true,
  install_dir: py.get_install_dir() / 'deblauncher',
)

py.install_sources(
  'deblauncher/__init__.py',
  'deblauncher/application.py',
  'deblauncher/dialogs.py',
  'deblauncher/main.py',
  'deblauncher/prerequisites_window.py',
  'deblauncher/window.py',
  subdir: 'deblauncher',
)

configure_file(
  input: 'io.github.kekeamd.DebLauncher.in',
  output: app_id,
  copy: true,
  install: true,
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)
