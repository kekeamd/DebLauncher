#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Lance tous les tests et vérifie les stubs attendus du contrôleur.

Tant que les corps des méthodes du contrôleur ne sont pas écrits, certains
tests échouent avec `NotImplementedError`. Seuls les tests explicitement listés
dans `EXPECTED_STUB_TESTS` sont acceptés, et seulement si l'erreur vient bien
de `src/deblauncher/controller.py`. Toute autre erreur, y compris un
`NotImplementedError` inattendu ou levé pendant le montage d'un test, fait
échouer le lanceur. Le nombre exact de stubs observés doit aussi correspondre.
"""

import os
import traceback
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS_DIR)
CONTROLLER_PATH = os.path.realpath(
    os.path.join(ROOT, "src", "deblauncher", "controller.py")
)

# Liste exhaustive des tests autorisés à échouer sur un stub du contrôleur.
# Quand une méthode du contrôleur est implémentée, retirer les tests concernés.
EXPECTED_STUB_TESTS = frozenset({
    "test_controller.InstallTest.test_install_cancelled_when_no_menu_entry_refused",
    "test_controller.InstallTest.test_install_cancelled_when_plan_refused",
    "test_controller.InstallTest.test_install_conflict_falls_back_to_secondary_container",
    "test_controller.InstallTest.test_install_creates_primary_container_with_journal_first",
    "test_controller.InstallTest.test_install_invalid_deb_cleans_up",
    "test_controller.InstallTest.test_install_refuses_container_creation",
    "test_controller.InstallTest.test_install_routes_existing_package_to_update",
    "test_controller.InstallTest.test_install_success_new_package",
    "test_controller.OrphanTest.test_adopt_container_rebuilds_apps_as_recovered",
    "test_controller.OrphanTest.test_delete_orphan_container_requires_confirmation",
    "test_controller.RemoveAllTest.test_prepare_remove_all_summarizes",
    "test_controller.RemoveAllTest.test_remove_all_partial_on_data_error",
    "test_controller.RemoveAllTest.test_remove_all_requires_confirmation",
    "test_controller.RemoveAllTest.test_remove_all_success",
    "test_controller.RepairLauncherTest.test_repair_launcher_failure_keeps_journal",
    "test_controller.RepairLauncherTest.test_repair_launcher_refuses_running_app",
    "test_controller.RepairLauncherTest.test_repair_launcher_rejects_other_reason",
    "test_controller.RepairLauncherTest.test_repair_launcher_rewrites_desktop",
    "test_controller.SettingsTest.test_readonly_state_refuses_changes",
    "test_controller.SettingsTest.test_set_deb_association_saves_and_calls_host",
    "test_controller.SettingsTest.test_set_idle_timeout_clamps_and_saves",
    "test_controller.StartupTest.test_check_prerequisites_returns_host_result",
    "test_controller.StartupTest.test_list_apps_returns_tracked_apps",
    "test_controller.StartupTest.test_startup_detects_menu_missing_and_launcher_path_changed",
    "test_controller.StartupTest.test_startup_empty_state",
    "test_controller.StartupTest.test_startup_marks_missing_container_needs_repair",
    "test_controller.StartupTest.test_startup_readonly_newer_schema",
    "test_controller.StartupTest.test_startup_reports_orphans_and_ignore_hides_them",
    "test_controller.UninstallTest.test_prepare_uninstall_refuses_running_app",
    "test_controller.UninstallTest.test_prepare_uninstall_returns_plan_and_folders",
    "test_controller.UninstallTest.test_uninstall_app_deletes_selected_data_and_files",
    "test_controller.UninstallTest.test_uninstall_app_keeps_failed_path_in_journal",
    "test_controller.UninstallTest.test_uninstall_destroys_empty_secondary_container",
    "test_controller.UpdateTest.test_update_failure_keeps_previous_version_if_intact",
    "test_controller.UpdateTest.test_update_failure_marks_update_incomplete_if_damaged",
    "test_controller.UpdateTest.test_update_newer_version_updates_state",
    "test_controller.UpdateTest.test_update_reinstall_same_version_for_repair",
    "test_controller.UpdateTest.test_update_rejects_same_version_for_ok_app",
    "test_controller.UpdateTest.test_update_rejects_unrelated_package",
    "test_controller_critical.InstallCriticalTest.test_install_apt_failure_rolls_back",
    "test_controller_critical.InstallCriticalTest.test_install_conflict_creates_next_free_container_after_consent",
    "test_controller_critical.InstallCriticalTest.test_install_conflict_refuses_new_container",
    "test_controller_critical.InstallCriticalTest.test_install_container_creation_failure_cleans_partial",
    "test_controller_critical.InstallCriticalTest.test_install_existing_package_rejects_same_version",
    "test_controller_critical.InstallCriticalTest.test_install_menu_failure_removes_package",
    "test_controller_critical.InstallCriticalTest.test_install_no_menu_entry_accepted_when_confirmed",
    "test_controller_critical.InstallCriticalTest.test_install_refuses_when_operation_lock_held",
    "test_controller_critical.InstallCriticalTest.test_install_rejects_incompatible_architecture",
    "test_controller_critical.InstallCriticalTest.test_install_rejects_missing_source_file",
    "test_controller_critical.RemoveAllCriticalTest.test_prepare_remove_all_refuses_running_app",
    "test_controller_critical.RemoveAllCriticalTest.test_remove_all_continues_after_container_failure",
    "test_controller_critical.RemoveAllCriticalTest.test_remove_all_refuses_when_operation_lock_held",
    "test_controller_critical.RemoveAllCriticalTest.test_remove_all_removes_leftover_managed_desktops",
    "test_controller_critical.RepairCriticalTest.test_repair_launcher_invalid_desktop_keeps_needs_repair",
    "test_controller_critical.RepairCriticalTest.test_repair_launcher_rewrites_multiple_desktops",
    "test_controller_critical.RepairCriticalTest.test_repair_launcher_unknown_app",
    "test_controller_critical.RepairCriticalTest.test_repair_launcher_writes_journal_before_desktop",
    "test_controller_critical.SettingsCriticalTest.test_set_deb_association_host_failure_keeps_state",
    "test_controller_critical.StartupCriticalTest.test_startup_does_not_prompt_association_twice",
    "test_controller_critical.StartupCriticalTest.test_startup_purges_stale_references_and_keeps_active",
    "test_controller_critical.StartupCriticalTest.test_startup_restores_valid_backup",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_install_with_installed_package",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_install_without_package",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_remove_all",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_repair_launcher",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_uninstall",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_update_damaged",
    "test_controller_critical.StartupCriticalTest.test_startup_resumes_interrupted_update_intact",
    "test_controller_critical.UninstallCriticalTest.test_prepare_uninstall_simulation_failure",
    "test_controller_critical.UninstallCriticalTest.test_prepare_uninstall_starts_stopped_container",
    "test_controller_critical.UninstallCriticalTest.test_prepare_uninstall_unknown_app",
    "test_controller_critical.UninstallCriticalTest.test_uninstall_package_failure_keeps_journal",
    "test_controller_critical.UninstallCriticalTest.test_uninstall_primary_arms_timer_without_destroy",
    "test_controller_critical.UninstallCriticalTest.test_uninstall_refuses_running_app",
    "test_controller_critical.UninstallCriticalTest.test_uninstall_secondary_keeps_container_with_other_app",
    "test_controller_critical.UpdateCriticalTest.test_update_app_not_found",
    "test_controller_critical.UpdateCriticalTest.test_update_cancelled_when_plan_refused",
    "test_controller_critical.UpdateCriticalTest.test_update_container_missing",
    "test_controller_critical.UpdateCriticalTest.test_update_menu_failure_marks_update_incomplete",
    "test_controller_critical.UpdateCriticalTest.test_update_refuses_running_app",
    "test_controller_critical.UpdateCriticalTest.test_update_rejects_incompatible_architecture",
    "test_controller_critical.UpdateCriticalTest.test_update_repair_app_with_newer_version_uses_update_mode",
    "test_controller_critical.UpdateCriticalTest.test_update_simulation_failure_keeps_app",
    "test_controller_extra.ControllerExtraTest.test_install_plan_exposes_scripts_sizes_and_removals",
    "test_controller_extra.ControllerExtraTest.test_install_plan_reports_absence_of_scripts",
    "test_controller_extra.ControllerExtraTest.test_install_prompt_exception_cleans_temp_file",
    "test_controller_extra.ControllerExtraTest.test_operation_lock_is_released_after_cancel_and_failure",
    "test_controller_extra.ControllerExtraTest.test_readonly_state_blocks_all_mutations_without_host_calls",
    "test_controller_extra.ControllerExtraTest.test_restart_startup_does_not_repeat_association_or_actions",
    "test_controller_extra.ControllerExtraTest.test_update_plan_exposes_reinstall_scripts_and_apt_plan",
    "test_controller_fakehost.SecondStartupCallTest.test_second_startup_uses_only_read_commands",
})


def _raised_by_controller(tb):
    """Retourne vrai si la dernière frame de l'erreur vient du contrôleur."""
    frames = traceback.extract_tb(tb)
    return bool(frames) and os.path.realpath(frames[-1].filename) == CONTROLLER_PATH


class StubAwareResult(unittest.TextTestResult):
    """Résultat de test qui accepte uniquement les stubs attendus."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.expected_stubs = set()

    def _is_expected_stub(self, test, err):
        return (
            isinstance(err[1], NotImplementedError)
            and test.id() in EXPECTED_STUB_TESTS
            and _raised_by_controller(err[2])
        )

    def addError(self, test, err):
        if self._is_expected_stub(test, err):
            self.expected_stubs.add(test.id())
            return
        super().addError(test, err)

    def addFailure(self, test, err):
        super().addFailure(test, err)


def main():
    sys.path.insert(0, TESTS_DIR)
    suite = unittest.defaultTestLoader.discover(TESTS_DIR, pattern="test_*.py")
    runner = unittest.TextTestRunner(
        verbosity=1, resultclass=StubAwareResult
    )
    result = runner.run(suite)
    missing = sorted(EXPECTED_STUB_TESTS - result.expected_stubs)
    unexpected = sorted(result.expected_stubs - EXPECTED_STUB_TESTS)
    print(
        "Stubs attendus (NotImplementedError) : %d/%d"
        % (len(result.expected_stubs), len(EXPECTED_STUB_TESTS))
    )
    if missing:
        print("Stubs attendus absents : %s" % ", ".join(missing))
    if unexpected:
        print("Stubs inattendus : %s" % ", ".join(unexpected))
    success = result.wasSuccessful() and not missing and not unexpected
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
