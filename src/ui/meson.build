# Fichier réalisé avec une assistance IA.

blueprints = custom_target(
  'blueprints',
  input: files(
    'association-dialog.blp',
    'create-container-dialog.blp',
    'install-plan-dialog.blp',
    'message-dialog.blp',
    'no-menu-entry-dialog.blp',
    'orphan-containers-dialog.blp',
    'prerequisites-window.blp',
    'remove-all-dialog.blp',
    'settings-dialog.blp',
    'uninstall-dialog.blp',
    'update-plan-dialog.blp',
    'window.blp',
  ),
  output: '.',
  command: [
    find_program('blueprint-compiler'),
    'batch-compile',
    '@OUTPUT@',
    '@CURRENT_SOURCE_DIR@',
    '@INPUT@',
  ],
)

gnome.compile_resources(
  'deblauncher',
  'ui.gresource.xml',
  gresource_bundle: true,
  dependencies: blueprints,
  install: true,
  install_dir: pkgdatadir,
)
