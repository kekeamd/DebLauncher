#!/usr/bin/env python3
# Fichier réalisé avec une assistance IA.
"""Lance tous les tests et vérifie les stubs attendus du contrôleur.

Tant que les corps des méthodes du contrôleur ne sont pas écrits, certains
tests échouent avec `NotImplementedError`. Seuls les tests explicitement listés
dans `EXPECTED_STUB_TESTS` sont acceptés, et seulement si l'erreur vient bien
de `src/deblauncher/controller.py`. Toute autre erreur, y compris un
`NotImplementedError` inattendu ou levé pendant le montage d'un test, fait
échouer le lanceur. Les tests sautés et les échecs attendus sont refusés. Le
nombre exact de stubs observés doit aussi correspondre.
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
    "test_controller_install_update.InstallSectionLTest.test_install_accepts_all_architecture",
    "test_controller_install_update.InstallSectionLTest.test_install_apt_clean_failure_keeps_installation",
    "test_controller_install_update.InstallSectionLTest.test_install_apt_failure_destroys_new_container",
    "test_controller_install_update.InstallSectionLTest.test_install_apt_failure_keeps_existing_container",
    "test_controller_install_update.InstallSectionLTest.test_install_conflict_creates_smallest_free_container_name",
    "test_controller_install_update.InstallSectionLTest.test_install_conflict_tries_all_tracked_containers_in_order",
    "test_controller_install_update.InstallSectionLTest.test_install_conflict_with_empty_or_illegible_output_fails_cleanly",
    "test_controller_install_update.InstallSectionLTest.test_install_container_architecture_error_is_reported",
    "test_controller_install_update.InstallSectionLTest.test_install_copies_source_to_work_with_safe_name",
    "test_controller_install_update.InstallSectionLTest.test_install_does_not_start_new_container_before_creation_consent",
    "test_controller_install_update.InstallSectionLTest.test_install_existing_package_rejects_older_version",
    "test_controller_install_update.InstallSectionLTest.test_install_fatal_error_with_conflict_word_does_not_fall_back",
    "test_controller_install_update.InstallSectionLTest.test_install_full_plan_and_scripts_do_not_block",
    "test_controller_install_update.InstallSectionLTest.test_install_incomplete_menu_result_rolls_back",
    "test_controller_install_update.InstallSectionLTest.test_install_journal_written_before_install_deb",
    "test_controller_install_update.InstallSectionLTest.test_install_mark_manual_failure_rolls_back",
    "test_controller_install_update.InstallSectionLTest.test_install_new_container_start_failure_cleans_up",
    "test_controller_install_update.InstallSectionLTest.test_install_package_status_unavailable_keeps_installation",
    "test_controller_install_update.InstallSectionLTest.test_install_plan_refused_cleans_work_and_no_install",
    "test_controller_install_update.InstallSectionLTest.test_install_prompt_exception_cleans_temp_and_releases_lock",
    "test_controller_install_update.InstallSectionLTest.test_install_rejects_directory_symlink_and_unreadable_source",
    "test_controller_install_update.InstallSectionLTest.test_install_repair_app_same_version_routes_to_reinstall",
    "test_controller_install_update.InstallSectionLTest.test_install_rollback_cleanup_failure_keeps_original_error_and_journal",
    "test_controller_install_update.InstallSectionLTest.test_install_routes_tracked_package_to_its_secondary_container",
    "test_controller_install_update.InstallSectionLTest.test_install_simulation_errors_are_fatal_without_fallback",
    "test_controller_install_update.InstallSectionLTest.test_install_simulation_update_failure_fails_without_fallback",
    "test_controller_install_update.InstallSectionLTest.test_install_starts_existing_stopped_container",
    "test_controller_install_update.InstallSectionLTest.test_install_temp_removal_failure_keeps_installation",
    "test_controller_install_update.InstallSectionLTest.test_install_tracked_package_with_absent_container_fails",
    "test_controller_install_update.InstallSectionLTest.test_install_two_deb_files_successively",
    "test_controller_install_update.InstallSectionLTest.test_install_updates_timestamps_and_clears_journal",
    "test_controller_install_update.UpdateSectionMTest.test_update_apt_clean_failure_keeps_update",
    "test_controller_install_update.UpdateSectionMTest.test_update_invalid_app_id_is_rejected",
    "test_controller_install_update.UpdateSectionMTest.test_update_journal_written_before_install_deb",
    "test_controller_install_update.UpdateSectionMTest.test_update_menu_failure_with_intact_package_marks_update_incomplete",
    "test_controller_install_update.UpdateSectionMTest.test_update_missing_source_file_is_rejected",
    "test_controller_install_update.UpdateSectionMTest.test_update_package_absent_after_failure_marks_update_incomplete",
    "test_controller_install_update.UpdateSectionMTest.test_update_plan_has_complete_information",
    "test_controller_install_update.UpdateSectionMTest.test_update_rejects_older_version",
    "test_controller_install_update.UpdateSectionMTest.test_update_rejects_unowned_container",
    "test_controller_install_update.UpdateSectionMTest.test_update_releases_lock_after_failure",
    "test_controller_install_update.UpdateSectionMTest.test_update_repair_dpkg_failure_still_marks_update_incomplete",
    "test_controller_install_update.UpdateSectionMTest.test_update_replaces_paths_and_removes_old_files",
    "test_controller_install_update.UpdateSectionMTest.test_update_simulation_update_failure_keeps_app",
    "test_controller_install_update.UpdateSectionMTest.test_update_starts_stopped_container_before_metadata",
    "test_controller_install_update.UpdateSectionMTest.test_update_success_updates_timestamps_and_cleans_up",
    "test_controller_install_update.UpdateSectionMTest.test_update_unknown_app_with_missing_source_reports_app_not_found",
    "test_controller_install_update.UpdateSectionMTest.test_update_unreadable_package_status_marks_update_incomplete",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_after_ignore_is_refused",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_merges_duplicate_package_entries",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_rebuilds_multiple_apps_as_recovered",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_refuses_orphan_not_in_startup_list",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_rejects_entry_with_invalid_version",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_rejects_entry_without_package",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_rejects_invalid_name_and_tracked_container",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_rejects_missing_and_unlabeled_container",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_adopt_container_requires_desktop_entry",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_delete_orphan_container_already_absent_is_success",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_delete_orphan_container_propagates_host_error",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_delete_orphan_container_rejects_ignored_orphan",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_delete_orphan_container_success_removes_orphan_keeps_state",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_delete_orphan_container_validation_and_confirmation_types",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_ignore_container_does_not_modify_saved_state",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_ignore_container_rejects_invalid_name_and_tracked_container",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_list_orphan_containers_ignores_tracked_and_ignored",
    "test_controller_lifecycle_orphans.OrphanLifecycleTest.test_startup_never_destroys_orphan",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_check_prerequisites_and_list_apps_do_not_take_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_install_cancel_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_install_success_releases_lock_and_never_acquires_twice",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_operations_refuse_when_operation_lock_held",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_readonly_state_refuses_all_mutations_and_preparations",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_remove_all_refusal_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_remove_all_success_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_repair_launcher_invalid_desktop_error_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_repair_launcher_success_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_deb_association_failure_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_deb_association_false_without_prompt",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_deb_association_readonly_state",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_deb_association_rejects_non_boolean_values",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_deb_association_releases_lock_after_success",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_idle_timeout_accepts_bounds_and_clamps_negative",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_idle_timeout_readonly_state",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_set_idle_timeout_rejects_invalid_types",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_uninstall_running_app_error_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_uninstall_success_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_update_cancel_releases_lock",
    "test_controller_lifecycle_lock.SettingsLockReadonlyTest.test_update_success_releases_lock",
    "test_controller_lifecycle.StartupLifecycleTest.test_check_prerequisites_propagates_host_error",
    "test_controller_lifecycle.StartupLifecycleTest.test_list_apps_before_startup_returns_empty",
    "test_controller_lifecycle.StartupLifecycleTest.test_list_orphan_containers_before_startup_returns_empty",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_does_not_list_tracked_container_as_orphan",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_does_not_start_stopped_container_or_modify_state",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_empty_lost_with_unreadable_backup_proposes_adoption",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_ignores_desktop_entry_of_another_application",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_keeps_healthy_app_ok_with_empty_reason",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_malformed_pending_operation_falls_back_to_empty_lost",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_marks_empty_try_exec_or_exec_as_menu_missing",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_marks_entry_with_wrong_container_as_menu_missing",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_marks_entry_with_wrong_version_as_menu_missing",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_migrates_older_schema",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_orphans_keep_stable_sorted_order",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_prioritizes_container_missing_over_menu_missing",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_prioritizes_menu_missing_over_launcher_path_changed",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_purges_tmp_and_stale_refs_and_keeps_active",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_readonly_newer_backup_is_readonly",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_readonly_newer_schema_blocks_writes_and_inspection",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_restored_backup_reports_status_and_is_writable",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_install_half_installed_repairs_then_removes",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_install_keeps_journal_when_file_removal_fails",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_install_keeps_journal_when_repair_fails",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_install_keeps_journal_when_status_unreadable",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_install_with_empty_created_lists_cleans_nothing",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_remove_all_partial_on_container_failure",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_repair_launcher_unreadable_keeps_journal",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_repair_launcher_write_failure_keeps_journal",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_uninstall_folder_failure_keeps_journal",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_uninstall_package_already_absent",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_update_keeps_needs_repair_at_new_version",
    "test_controller_lifecycle.StartupLifecycleTest.test_startup_resume_update_package_absent_marks_update_incomplete",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_deduplicates_multiple_data_folders",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_does_not_modify_state_or_host",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_empty_state",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_find_data_folders_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_includes_labeled_orphans",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_list_containers_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_refuses_secondary_running_app",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_prepare_remove_all_reports_first_running_app_in_order",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_continues_after_desktop_removal_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_continues_after_icon_removal_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_continues_after_untracked_orphan_destroy_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_destroys_each_container_only_once",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_keeps_primary_container_on_destroy_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_lists_all_remaining_data_paths_on_cleanup_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_partial_result_shape",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_readonly_state",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_rejects_non_boolean_confirmation",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_releases_operation_lock_after_failure",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_releases_operation_lock_after_refusal",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_releases_operation_lock_after_success",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_removes_all_icons_and_desktops",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_removes_leftover_managed_desktops_without_apps",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_success_clears_state_and_preserves_settings",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_treats_already_absent_container_as_success",
    "test_controller_uninstall_repair_removeall.RemoveAllSectionPTest.test_remove_all_writes_journal_before_first_destroy",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_invalid_app_id",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_invalid_stable_run_path",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_only_changes_tryexec_exec_and_keeps_icon",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_propagates_read_failure",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_readonly_state",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_rejects_desktop_for_other_container",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_rejects_every_other_reason",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_rejects_ok_app",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_rejects_unmarked_desktop",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_releases_operation_lock_after_failure",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_releases_operation_lock_after_success",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_second_desktop_failure_keeps_journal",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_without_desktop_paths",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_works_with_stopped_container",
    "test_controller_uninstall_repair_removeall.RepairLauncherSectionOTest.test_repair_launcher_writes_journal_before_first_desktop",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_prepare_uninstall_does_not_modify_state_or_delete_anything",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_prepare_uninstall_find_data_folders_failure",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_prepare_uninstall_rejects_success_without_removal_lines",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_prepare_uninstall_reserved_names_and_clean_hints",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_prepare_uninstall_running_app_does_not_start_stopped_container",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_autoremove_failure_is_reported",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_clean_failure_keeps_installation_success",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_continues_after_file_removal_failure",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_deletes_multiple_data_paths",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_destroy_failure_keeps_partial_journal",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_destroys_empty_secondary_container",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_keeps_only_failed_path_with_multiple_data_paths",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_keeps_secondary_container_with_other_app",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_package_already_absent",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_primary_arms_timer_when_no_app_remains",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_primary_does_not_destroy_and_keeps_other_app",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_refuses_path_outside_xdg_without_deleting",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_releases_operation_lock_after_failure",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_releases_operation_lock_after_success",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_removes_all_desktops_and_icons",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_starts_stopped_container",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_success_clears_pending_operation",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_unknown_app",
    "test_controller_uninstall_repair_removeall.UninstallSectionNTest.test_uninstall_app_writes_journal_before_uninstall_package",
})


def _raised_by_controller(tb):
    """Retourne vrai si la dernière frame de l'erreur vient du contrôleur."""
    frames = traceback.extract_tb(tb)
    return bool(frames) and os.path.realpath(frames[-1].filename) == CONTROLLER_PATH


def _raised_in_test_body(test, tb):
    """Retourne vrai si l'erreur traverse le corps de la méthode de test."""
    method_name = getattr(test, "_testMethodName", None)
    if not method_name:
        return False
    return any(frame.name == method_name for frame in traceback.extract_tb(tb))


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
            and _raised_in_test_body(test, err[2])
        )

    def addError(self, test, err):
        if self._is_expected_stub(test, err):
            self.expected_stubs.add(test.id())
            return
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None and self._is_expected_stub(test, err):
            self.expected_stubs.add(test.id())
            return
        super().addSubTest(test, subtest, err)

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
    skipped = list(result.skipped)
    expected_failures = list(result.expectedFailures)
    print(
        "Stubs attendus (NotImplementedError) : %d/%d"
        % (len(result.expected_stubs), len(EXPECTED_STUB_TESTS))
    )
    if missing:
        print("Stubs attendus absents : %s" % ", ".join(missing))
    if unexpected:
        print("Stubs inattendus : %s" % ", ".join(unexpected))
    if skipped:
        print(
            "Tests sautés refusés : %s"
            % ", ".join(test.id() for test, _reason in skipped)
        )
    if expected_failures:
        print(
            "Échecs attendus refusés : %s"
            % ", ".join(test.id() for test, _error in expected_failures)
        )
    success = (
        result.wasSuccessful()
        and not missing
        and not unexpected
        and not skipped
        and not expected_failures
    )
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
