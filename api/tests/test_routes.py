"""Every API route must be listed here with the tests that cover it, so a new route cannot ship untested."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path

from fact.api.app import create_app
from fact.core.settings import Settings
from route_tests_projects import PROJECT_ROUTES
from route_tests_runs import RUN_ROUTES
from route_tests_tasks import TASK_ROUTES

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
TESTED_ROUTES: dict[tuple[str, str], list[str | None]] = {
    **PROJECT_ROUTES,
    **RUN_ROUTES,
    **TASK_ROUTES,
    ("/health", "GET"): ["test_app.test_health_is_up_and_not_logged"],
    ("/api/v1/runner/runs/{run_id}/run-token", "POST"): [
        "test_run_scoped_routes.test_the_worker_gets_a_run_token_only_for_its_projects_run_of_that_workflow"
    ],
    ("/api/v1/auth/local/codes", "POST"): ["test_auth.test_the_sign_in_code_works_once_then_the_cookie_signs_in"],
    ("/auth/local", "GET"): [
        "test_auth.test_the_sign_in_code_works_once_then_the_cookie_signs_in",
        "test_auth.test_an_expired_sign_in_code_is_refused",
    ],
    ("/api/v1/auth/session", "POST"): [
        "test_auth_supabase.test_a_valid_jwt_gets_the_session_cookie_that_signs_later_calls_in_as_its_user",
        "test_auth_supabase.test_a_jwt_that_is_not_valid_for_the_project_is_refused",
    ],
    ("/api/v1/auth/session", "GET"): [
        "test_auth_supabase.test_a_valid_jwt_gets_the_session_cookie_that_signs_later_calls_in_as_its_user"
    ],
    ("/api/v1/auth/logout", "POST"): ["test_auth_supabase.test_logout_clears_the_cookie"],
    ("/api/v1/invitations", "POST"): [
        "test_invitations.test_an_invitation_creates_a_confirmed_account_and_emails_the_login_page_without_a_token",
        "test_invitations.test_inviting_an_address_that_has_an_account_sends_the_email_again",
        "test_invitations.test_a_refusal_names_the_service_and_inviting_again_completes_the_invitation",
        "test_invitations.test_without_the_keys_inviting_is_not_set_up",
    ],
    ("/api/v1/stream", "GET"): ["test_stream.test_each_change_is_one_event"],
    ("/api/v1/github/webhook", "POST"): [
        "test_github_webhook.test_a_bad_signature_is_refused_and_a_repeated_delivery_does_nothing",
        "test_github_webhook.test_labelling_an_issue_ready_mirrors_it_and_starts_it_without_a_sync_pass",
        "test_github_webhook.test_a_sub_issues_delivery_updates_both_issues_relations",
        "test_github_webhook.test_a_review_wakes_the_open_run_whose_change_set_holds_the_pr",
        "test_github_webhook.test_a_redelivery_of_a_delivery_whose_handling_failed_is_handled",
    ],
    ("/api/v1/stream/events", "POST"): ["test_stream.test_a_write_from_another_process_is_forwarded_to_the_stream"],
    ("/api/v1/search", "GET"): [
        "test_search.test_ranks_number_and_key_first_then_title_prefix_then_open_before_closed",
        "test_search.test_finds_runs_by_id_task_key_or_task_title",
        "test_search.test_finds_projects_by_name_and_nothing_without_text",
    ],
    ("/api/v1/scheduler/run-next", "POST"): [
        "test_start_next.test_off_starts_nothing_and_run_next_starts_exactly_one",
        "test_scheduler_switch.test_prod_has_no_switch_but_run_next",
    ],
    ("/api/v1/scheduler/preview", "GET"): [
        "test_scheduler.test_preview_order_reasons_and_runners",
        "test_scheduler.test_the_failure_cap_holds_the_issue_by_its_label",
        "test_start_next_issues.test_status_answers_from_the_mirror_without_calling_github",
    ],
    ("/api/v1/scheduler/active", "GET"): ["test_scheduler.test_active_runs"],
    ("/api/v1/admin/halt", "GET"): [
        "test_factory_halt.test_the_halt_is_stored_with_who_and_why_and_a_second_halt_keeps_it"
    ],
    ("/api/v1/admin/halt", "PUT"): [
        "test_factory_halt.test_the_halt_is_stored_with_who_and_why_and_a_second_halt_keeps_it",
        "test_factory_halt.test_halted_every_start_is_refused_naming_the_halt",
    ],
    ("/api/v1/admin/halt", "DELETE"): [
        "test_factory_halt.test_halted_start_next_starts_no_task_and_grants_no_slot_until_released",
        "test_factory_halt.test_a_fire_while_halted_is_recorded_and_starts_after_release",
    ],
    ("/api/v1/admin/runs/stop", "POST"): ["test_stop_all.test_stop_all_stops_every_open_run_with_the_reason"],
    ("/api/v1/scheduler", "GET"): [
        "test_scheduler_switch.test_off_survives_an_api_restart",
        "test_scheduler_switch.test_prod_has_no_switch_but_run_next",
    ],
    ("/api/v1/scheduler/on", "POST"): [
        "test_start_next_issues.test_a_run_end_at_the_failure_cap_holds_the_issue_and_removing_the_label_releases_it"
    ],
    ("/api/v1/scheduler/off", "POST"): [
        "test_scheduler_switch.test_off_survives_an_api_restart",
        "test_start_next.test_off_starts_nothing_and_run_next_starts_exactly_one",
    ],
    ("/api/v1/notifications", "POST"): [
        "test_notifications.test_same_dedupe_key_is_one_notification",
        "test_notifications.test_notification_errors",
    ],
    ("/api/v1/notifications", "GET"): [
        "test_notifications.test_same_dedupe_key_is_one_notification",
        "test_notifications.test_unread_filter_newest_first_and_mark_read",
        "test_notifications.test_the_inbox_is_one_list_filtered_by_scope_and_counted",
    ],
    ("/api/v1/notifications/{notification_id}", "GET"): [
        "test_notifications.test_unread_filter_newest_first_and_mark_read",
        "test_notifications.test_notification_errors",
    ],
    ("/api/v1/projects/{project}/notifications", "GET"): [
        "test_public_projects.test_a_public_project_s_inbox_reads_as_a_member_s_and_a_private_one_is_not_found",
        "test_access_listing.test_a_viewer_reads_a_project_s_inbox_but_answers_and_marks_nothing",
    ],
    ("/api/v1/projects/{project}/notifications/{notification_id}", "GET"): [
        "test_public_projects.test_a_public_project_s_inbox_reads_as_a_member_s_and_a_private_one_is_not_found"
    ],
    ("/api/v1/refusals/resolve", "POST"): [
        "test_refusal_notifications.test_the_control_worker_resolves_a_projects_refusals_and_only_refusals",
        "test_refusal_notifications.test_a_factory_problem_sent_again_after_it_was_resolved_is_back_in_the_inbox",
    ],
    ("/api/v1/notifications/{notification_id}/read", "POST"): [
        "test_notifications.test_unread_filter_newest_first_and_mark_read",
        "test_notifications.test_notification_errors",
    ],
    ("/api/v1/runner/projects/{project}/secrets", "GET"): [
        "test_runner_secrets.test_a_runner_reads_the_secret_names_its_pools_project_needs",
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
        "test_runner_routes.test_a_runner_records_its_projects_versions_and_resolves_their_refusals_never_the_factorys",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/projects/{project}/base-token", "POST"): [
        "test_runner_bases.test_a_base_of_the_homes_own_account_gets_a_read_token_narrowed_to_it",
        "test_runner_bases.test_a_base_of_another_account_or_out_of_the_apps_reach_is_refused",
        "test_runner_bases.test_a_runner_of_another_projects_pool_gets_nothing",
    ],
    ("/api/v1/runner/projects/{project}/route-holds/release", "POST"): [
        "test_start_next_routing.test_a_new_config_version_made_current_releases_the_routing_hold",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/refusals/resolve", "POST"): [
        "test_runner_routes.test_a_runner_records_its_projects_versions_and_resolves_their_refusals_never_the_factorys",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runner/notifications/resolve", "POST"): [
        "test_refusal_notifications.test_a_runner_refuses_and_resolves_with_no_project_only_its_own_machine",
    ],
    ("/api/v1/runner/temporal-token", "POST"): [
        "test_temporal_tokens.test_a_pool_token_gets_a_worker_jwt_the_jwks_verifies",
        "test_temporal_tokens.test_without_a_key_no_jwt_is_issued",
    ],
    ("/api/v1/temporal/jwks", "GET"): [
        "test_temporal_tokens.test_a_pool_token_gets_a_worker_jwt_the_jwks_verifies",
        "test_temporal_tokens.test_without_a_key_no_jwt_is_issued",
    ],
    ("/api/v1/account/api-tokens", "GET"): [
        "test_api_tokens.test_a_token_is_shown_once_acts_as_its_person_and_is_refused_once_revoked",
        "test_api_tokens.test_admin_is_offered_and_made_only_for_a_person_with_an_admin_right",
    ],
    ("/api/v1/account/api-tokens", "POST"): [
        "test_api_tokens.test_a_token_is_shown_once_acts_as_its_person_and_is_refused_once_revoked",
        "test_api_tokens.test_admin_is_offered_and_made_only_for_a_person_with_an_admin_right",
    ],
    ("/api/v1/account/api-tokens/{api_token_id}", "DELETE"): [
        "test_api_tokens.test_a_token_is_shown_once_acts_as_its_person_and_is_refused_once_revoked",
        "test_api_tokens.test_a_person_revokes_only_their_own_tokens",
    ],
    ("/api/v1/pools", "GET"): [
        "test_pool_tokens.test_a_token_is_shown_once_and_only_its_hash_is_stored",
        "test_pool_pauses.test_a_pause_of_another_pool_of_the_project_leaves_the_pool_available",
    ],
    ("/api/v1/pools/{project}", "GET"): [
        "test_pool_tokens.test_a_token_is_shown_once_and_only_its_hash_is_stored",
        "test_pool_tokens.test_the_pools_read_shows_each_runner_from_its_heartbeat_and_a_token_never_used_as_waiting",
    ],
    ("/api/v1/pools/{project}/{pool}/pause", "PUT"): [
        "test_pool_pauses.test_a_runner_of_the_pool_pauses_it_and_only_ever_moves_the_end_later",
        "test_pool_pauses.test_a_project_admin_pauses_its_pool_with_no_end_and_resumes_it_a_member_cannot",
        "test_pool_pauses.test_a_runner_only_moves_its_timed_pause_later_and_never_shortens_a_persons",
    ],
    ("/api/v1/pools/{project}/{pool}/pause", "DELETE"): [
        "test_pool_pauses.test_a_project_admin_pauses_its_pool_with_no_end_and_resumes_it_a_member_cannot",
        "test_pool_pauses.test_a_runner_only_moves_its_timed_pause_later_and_never_shortens_a_persons",
    ],
    ("/api/v1/pools/{project}/{pool}/tokens", "POST"): [
        "test_pool_tokens.test_a_token_is_shown_once_and_only_its_hash_is_stored",
    ],
    ("/api/v1/pools/{project}/{pool}/tokens/{token_id}", "PATCH"): [
        "test_pool_tokens.test_a_renamed_token_keeps_working",
    ],
    ("/api/v1/pools/{project}/{pool}/tokens/{token_id}", "DELETE"): [
        "test_pool_tokens.test_a_used_token_records_when_and_a_revoked_one_is_refused",
    ],
    ("/api/v1/upgrade/breaking", "POST"): [
        "test_breaking_upgrade.test_every_run_stops_nothing_starts_and_the_tasks_start_again_once_the_new_version_is_served"
    ],
    ("/api/v1/upgrade/breaking", "GET"): [
        "test_breaking_upgrade.test_every_run_stops_nothing_starts_and_the_tasks_start_again_once_the_new_version_is_served"
    ],
    ("/api/v1/upgrade/breaking", "DELETE"): [
        "test_breaking_upgrade.test_a_withdrawn_upgrade_starts_the_tasks_again_on_the_version_still_running"
    ],
    ("/api/v1/upgrade/breaking/served", "POST"): [
        "test_breaking_upgrade.test_every_run_stops_nothing_starts_and_the_tasks_start_again_once_the_new_version_is_served"
    ],
    ("/api/v1/version", "GET"): [
        "test_version.test_version_names_the_apis_and_every_version_with_open_runs_oldest_first"
    ],
    ("/api/v1/versions", "GET"): [
        "test_versions.test_versions_lists_generations_workers_drainage_open_runs_and_stray_pins",
        "test_versions.test_versions_with_nothing_pinned",
    ],
}


def iter_route_keys() -> Iterator[tuple[str, str]]:
    """Yield `(path, method)` for every API route. HEAD and OPTIONS are implicit and skipped."""
    for route in create_app(Settings()).routes:
        # FastAPI wraps included routers lazily, so `app.routes` has no flat APIRoute objects.
        # Only routers we include count: the built-in /docs and /openapi.json routes are skipped.
        contexts = route.effective_route_contexts() if hasattr(route, "effective_route_contexts") else []
        for ctx in contexts:
            for method in sorted(ctx.methods or ()):
                if method not in {"HEAD", "OPTIONS"}:
                    yield ctx.path, method


def _load_test_module(name: str) -> object:
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_all_routes_have_tests() -> None:
    app_keys = set(iter_route_keys())
    assert app_keys, "no routes found: FastAPI may have changed how included routers are exposed"
    listed = set(TESTED_ROUTES)
    assert app_keys - listed == set(), f"Routes missing from TESTED_ROUTES: {sorted(app_keys - listed)}"
    assert listed - app_keys == set(), f"TESTED_ROUTES lists routes not in the app: {sorted(listed - app_keys)}"


def test_listed_tests_exist() -> None:
    for (path, method), tests in TESTED_ROUTES.items():
        assert tests, f"{method} {path} needs at least one test, or [None] to mark it untested"
        for name in filter(None, tests):
            module_name, func_name = name.rsplit(".", 1)
            func = getattr(_load_test_module(module_name), func_name, None)
            assert callable(func), f"{name} (for {method} {path}) is not a callable"
            assert func_name.startswith("test_"), f"{name} (for {method} {path}) is not named test_*"
