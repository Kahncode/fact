"""The routes a runner calls with its pool token (`/api/v1/runner/...`) and the tests that cover them, for `test_routes.py`."""

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
RUNNER_ROUTES: dict[tuple[str, str], list[str | None]] = {
    ("/api/v1/runner/runs/{run_id}/run-token", "POST"): [
        "test_run_scoped_routes.test_the_worker_gets_a_run_token_only_for_its_projects_run_of_that_workflow"
    ],
    ("/api/v1/runner/heartbeat", "DELETE"): [
        "test_runner_capacity.test_a_runner_that_says_it_stopped_is_gone_at_once_and_back_at_its_next_heartbeat",
    ],
    ("/api/v1/runner/token", "DELETE"): [
        "test_pool_tokens.test_a_runner_revokes_the_token_it_calls_with_and_nothing_else",
    ],
    ("/api/v1/runner/ended-runs", "POST"): [
        "test_runner_ended_runs.test_a_runner_learns_of_its_own_pools_ended_runs_only",
    ],
    ("/api/v1/runner/versions-in-use", "POST"): [
        "test_runner_versions.test_a_runner_learns_which_of_its_projects_versions_need_a_worker",
        "test_runner_versions.test_while_temporal_cannot_tell_the_runner_is_told_so",
    ],
    ("/api/v1/runner/heartbeat", "PUT"): [
        "test_pool_tokens.test_a_tokens_first_heartbeat_binds_it_to_its_machine_and_another_machine_is_refused",
        "test_pool_tokens.test_the_pools_read_shows_each_runner_from_its_heartbeat_and_a_token_never_used_as_waiting",
        "test_runner_capacity.test_a_runner_unseen_for_two_minutes_is_gone_and_its_return_fills_the_pool",
        "test_runner_capacity.test_a_heartbeat_that_keeps_free_slots_wakes_nothing",
    ],
    ("/api/v1/runner/runs/{run_id}/github-job/find", "POST"): [
        "test_runner_github_jobs.test_a_projects_run_dispatches_finds_records_and_cancels_its_job_with_its_own_token",
        "test_runner_github_jobs.test_another_runs_job_another_workflow_or_repository_and_an_ended_runs_dispatch_are_refused",
    ],
    ("/api/v1/runner/runs/{run_id}/github-job/dispatch", "POST"): [
        "test_runner_github_jobs.test_a_projects_run_dispatches_finds_records_and_cancels_its_job_with_its_own_token",
        "test_runner_github_jobs.test_another_runs_job_another_workflow_or_repository_and_an_ended_runs_dispatch_are_refused",
    ],
    ("/api/v1/runner/runs/{run_id}/github-job/cancel", "POST"): [
        "test_runner_github_jobs.test_a_projects_run_dispatches_finds_records_and_cancels_its_job_with_its_own_token",
        "test_runner_github_jobs.test_another_runs_job_another_workflow_or_repository_and_an_ended_runs_dispatch_are_refused",
    ],
    ("/api/v1/runner/runs/{run_id}/chat-token", "POST"): [
        "test_chat_tokens.test_the_route_refuses_who_does_not_serve_the_run_and_who_did_not_write",
        "test_chat_tokens.test_it_reads_the_chats_project_whole_and_another_only_once_its_person_allows_it",
    ],
    ("/api/v1/runner/runs/{run_id}/github-token", "POST"): [
        "test_runner_github.test_a_runner_of_the_runs_pool_gets_a_read_or_a_push_token",
        "test_runner_github.test_refused_for_another_pools_run_an_ended_run_and_another_repository",
        "test_runner_github.test_without_the_app_the_api_says_so",
    ],
    ("/api/v1/runner/runs/{run_id}/status", "GET"): [
        "test_github_jobs.test_the_dispatched_job_gets_its_runs_credentials_which_reach_that_run_alone",
    ],
    ("/api/v1/runner/github-job/credentials", "POST"): [
        "test_github_jobs.test_the_dispatched_job_gets_its_runs_credentials_which_reach_that_run_alone",
        "test_github_jobs.test_a_token_of_another_job_is_refused",
        "test_github_jobs.test_the_job_of_an_ended_run_is_refused",
    ],
    ("/api/v1/runner/github-identity", "GET"): [
        "test_runner_github.test_a_runner_of_the_runs_pool_gets_a_read_or_a_push_token",
    ],
    ("/api/v1/runner/projects", "GET"): [
        "test_runner_routes.test_a_runner_lists_its_pools_projects_and_active_runs_and_notifies_a_refusal_once",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/active-runs", "GET"): [
        "test_runner_routes.test_a_runner_lists_its_pools_projects_and_active_runs_and_notifies_a_refusal_once",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/notifications", "POST"): [
        "test_runner_routes.test_a_runner_lists_its_pools_projects_and_active_runs_and_notifies_a_refusal_once",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/projects/{project}/repositories", "PUT"): [
        "test_repository_confirmations.test_a_config_change_adding_a_repository_leaves_it_waiting_and_one_adding_none_changes_nothing",
        "test_start_next_scoring.test_a_versions_scorers_reported_with_its_repositories_are_kept_with_their_tasks",
        "test_runner_routes.test_a_runner_records_its_projects_versions_and_resolves_their_refusals_never_anothers",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/projects/{project}/version-needs", "PUT"): [
        "test_start_next_harnesses.test_a_slot_asked_back_goes_to_a_pool_with_the_harnesses_of_the_runs_own_version",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/projects/{project}/base-token", "POST"): [
        "test_runner_bases.test_the_home_or_a_base_of_its_own_account_gets_a_read_token_narrowed_to_it",
        "test_runner_bases.test_a_base_of_another_account_or_out_of_the_apps_reach_is_refused",
        "test_runner_bases.test_a_runner_of_another_projects_pool_gets_nothing",
    ],
    ("/api/v1/runner/projects/{project}/route-holds/release", "POST"): [
        "test_start_next_routing.test_a_new_config_version_made_current_releases_the_routing_hold",
        "test_benchmark_fills.test_a_config_version_made_current_fills_its_point_to_repetitions_and_never_runs_a_full_one_again",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/refusals/resolve", "POST"): [
        "test_refusal_notifications.test_a_runner_resolves_its_projects_refusals_and_only_refusals",
        "test_runner_routes.test_a_runner_records_its_projects_versions_and_resolves_their_refusals_never_anothers",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/notifications/resolve", "POST"): [
        "test_refusal_notifications.test_a_runner_refuses_and_resolves_with_no_project_only_its_own_machine",
    ],
    ("/api/v1/runner/upgrade/served", "POST"): [
        "test_upgrade_runs.test_a_run_past_the_drain_limit_stops_and_its_task_starts_again_once_with_two_runners",
        "test_breaking_upgrade.test_every_run_stops_nothing_starts_and_the_tasks_start_again_once_the_new_version_is_served",
    ],
    ("/api/v1/runner/temporal-token", "POST"): [
        "test_temporal_tokens.test_a_pool_token_gets_a_worker_jwt_the_jwks_verifies",
        "test_temporal_tokens.test_without_a_key_no_jwt_is_issued",
    ],
}
