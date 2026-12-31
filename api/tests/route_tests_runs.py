"""The runs' routes (runs, steps, outputs, scores, artifacts, upgrades) and the tests that cover them, for `test_routes.py`."""

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
RUN_ROUTES: dict[tuple[str, str], list[str | None]] = {
    ("/api/v1/runs/{run_id}/session/messages", "POST"): [
        "test_interactive.test_send_edit_commit_pause_apply_finish_and_the_sessions_state"
    ],
    ("/api/v1/runs/{run_id}/session/cancel", "POST"): [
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
    ("/api/v1/runs/{run_id}/messages/{key}/files/{file_id}", "GET"): [
        "test_chat_files.test_a_page_is_served_with_no_origin_and_no_network_and_a_picture_as_itself",
        "test_chat_files.test_a_visitor_opens_the_files_of_a_public_project_alone",
    ],
    ("/api/v1/runs/{run_id}/conversation", "GET"): [
        "test_interactive.test_messages_join_the_tasks_conversation_once_across_its_runs"
    ],
    ("/api/v1/runs/{run_id}/stages/{stage_id}/attempts/{attempt}/output/{name}/stream", "GET"): [
        "test_public_projects.test_an_anonymous_output_read_is_the_stored_bytes_as_a_member_s",
        "test_stream.test_output_replays_from_offset_follows_uploads_and_ends_with_the_step",
        "test_stream.test_output_of_an_unknown_step_is_404",
    ],
    ("/api/v1/projects/{project}/runs", "GET"): [
        "test_run_list.test_a_project_s_runs_are_its_own_with_the_same_filters"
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
    ("/api/v1/runs/{run_id}/handoff-note", "GET"): [
        "test_runner_routes.test_a_runner_reads_the_handoff_note_of_its_projects_runs",
        "test_runner_routes.test_another_pools_token_is_refused_on_each_route_about_a_run_or_project",
    ],
    ("/api/v1/runs/{run_id}/moves", "GET"): [
        "test_stage_moves.test_each_run_counts_once_on_its_first_way_out_and_every_move_of_the_version_is_drawn"
    ],
    ("/api/v1/runs/{run_id}/scores", "PUT"): [
        "test_run_scores.test_scores_written_again_replace_those_of_the_same_name_scorer_and_version",
        "test_run_scores.test_a_run_token_scores_its_projects_runs_and_none_of_another_project",
    ],
    ("/api/v1/runs/{run_id}/scores", "GET"): [
        "test_run_scores.test_scores_written_again_replace_those_of_the_same_name_scorer_and_version"
    ],
    ("/api/v1/runner/runs/{run_id}/score-targets", "GET"): [
        "test_score_targets.test_score_targets_say_where_each_runs_result_is_and_scores_name_the_scoring_run",
        "test_score_targets.test_a_target_has_its_tasks_text_and_its_agent_steps_answers",
        "test_score_targets.test_score_targets_are_empty_for_a_run_that_scores_nothing",
    ],
    ("/api/v1/projects/{project}/scorers", "GET"): [
        "test_experiments.test_the_scorers_list_says_what_each_scored_what_asks_for_it_and_what_it_cost",
    ],
    ("/api/v1/projects/{project}/scorers/{name}", "GET"): [
        "test_start_next_scoring.test_failing_scoring_runs_stop_starting_at_the_failure_cap",
        "test_scorer_scores.test_a_scorer_the_project_does_not_have_is_404",
    ],
    ("/api/v1/projects/{project}/scorers/{name}/weeks", "GET"): [
        "test_scorer_scores.test_each_week_has_the_median_and_spread_of_its_live_runs_latest_values",
    ],
    ("/api/v1/projects/{project}/scorers/{name}/runs", "GET"): [
        "test_scorer_scores.test_the_scored_runs_come_a_page_at_a_time_in_the_order_asked_each_once",
    ],
    ("/api/v1/projects/{project}/scorers/{name}/score", "POST"): [
        "test_start_next_scoring.test_score_past_runs_over_25_runs_starts_three_scoring_runs_one_after_another",
    ],
    ("/api/v1/runs/{run_id}/exposures/{experiment}", "PUT"): [
        "test_experiments.test_a_runs_first_exposure_is_kept_and_recording_it_again_changes_nothing",
    ],
    ("/api/v1/runner/runs/{run_id}/experiment", "GET"): [
        "test_experiments.test_analyze_starts_the_builtin_analyze_as_the_projects_run_which_reads_its_experiment",
    ],
    ("/api/v1/runner/runs/{run_id}/results", "GET"): [
        "test_results_files.test_a_chat_reads_its_subjects_newest_runs_and_their_transcripts_alone",
    ],
    ("/api/v1/runner/runs/{run_id}/results/transcripts/{step_id}", "GET"): [
        "test_results_files.test_a_chat_reads_its_subjects_newest_runs_and_their_transcripts_alone",
    ],
    ("/api/v1/runner/runs/{run_id}/comparison", "GET"): [
        "test_comparison_reports.test_the_agent_is_given_each_arms_results_and_the_task_left_out_with_why",
    ],
    ("/api/v1/projects/{project}/experiments", "GET"): [
        "test_experiments.test_the_list_and_detail_count_exposed_runs_per_arm_with_their_measures_and_latest_report",
    ],
    ("/api/v1/projects/{project}/experiments/{name}", "GET"): [
        "test_experiments.test_the_list_and_detail_count_exposed_runs_per_arm_with_their_measures_and_latest_report",
    ],
    ("/api/v1/projects/{project}/experiments/{name}/analyze", "POST"): [
        "test_experiments.test_analyze_starts_the_builtin_analyze_as_the_projects_run_which_reads_its_experiment",
    ],
    ("/api/v1/projects/{project}/experiments/{name}/runs", "POST"): [
        "test_experiment_runs.test_a_forced_run_keeps_its_variant_through_a_restart_and_the_next_start_is_assigned_afresh",
        "test_experiment_runs.test_run_on_a_task_refuses_an_unknown_experiment_or_variant_and_keeps_the_starts_refusals",
    ],
    ("/api/v1/projects/{project}/results-chat", "GET"): [
        "test_results_chats.test_a_subject_has_one_open_chat_which_knows_it_and_is_listed_as_improve",
    ],
    ("/api/v1/projects/{project}/results-chat", "POST"): [
        "test_results_chats.test_a_subject_has_one_open_chat_which_knows_it_and_is_listed_as_improve",
        "test_results_chats.test_a_chat_on_nothing_the_project_has_is_not_found",
    ],
    ("/api/v1/projects/{project}/results-chat/discard", "POST"): [
        "test_results_chats.test_discard_ends_a_chat_without_its_draft",
    ],
    ("/api/v1/runs/{run_id}/ending/start", "POST"): [
        "test_results_endings.test_run_more_starts_the_runs_its_button_names_never_one_done",
        "test_results_endings.test_run_fills_the_benchmark_task_once",
    ],
    ("/api/v1/runs/{run_id}/ending/change", "POST"): [
        "test_results_chats.test_an_ending_that_changes_files_goes_on_in_the_same_chat_which_is_then_its_admins",
        "test_results_chats.test_a_session_that_refuses_an_ending_leaves_the_chat_a_discussion",
    ],
    ("/api/v1/runs", "POST"): [
        "test_run_start.test_refuses_unfinished_dependencies",
        "test_run_start.test_unknown_task_and_project",
        "test_run_start.test_temporal_down_is_503",
        "test_run_start.test_start_runs_the_project_workflow",
        "test_run_start.test_start_refused_by_temporal_keeps_the_number",
        "test_run_start.test_id_taken_in_temporal_moves_to_the_next",
        "test_run_start_scheduled.test_scheduler_start_refused_once_the_task_has_a_run",
        "test_run_start_scheduled.test_scheduled_start_refused_when_its_pool_is_full",
    ],
    ("/api/v1/runs/{run_id}", "GET"): [
        "test_runs.test_create_and_get_run",
        "test_run_page.test_the_run_page_gets_what_the_run_needs_from_a_person",
    ],
    ("/api/v1/runs/{run_id}/slot", "POST"): [
        "test_start_next.test_a_run_waiting_gives_its_slot_to_a_task_and_gets_the_next_free_one_before_any_new_task"
    ],
    ("/api/v1/runs/{run_id}/pool-hold", "GET"): [
        "test_pool_pauses.test_a_paused_pool_holds_the_runs_going_on_until_it_ends_but_not_a_run_a_person_started_during_it"
    ],
    ("/api/v1/runs/{run_id}/runner-configuration-error", "POST"): [
        "test_runner_configuration.test_a_runner_configuration_error_pauses_the_pool_until_a_person_resumes_it"
    ],
    ("/api/v1/runs/{run_id}", "PATCH"): [
        "test_runs.test_patch_run",
        "test_start_next.test_a_run_ending_starts_the_next_candidate_at_once",
    ],
    ("/api/v1/runs/{run_id}/steps", "POST"): ["test_runs.test_steps_lifecycle_and_order"],
    ("/api/v1/runs/{run_id}/reported-commands", "PUT"): [
        "test_reported_commands.test_a_report_replaces_the_last_list_of_its_repository_and_another_projects_is_refused"
    ],
    ("/api/v1/steps/{step_id}", "PATCH"): ["test_runs.test_steps_lifecycle_and_order"],
    ("/api/v1/runs/{run_id}/gates/{gate_id}", "POST"): [
        "test_human.test_gate_steer_and_status",
        "test_human.test_finished_workflow_is_a_conflict",
        "test_human.test_unknown_run_and_bad_bodies",
    ],
    ("/api/v1/runs/{run_id}/gates/{gate_id}/chat", "GET"): [
        "test_gate_chats.test_chat_opens_empty_and_its_first_message_starts_one_session_per_gate_for_its_project",
    ],
    ("/api/v1/runs/{run_id}/gates/{gate_id}/chat", "POST"): [
        "test_gate_chats.test_chat_opens_empty_and_its_first_message_starts_one_session_per_gate_for_its_project",
        "test_gate_chat_ends.test_a_gates_chat_ends_once_its_gate_is_answered_or_its_run_ends",
    ],
    ("/api/v1/runs/{run_id}/gates/{gate_id}/chat/prepare", "POST"): [
        "test_gate_chats.test_opening_a_gates_chat_prepares_its_session_once_and_the_first_message_takes_it",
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
    ("/api/v1/artifact-writes", "POST"): [
        "test_artifact_urls.test_a_runner_saying_it_uploaded_a_live_output_wakes_its_streams"
    ],
    ("/api/v1/presigned/{key:path}", "PUT"): [
        "test_artifact_urls.test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone"
    ],
    ("/api/v1/presigned/{key:path}", "GET"): [
        "test_artifact_urls.test_a_runner_uploads_and_reads_its_runs_artifact_with_the_url_alone"
    ],
    ("/api/v1/artifacts/{key:path}", "PUT"): ["test_artifacts.test_upload_download"],
    ("/api/v1/artifacts/{key:path}", "GET"): [
        "test_artifacts.test_upload_download",
        "test_public_projects.test_an_anonymous_visitor_reads_a_public_run_s_files_and_writes_none",
    ],
}
