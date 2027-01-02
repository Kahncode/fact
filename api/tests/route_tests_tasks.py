"""The tasks' routes (a project's tasks, planning, the task mirror) and the tests that cover them, for `test_routes.py`."""

# (path, method) -> tests as "module.test_name" inside api/tests; None marks a route deliberately left untested.
TASK_ROUTES: dict[tuple[str, str], list[str | None]] = {
    ("/api/v1/projects/{project}/open-tasks", "GET"): [
        "test_open_tasks.test_it_lists_the_open_ideas_planned_ready_and_human_tasks_newest_first"
    ],
    ("/api/v1/projects/{project}/started-tasks", "GET"): [
        "test_started_tasks.test_it_lists_the_runs_that_started_each_task_but_planning_runs"
    ],
    ("/api/v1/tasks/{key:path}/hydrate", "POST"): [
        "test_task_hydrate.test_hydrate_mirrors_the_task_and_drops_it_once_deleted",
        "test_task_hydrate.test_a_label_report_status_adds_is_in_the_mirror_when_it_returns",
        "test_start_next_issues.test_a_run_end_at_the_failure_cap_holds_the_issue_and_removing_the_label_releases_it",
    ],
    ("/api/v1/tasks/{key:path}/fire", "POST"): [
        "test_schedule_firing.test_a_fire_marks_the_task_due_and_a_second_one_coalesces",
        "test_schedule_firing.test_a_runner_fires_only_its_own_projects_tasks",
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
    ("/api/v1/projects/{project}/task-queue", "GET"): [
        "test_task_pages.test_the_queue_numbers_the_first_ready_tasks_and_lists_the_rest_without_a_position",
    ],
    ("/api/v1/projects/{project}/task-labels", "GET"): ["test_project_tasks.test_filters_narrow_the_list"],
    ("/api/v1/projects/{project}/tasks", "GET"): [
        "test_task_pages.test_any_filter_reads_one_page_of_rows_and_counts_every_match",
        "test_project_tasks.test_each_open_task_gets_its_state_and_place_in_the_queue",
        "test_project_tasks.test_filters_narrow_the_list",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}", "GET"): [
        "test_project_task_detail.test_task_detail_has_its_runs_and_tracker_url"
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/ready", "POST"): [
        "test_project_task_ready.test_mark_ready_adds_the_label_and_mirrors_it",
        "test_internal_tasks.test_marked_planned_a_scheduled_task_ignores_its_fires_until_marked_ready",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/planned", "POST"): [
        "test_internal_tasks.test_marked_planned_a_scheduled_task_ignores_its_fires_until_marked_ready",
        "test_internal_tasks.test_only_a_scheduled_task_is_switched",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/sync", "POST"): [
        "test_task_hydrate.test_sync_from_the_ui_mirrors_the_issue_now"
    ],
    ("/api/v1/projects/{project}/task-comparison", "POST"): [
        "test_task_comparison.test_an_admin_asks_for_a_comparison_now"
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/labels", "PATCH"): [
        "test_project_task_labels.test_each_field_given_replaces_its_labels_and_the_rest_stay"
    ],
    ("/api/v1/projects/{project}/planning-sessions", "POST"): [
        "test_planning.test_new_task_creates_a_session_task_and_starts_its_planning_run_past_the_pools_cap",
        "test_planning.test_a_failed_start_leaves_nothing_new",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/plan", "POST"): [
        "test_planning.test_plan_starts_the_projects_chat_workflow_and_is_refused_while_the_task_has_a_run",
        "test_planning.test_a_message_sent_to_a_draft_starts_a_new_run_from_it_whose_first_prompt_is_the_message",
        "test_planning.test_continue_on_a_committed_session_starts_a_new_one_with_its_conversation_and_keys",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/draft/discard", "POST"): [
        "test_planning_drafts.test_discard_cancels_the_open_run_deletes_the_work_branch_and_plan_starts_afresh",
        "test_planning_drafts.test_discard_is_refused_without_a_draft_and_while_the_work_branch_has_an_open_pr",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/draft/end", "POST"): [
        "test_end_chat.test_an_ended_chat_goes_to_history_and_a_message_goes_on_from_it",
        "test_end_chat.test_end_chat_is_refused_while_the_chat_proposes_something",
    ],
    ("/api/v1/projects/{project}/commands", "GET"): [
        "test_reported_commands.test_a_report_replaces_the_last_list_of_its_repository_and_another_projects_is_refused"
    ],
    ("/api/v1/projects/{project}/chat/files", "POST"): [
        "test_chat_uploads.test_a_file_over_the_limit_is_refused_as_it_is_read_and_leaves_nothing",
    ],
    ("/api/v1/projects/{project}/chat/files/{file_id}", "DELETE"): [
        "test_chat_uploads.test_a_message_sends_only_files_its_sender_attached_in_its_project_once_and_at_most_ten",
    ],
    ("/api/v1/projects/{project}/chats", "GET"): [
        "test_chats.test_the_list_holds_a_chat_in_each_state_newest_first_and_leaves_the_settled_out",
        "test_chats.test_opening_a_chat_marks_it_read_for_that_person_only",
    ],
    ("/api/v1/chats", "GET"): [
        "test_chats.test_the_list_holds_a_chat_in_each_state_newest_first_and_leaves_the_settled_out",
        "test_chats.test_opening_a_chat_marks_it_read_for_that_person_only",
    ],
    ("/api/v1/projects/{project}/chat-count", "GET"): [
        "test_chats.test_the_count_is_the_lists_your_turn_chats_for_whoever_may_read_them",
    ],
    ("/api/v1/chat-count", "GET"): [
        "test_chats.test_the_count_is_the_lists_your_turn_chats_for_whoever_may_read_them",
    ],
    ("/api/v1/projects/{project}/chat-about", "GET"): [
        "test_chat_about.test_a_chat_is_about_a_step_a_comparison_or_an_experiment",
        "test_chat_about.test_a_chat_is_never_about_what_its_project_does_not_have",
    ],
    ("/api/v1/projects/{project}/chat-history", "GET"): [
        "test_chat_history.test_a_settled_chat_is_in_history_with_how_it_ended_and_not_in_the_list",
        "test_chat_history.test_a_page_says_whether_more_follow_and_the_next_repeats_none",
        "test_chat_history.test_a_search_finds_every_word_in_the_title_or_the_messages",
        "test_chat_history.test_history_is_given_to_the_lists_readers_alone_searched_or_not",
    ],
    ("/api/v1/chat-history", "GET"): [
        "test_chat_history.test_history_is_given_to_the_lists_readers_alone_searched_or_not",
    ],
    ("/api/v1/needs-you-counts", "GET"): [
        "test_notifications.test_needs_you_counts_a_task_once_and_nothing_that_only_informs",
    ],
    ("/api/v1/runs/{run_id}/chat/read", "POST"): [
        "test_chats.test_opening_a_chat_marks_it_read_for_that_person_only",
    ],
    ("/api/v1/projects/{project}/chat-choices", "GET"): [
        "test_chat_choices.test_a_new_chat_starts_on_the_first_choice_a_pool_can_run_and_one_none_can_is_refused",
    ],
    ("/api/v1/runs/{run_id}/chat/requests", "GET"): [
        "test_chat_requests.test_only_its_person_answers_and_others_read_whom_the_chat_waits_for",
    ],
    ("/api/v1/runs/{run_id}/chat/requests/{request_id}", "POST"): [
        "test_chat_requests.test_an_action_with_consequences_happens_once_after_its_person_allows_it",
        "test_chat_requests.test_deny_lets_nothing_through_and_is_told_to_the_agent",
        "test_chat_requests.test_only_its_person_answers_and_others_read_whom_the_chat_waits_for",
    ],
    ("/api/v1/runs/{run_id}/chat/requests/{request_id}/answer", "GET"): [
        "test_chat_requests.test_the_agent_that_waits_hears_the_answer_and_is_not_told_twice",
        "test_chat_requests.test_after_ten_minutes_the_request_stays_and_its_answer_starts_the_next_turn",
    ],
    ("/api/v1/runs/{run_id}/chat/allow-all", "PUT"): [
        "test_chat_requests.test_allow_all_covers_everything_but_admin_actions_and_another_project",
    ],
    ("/api/v1/runs/{run_id}/chat/choices", "GET"): [
        "test_chat_choices.test_a_draft_keeps_its_pick_and_refuses_another_harness_s",
    ],
    ("/api/v1/projects/{project}/chat/prepare", "POST"): [
        "test_prepared_sessions.test_typing_prepares_one_session_with_no_task_or_run_and_the_first_message_takes_it",
        "test_prepared_sessions.test_a_drafts_preparation_restores_its_branch_and_session_and_its_message_takes_it",
        "test_prepared_sessions.test_with_no_free_runner_nothing_is_prepared_and_the_message_works_as_before",
        "test_prepared_sessions.test_a_tasks_chat_is_prepared_as_its_page_opens_and_opening_another_chat_replaces_it",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/drop", "POST"): [
        "test_project_task_drop.test_a_member_drops_an_idea_closed_not_planned_with_one_comment_and_its_labels_kept",
        "test_project_task_drop.test_a_planned_task_drops_without_a_note",
        "test_project_task_drop.test_a_task_drop_is_not_offered_on_is_refused_and_nothing_closes",
        "test_project_task_drop.test_a_created_internal_task_closes_dropped_and_a_scheduled_or_session_task_is_refused",
        "test_chat_answers.test_drop_from_the_chat_closes_a_held_task_that_the_card_may_not_drop",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/plan-ending", "POST"): [
        "test_plan_endings.test_replaced_stops_the_run_at_its_gate_closes_its_prs_and_keeps_its_branch",
        "test_plan_endings.test_waits_releases_the_hold_ends_the_gated_run_and_the_next_run_gets_the_instructions",
        "test_plan_endings.test_goes_on_gives_the_answer_and_only_the_committing_run_may_ask",
    ],
    ("/api/v1/projects/{project}/tasks/{key:path}/release", "POST"): [
        "test_project_task_ready.test_release_removes_the_hold_and_resolves_its_notification",
        "test_chat_answers.test_reschedule_settles_the_open_chat_its_plan_discarded_its_conversation_kept",
        "test_internal_tasks.test_a_held_scheduled_task_is_released_on_its_row",
    ],
    ("/api/v1/projects/{project}/tracker", "GET"): [
        "test_project_tasks.test_tracker_links_search_the_tracker_with_the_pages_filters"
    ],
}
