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
  'deblauncher/controller.py',
  'deblauncher/controller_apps.py',
  'deblauncher/controller_common.py',
  'deblauncher/controller_install.py',
  'deblauncher/dialogs.py',
  'deblauncher/error_texts.py',
  'deblauncher/main.py',
  'deblauncher/prerequisites_window.py',
  'deblauncher/ui_messages.py',
  'deblauncher/ui_model.py',
  'deblauncher/window.py',
  subdir: 'deblauncher',
)

py.install_sources(
  'deblauncher/core/__init__.py',
  'deblauncher/core/apt.py',
  'deblauncher/core/constants.py',
  'deblauncher/core/desktop.py',
  'deblauncher/core/host_bridge.py',
  'deblauncher/core/locks.py',
  'deblauncher/core/state.py',
  'deblauncher/core/versions.py',
  subdir: 'deblauncher/core',
)

install_data(
  'bin/deblauncher-host',
  'bin/deblauncher-run',
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)

configure_file(
  input: 'io.github.kekeamd.DebLauncher.in',
  output: app_id,
  copy: true,
  install: true,
  install_dir: bindir,
  install_mode: 'rwxr-xr-x',
)
