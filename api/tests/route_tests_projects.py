"""The projects' routes (registering, settings, onboarding, repositories, insights) and the tests that cover them, for `test_routes.py`."""

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
PROJECT_ROUTES: dict[tuple[str, str], list[str | None]] = {
    ("/api/v1/projects", "GET"): ["test_app.test_projects_lists_fact_with_repository"],
    ("/api/v1/project-activity", "GET"): ["test_project_activity.test_activity_counts_each_project"],
    ("/api/v1/projects", "POST"): [
        "test_project_onboarding.test_a_new_project_is_onboarding_with_a_run_of_the_factory_projects_task",
        "test_project_onboarding.test_a_start_that_fails_keeps_the_project_and_restart_starts_it",
        "test_projects.test_creating_a_project_whose_home_the_app_cannot_reach_registers_nothing",
    ],
    ("/api/v1/projects/{project}", "GET"): [
        "test_projects.test_a_project_without_a_checkout_reads_its_settings_from_github"
    ],
    ("/api/v1/projects/{project}", "DELETE"): [
        "test_project_delete.test_a_delete_removes_the_projects_rows_and_files_and_no_others",
        "test_project_delete.test_a_delete_is_refused_for_a_wrong_name_an_unknown_project_an_open_run_and_factory",
        "test_projects.test_a_deleted_project_can_be_created_again_with_no_history",
    ],
    ("/api/v1/projects/{project}/problems", "GET"): [
        "test_project_problems.test_several_problems_list_the_most_severe_first_and_each_is_in_the_inbox",
        "test_project_problems.test_one_runner_of_two_with_docker_down_is_a_warning_and_both_an_error",
    ],
    ("/api/v1/projects/{project}/budget/lift", "POST"): [
        "test_budgets.test_a_project_at_its_limit_starts_nothing_and_holds_its_runs_while_another_project_goes_on",
    ],
    ("/api/v1/projects/{project}/pause", "POST"): [
        "test_start_next.test_a_paused_project_starts_nothing_until_resumed",
        "test_scheduler.test_a_paused_projects_tasks_are_held_paused_until_it_is_resumed",
        "test_run_start_scheduled.test_scheduled_start_refused_while_its_project_is_paused",
    ],
    ("/api/v1/projects/{project}/resume", "POST"): [
        "test_start_next.test_a_paused_project_starts_nothing_until_resumed",
        "test_scheduler.test_a_paused_projects_tasks_are_held_paused_until_it_is_resumed",
    ],
    ("/api/v1/projects/{project}/workflows", "GET"): [
        "test_project_settings.test_workflow_files_are_read_from_the_home_on_github",
        "test_project_settings.test_an_invalid_workflow_file_is_said_not_raised",
    ],
    ("/api/v1/projects/{project}/github/check", "POST"): [
        "test_project_settings.test_the_access_check_reports_each_repository_never_the_token",
    ],
    ("/api/v1/projects/{project}/labels/sync", "POST"): [
        "test_project_settings.test_labels_are_synced_on_the_task_repository",
        "test_project_settings.test_a_project_without_a_task_source_has_no_labels_to_sync",
    ],
    ("/api/v1/projects/{project}/repository-setup", "GET"): [
        "test_repository_setup.test_every_repository_gets_every_check_and_github_is_only_read",
        "test_repository_setup.test_without_the_app_every_check_it_reads_is_unknown_and_the_answer_is_200",
    ],
    ("/api/v1/projects/{project}/visibility", "PUT"): [
        "test_project_visibility.test_a_project_is_public_only_while_every_repository_is",
        "test_project_visibility.test_making_a_project_private_always_succeeds",
        "test_project_visibility.test_the_internal_project_is_never_public",
    ],
    ("/api/v1/github/repositories", "GET"): [
        "test_onboarding.test_reachable_repositories_say_which_are_homes_already",
        "test_onboarding.test_reachable_repositories_say_when_the_app_is_not_configured",
    ],
    ("/api/v1/github/repositories/{owner}/{name}/config", "GET"): [
        "test_onboarding.test_a_repository_says_whether_its_default_branch_has_a_project_yaml",
        "test_onboarding.test_a_person_who_does_not_admin_the_repository_is_not_told",
    ],
    ("/api/v1/projects/{project}/onboarding/restart", "POST"): [
        "test_onboarding_choices.test_the_choices_are_stored_on_the_task_and_every_run_of_it_takes_them",
        "test_onboarding_choices.test_the_registrant_answers_the_onboarding_gate_and_stops_the_run",
    ],
    ("/api/v1/projects/{project}/onboarding", "GET"): [
        "test_project_onboarding.test_a_new_project_is_onboarding_with_a_run_of_the_factory_projects_task",
        "test_project_onboarding.test_abandon_stops_the_run_closes_its_pr_and_task_and_frees_the_name",
    ],
    ("/api/v1/projects/{project}/activate", "POST"): [
        "test_project_onboarding.test_nothing_reads_an_onboarding_project_until_it_is_activated",
        "test_projects.test_an_onboarded_project_runs_tasks_without_fact_yaml",
    ],
    ("/api/v1/projects/{project}/route-holds/release", "POST"): [
        "test_start_next_routing.test_a_new_config_version_made_current_releases_the_routing_hold",
        "test_benchmark_fills.test_a_config_version_made_current_fills_its_point_to_repetitions_and_never_runs_a_full_one_again",
    ],
    ("/api/v1/projects/{project}/benchmarks", "POST"): [
        "test_benchmark_tasks.test_adding_a_benchmark_task_copies_the_task_and_never_reads_it_again",
        "test_benchmark_tasks.test_a_benchmark_task_written_by_hand_names_every_base_and_deletes_keeping_its_history",
    ],
    ("/api/v1/projects/{project}/benchmarks", "GET"): [
        "test_benchmark_tasks.test_adding_a_benchmark_task_copies_the_task_and_never_reads_it_again",
    ],
    ("/api/v1/projects/{project}/benchmarks/points", "GET"): [
        "test_benchmark_tasks.test_points_report_medians_of_cost_machine_time_and_each_score_and_the_runtime_versions_seen",
    ],
    ("/api/v1/projects/{project}/benchmarks/run", "POST"): [
        "test_benchmark_fills.test_a_config_version_made_current_fills_its_point_to_repetitions_and_never_runs_a_full_one_again",
    ],
    ("/api/v1/projects/{project}/benchmarks/compare", "POST"): [
        "test_benchmark_fills.test_compare_records_one_point_per_variant_with_the_variant_forced",
    ],
    ("/api/v1/projects/{project}/benchmarks/tasks/{key:path}", "GET"): [
        "test_benchmark_tasks.test_adding_a_benchmark_task_copies_the_task_and_never_reads_it_again",
    ],
    ("/api/v1/projects/{project}/benchmarks/tasks/{key:path}", "DELETE"): [
        "test_benchmark_tasks.test_a_benchmark_task_written_by_hand_names_every_base_and_deletes_keeping_its_history",
    ],
    ("/api/v1/projects/{project}/benchmarks/tasks/{key:path}/points", "GET"): [
        "test_benchmark_tasks.test_points_report_medians_of_cost_machine_time_and_each_score_and_the_runtime_versions_seen",
    ],
    ("/api/v1/projects/{project}/repositories", "PUT"): [
        "test_repository_confirmations.test_a_config_change_adding_a_repository_leaves_it_waiting_and_one_adding_none_changes_nothing",
        "test_start_next_scoring.test_a_versions_scorers_reported_with_its_repositories_are_kept_with_their_tasks",
    ],
    ("/api/v1/projects/{project}/repository-confirmations", "GET"): [
        "test_repository_confirmations.test_only_a_project_admin_who_is_admin_on_the_repository_confirms_it",
    ],
    ("/api/v1/projects/{project}/repositories/{owner}/{name}/confirm", "POST"): [
        "test_repository_confirmations.test_only_a_project_admin_who_is_admin_on_the_repository_confirms_it",
    ],
    ("/api/v1/projects/{project}/abandon", "POST"): [
        "test_project_onboarding.test_abandon_stops_the_run_closes_its_pr_and_task_and_frees_the_name",
    ],
    ("/api/v1/insights", "GET"): ["test_insights.test_insights_across_projects_count_every_projects_runs"],
    ("/api/v1/projects/{project}/insights", "GET"): [
        "test_insights.test_project_insights_count_each_number",
        "test_insight_scope.test_an_empty_window_has_no_shares_and_every_day",
        "test_insight_scope.test_unknown_project_and_bad_window_are_refused",
    ],
    ("/api/v1/projects/{project}/workflows/{workflow_type}/insights", "GET"): [
        "test_insights.test_workflow_insights_count_its_runs_and_give_the_latest_manifest",
        "test_insight_workflow.test_versions_are_stage_graph_shapes_numbered_over_the_whole_history",
        "test_insight_workflow.test_a_version_filters_headline_stages_and_manifest_but_not_the_days",
        "test_insight_workflow.test_an_unknown_version_is_not_found",
        "test_insight_scope.test_unknown_project_and_bad_window_are_refused",
    ],
}
