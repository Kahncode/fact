"""Every API route must be listed here with the tests that cover it, so a new route cannot ship untested."""

import importlib.util
from collections.abc import Iterator
from pathlib import Path

from fact.api.app import create_app
from fact.core.settings import Settings

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
TESTED_ROUTES: dict[tuple[str, str], list[str | None]] = {
    ("/health", "GET"): ["test_app.test_health_is_up_and_not_logged"],
    ("/api/v1/runner/runs/{run_id}/run-token", "POST"): [
        "test_run_scoped_routes.test_the_worker_gets_a_run_token_only_for_its_projects_run_of_that_workflow"
    ],
    ("/api/v1/runner/runs/{run_id}", "GET"): [
        "test_run_scoped_routes.test_the_bookkeeping_after_the_end_gets_through_within_the_grace"
    ],
    ("/api/v1/projects/{project}/open-tasks", "GET"): [
        "test_open_tasks.test_it_lists_the_open_ideas_planned_and_ready_tasks_newest_first"
    ],
    ("/api/v1/runs/{run_id}/session/messages", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/apply", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/output", "PUT"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/commit", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/pause", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/finish", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session", "GET"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state",
        "test_interactive.test_a_run_not_in_an_interactive_step_has_no_session",
    ],
    ("/api/v1/runs/{run_id}/messages/{key}", "PUT"): [
        "test_interactive.test_messages_join_the_tasks_conversation_once_across_its_runs"
    ],
    ("/api/v1/runs/{run_id}/conversation", "GET"): [
        "test_interactive.test_messages_join_the_tasks_conversation_once_across_its_runs"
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
        "test_project_settings.test_a_project_is_public_only_while_every_repository_is",
        "test_project_settings.test_making_a_project_private_always_succeeds",
        "test_project_settings.test_the_internal_project_is_never_public",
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
    ],
    ("/api/v1/projects/{project}/repositories", "PUT"): [
        "test_repository_confirmations.test_a_config_change_adding_a_repository_leaves_it_waiting_and_one_adding_none_changes_nothing",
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
    ("/api/v1/stream", "GET"): ["test_stream.test_each_change_is_one_event"],
    ("/api/v1/github/webhook", "POST"): [
        "test_github_webhook.test_a_bad_signature_is_refused_and_a_repeated_delivery_does_nothing",
        "test_github_webhook.test_labelling_an_issue_ready_mirrors_it_and_starts_it_without_a_sync_pass",
        "test_github_webhook.test_a_sub_issues_delivery_updates_both_issues_relations",
        "test_github_webhook.test_a_review_wakes_the_open_run_whose_change_set_holds_the_pr",
        "test_github_webhook.test_a_redelivery_of_a_delivery_whose_handling_failed_is_handled",
    ],
    ("/api/v1/stream/events", "POST"): ["test_stream.test_a_write_from_another_process_is_forwarded_to_the_stream"],
    ("/api/v1/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream", "GET"): [
        "test_public_projects.test_an_anonymous_output_read_is_the_stored_bytes_as_a_member_s",
    ],
    ("/api/v1/projects/{project}/runs", "GET"): [
        "test_run_list.test_a_project_s_runs_are_its_own_with_the_same_filters"
    ],
    ("/api/v1/steps/{step_id}/output/{name}/stream", "GET"): [
        "test_stream.test_output_replays_from_offset_follows_uploads_and_ends_with_the_step",
        "test_stream.test_output_of_an_unknown_step_is_404",
    ],
    ("/api/v1/search", "GET"): [
        "test_search.test_ranks_number_and_key_first_then_title_prefix_then_open_before_closed",
        "test_search.test_finds_runs_by_id_task_key_or_task_title",
        "test_search.test_finds_projects_by_name_and_nothing_without_text",
    ],
    ("/api/v1/run-records", "POST"): ["test_runs.test_create_and_get_run", "test_runs.test_create_run_errors"],
    ("/api/v1/runs", "GET"): [
        "test_run_list.test_each_filter_narrows_the_list",
        "test_run_list.test_active_runs_come_first_then_the_newest",
        "test_run_list.test_paging_walks_every_run_once_in_order",
        "test_run_list.test_a_row_shows_its_task_title_current_stage_and_how_its_prs_merged",
    ],
    ("/api/v1/runs/{run_id}/outputs/{key}", "PUT"): [
        "test_run_outputs.test_an_output_is_recorded_again_as_it_changes_and_shown_with_its_run",
        "test_run_outputs.test_an_output_of_an_unknown_run_or_output_type_is_refused",
    ],
    ("/api/v1/runs/{run_id}/github-dispatch", "PUT"): [
        "test_github_jobs.test_a_recorded_dispatch_lets_its_job_in_and_is_recorded_once"
    ],
    ("/api/v1/runs/{run_id}/outputs/{key}", "GET"): [
        "test_run_outputs.test_an_output_is_recorded_again_as_it_changes_and_shown_with_its_run"
    ],
    ("/api/v1/runs/{run_id}/outputs", "GET"): [
        "test_run_outputs.test_an_output_is_recorded_again_as_it_changes_and_shown_with_its_run"
    ],
    ("/api/v1/runs", "POST"): [
        "test_run_start.test_refuses_unfinished_dependencies",
        "test_run_start.test_unknown_task_and_project",
        "test_run_start.test_temporal_down_is_503",
        "test_run_start.test_start_runs_the_project_workflow",
        "test_run_start.test_start_refused_by_temporal_keeps_the_number",
        "test_run_start.test_id_taken_in_temporal_moves_to_the_next",
        "test_run_start_scheduled.test_scheduler_start_refused_once_the_task_has_a_run",
        "test_run_start_scheduled.test_scheduled_start_refused_only_when_its_pool_is_full",
    ],
    ("/api/v1/tasks/{key:path}/hydrate", "POST"): [
        "test_task_hydrate.test_hydrate_mirrors_the_task_and_drops_it_once_deleted",
        "test_task_hydrate.test_a_label_report_status_adds_is_in_the_mirror_when_it_returns",
        "test_start_next_issues.test_a_run_end_at_the_failure_cap_holds_the_issue_and_removing_the_label_releases_it",
    ],
    ("/api/v1/tasks/{key:path}/fire", "POST"): [
        "test_schedule_firing.test_a_fire_marks_the_task_due_and_a_second_one_coalesces",
        "test_schedule_firing.test_firing_anything_but_a_scheduled_task_is_404",
        "test_internal_tasks.test_marked_planned_a_scheduled_task_ignores_its_fires_until_marked_ready",
    ],
    ("/api/v1/tasks/{key:path}/close", "POST"): [
        "test_created_internal_tasks.test_a_merged_end_closes_a_created_task_and_leaves_a_scheduled_one_open",
    ],
    ("/api/v1/tasks/{key:path}/labels", "POST"): [
        "test_internal_tasks.test_a_held_scheduled_task_is_released_on_its_row",
        "test_internal_tasks.test_labels_go_only_to_an_internal_task_with_a_row",
    ],
    ("/api/v1/projects/{project}/tasks", "GET"): [
        "test_project_tasks.test_each_open_task_gets_its_state_and_place_in_the_queue",
        "test_project_tasks.test_filters_narrow_the_list",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}", "GET"): [
        "test_project_tasks.test_task_detail_has_its_runs_and_tracker_url"
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/ready", "POST"): [
        "test_project_tasks.test_mark_ready_adds_the_label_and_mirrors_it",
        "test_internal_tasks.test_marked_planned_a_scheduled_task_ignores_its_fires_until_marked_ready",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/planned", "POST"): [
        "test_internal_tasks.test_marked_planned_a_scheduled_task_ignores_its_fires_until_marked_ready",
        "test_internal_tasks.test_only_a_scheduled_task_is_switched",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/sync", "POST"): [
        "test_task_hydrate.test_sync_from_the_ui_mirrors_the_issue_now"
    ],
    ("/api/v1/projects/{project}/task-crawl", "POST"): ["test_task_crawl.test_an_admin_starts_a_lap_now"],
    ("/api/v1/projects/{project}/tasks/{key:path}/labels", "PATCH"): [
        "test_project_task_labels.test_each_field_given_replaces_its_labels_and_the_rest_stay"
    ],
    ("/api/v1/projects/{project}/planning-sessions", "POST"): [
        "test_planning.test_new_task_creates_a_session_task_and_starts_its_planning_run_past_the_pools_cap",
        "test_planning.test_a_failed_start_leaves_nothing_new",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/plan", "POST"): [
        "test_planning.test_plan_starts_the_planning_workflow_and_is_refused_while_the_task_has_a_run",
        "test_planning.test_a_stopped_session_keeps_its_draft_and_resume_planning_restores_its_agent_session",
        "test_planning.test_continue_on_a_committed_session_starts_a_new_one_with_its_conversation_and_keys",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/draft/discard", "POST"): [
        "test_planning_drafts.test_discard_cancels_the_open_run_deletes_the_work_branch_and_plan_starts_afresh",
        "test_planning_drafts.test_discard_is_refused_without_a_draft_and_while_the_work_branch_has_an_open_pr",
    ],
    ("/api/v1/projects/{project}/edit", "POST"): [
        "test_ai_edit.test_an_edit_runs_the_factorys_edit_for_the_project_on_its_pool_and_counts_for_it",
        "test_ai_edit.test_an_edit_resumes_its_draft_then_continues_its_open_pr_on_the_same_branch_with_its_reviews",
    ],
    ("/api/v1/projects/{project}/edit", "GET"): [
        "test_ai_edit.test_an_edit_resumes_its_draft_then_continues_its_open_pr_on_the_same_branch_with_its_reviews",
    ],
    ("/api/v1/projects/{project}/edit/discard", "POST"): [
        "test_ai_edit.test_discarding_an_edit_deletes_its_work_branch_and_drops_its_task",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/drop", "POST"): [
        "test_project_task_drop.test_a_member_drops_an_idea_closed_not_planned_with_one_comment_and_its_labels_kept",
        "test_project_task_drop.test_a_planned_task_drops_without_a_note",
        "test_project_task_drop.test_a_task_drop_is_not_offered_on_is_refused_and_nothing_closes",
        "test_project_task_drop.test_a_created_internal_task_closes_dropped_and_a_scheduled_or_session_task_is_refused",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/release", "POST"): [
        "test_project_tasks.test_release_removes_the_hold_and_resolves_its_notification",
        "test_internal_tasks.test_a_held_scheduled_task_is_released_on_its_row",
    ],
    ("/api/v1/projects/{project}/tracker", "GET"): [
        "test_project_tasks.test_tracker_links_search_the_tracker_with_the_pages_filters"
    ],
    ("/api/v1/insights", "GET"): ["test_insights.test_insights_across_projects_count_every_projects_runs"],
    ("/api/v1/projects/{project}/insights", "GET"): [
        "test_insights.test_project_insights_count_each_number",
        "test_insights.test_an_empty_window_has_no_shares_and_every_day",
        "test_insights.test_unknown_project_and_bad_window_are_refused",
    ],
    ("/api/v1/projects/{project}/workflows/{workflow_type}/insights", "GET"): [
        "test_insights.test_workflow_insights_count_its_runs_and_give_the_latest_manifest",
        "test_insight_workflow.test_versions_are_stage_graph_shapes_numbered_over_the_whole_history",
        "test_insight_workflow.test_a_version_filters_headline_stages_and_manifest_but_not_the_days",
        "test_insight_workflow.test_an_unknown_version_is_not_found",
        "test_insights.test_unknown_project_and_bad_window_are_refused",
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
    ("/api/v1/runs/{run_id}", "GET"): [
        "test_runs.test_create_and_get_run",
        "test_runs.test_the_run_page_gets_what_the_run_needs_from_a_person",
    ],
    ("/api/v1/runs/{run_id}/slot", "POST"): [
        "test_start_next.test_a_run_waiting_gives_its_slot_to_a_task_and_gets_the_next_free_one_before_any_new_task"
    ],
    ("/api/v1/runs/{run_id}", "PATCH"): [
        "test_runs.test_patch_run",
        "test_start_next.test_a_run_ending_starts_the_next_candidate_at_once",
    ],
    ("/api/v1/runs/{run_id}/steps", "POST"): ["test_runs.test_steps_lifecycle_and_order"],
    ("/api/v1/steps/{step_id}", "PATCH"): ["test_runs.test_steps_lifecycle_and_order"],
    ("/api/v1/runs/{run_id}/gates/{gate_id}", "POST"): [
        "test_human.test_gate_steer_and_status",
        "test_human.test_finished_workflow_is_a_conflict",
        "test_human.test_unknown_run_and_bad_bodies",
    ],
    ("/api/v1/runs/{run_id}/instructions", "POST"): [
        "test_human.test_gate_steer_and_status",
        "test_human.test_finished_workflow_is_a_conflict",
        "test_human.test_unknown_run_and_bad_bodies",
    ],
    ("/api/v1/runs/{run_id}/status", "GET"): [
        "test_human.test_gate_steer_and_status",
        "test_human.test_unknown_run_and_bad_bodies",
    ],
    ("/api/v1/runs/{run_id}/stop", "POST"): [
        "test_stop.test_stop_cancels_the_workflow_with_the_reason",
        "test_stop.test_stop_refuses_a_finished_or_unknown_run",
    ],
    ("/api/v1/artifact-urls", "POST"): [
        "test_artifact_urls.test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone",
        "test_artifact_urls.test_no_url_is_issued_for_another_pools_run_or_outside_runs",
    ],
    ("/api/v1/presigned/{key:path}", "PUT"): [
        "test_artifact_urls.test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone"
    ],
    ("/api/v1/presigned/{key:path}", "GET"): [
        "test_artifact_urls.test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone"
    ],
    ("/api/v1/artifacts/{key:path}", "PUT"): ["test_artifacts.test_upload_download"],
    ("/api/v1/artifacts/{key:path}", "GET"): ["test_artifacts.test_upload_download"],
    ("/api/v1/artifacts/{key:path}", "PATCH"): [
        "test_artifacts.test_appended_chunks_make_the_uploaded_file",
        "test_artifacts.test_append_past_the_end_is_refused",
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
    ("/api/v1/runner/token", "DELETE"): [
        "test_pool_tokens.test_a_runner_revokes_the_token_it_calls_with_and_nothing_else",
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
    ("/api/v1/pools/{project}/{pool}/tokens/{token_id}", "DELETE"): [
        "test_pool_tokens.test_a_used_token_records_when_and_a_revoked_one_is_refused",
    ],
    ("/api/v1/upgrade/runs", "GET"): [
        "test_upgrade_runs.test_lists_the_open_runs_on_older_versions_and_which_wait_long"
    ],
    ("/api/v1/upgrade/runs/{run_id}/restart", "POST"): [
        "test_upgrade_runs.test_a_recorded_restart_is_listed_until_its_task_started_again"
    ],
    ("/api/v1/upgrade/runs/{run_id}/restart", "PATCH"): [
        "test_upgrade_runs.test_a_recorded_restart_is_listed_until_its_task_started_again"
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
