# Software Test Plan (STP) — Voice Code

The tests of Voice Code: the voice client and the component `common`. The integration tests run with the real Agent Broker and the real audio service; their marks are in the README, "Tests".

## 1. Unit tests

| Test | Description | API |
| --- | --- | --- |
| `components/common/tests/test_common.py::test_get_and_items` | Checks that get and items. | `config` |
| `components/common/tests/test_common.py::test_set_keeps_comments_and_types` | Checks that set keeps comments and types. | `config` |
| `components/common/tests/test_common.py::test_set_rejects_wrong_type_and_validator` | Checks that set rejects wrong type and validator. | `config` |
| `components/common/tests/test_common.py::test_local_values_replace_defaults_and_take_the_changes` | Checks that local values replace defaults and take the changes. | `config` |
| `components/common/tests/test_common.py::test_missing_local_file_is_made_at_the_first_change` | Checks that missing local file is made at the first change. | `config` |
| `components/common/tests/test_common.py::test_validator_at_load` | Checks that validator at load. | `config` |
| `components/common/tests/test_common.py::test_parse_value` | Checks that parse value. | `config` |
| `components/common/tests/test_common.py::test_log_level_and_secret_ref` | Checks that log level and secret ref. | `vault` |
| `components/common/tests/test_common.py::test_fake_secrets` | Checks that fake secrets. | `vault` |
| `components/common/tests/test_common.py::test_vault_find_gives_a_secret_error` | Checks that vault find gives a secret error. | `vault` |
| `components/common/tests/test_common.py::test_from_config_finds_the_vault_by_its_name` | Checks that from config finds the vault by its name. | `config` |
| `components/common/tests/test_common.py::test_dependencies_is_a_copy_of_the_reference_code` | Checks that dependencies is a copy of the reference code. | `dependencies` |
| `components/common/tests/test_common.py::test_resolve_path` | Checks that resolve path. | `config` |
| `components/common/tests/test_common.py::test_vault_secrets_with_a_real_vault` | Checks that vault secrets with a real vault. | `vault` |
| `components/common/tests/test_common.py::test_log_lines_and_levels` | Checks that log lines and levels. | `logs` |
| `components/common/tests/test_common.py::test_level_applies_only_to_level_handlers` | Checks that level applies only to level handlers. | `logs` |
| `components/common/tests/test_common.py::test_messages_validate` | Checks that messages validate. | `messages` |
| `components/common/tests/test_common.py::test_schema_loads_from_the_broker_folder` | The schema is the file of the Agent Broker that dependencies.txt finds. | `messages` |
| `components/common/tests/test_common.py::test_missing_broker_error_names_setup_sh` | Checks that missing broker error names setup sh. | `config` |
| `components/common/tests/test_common.py::test_schema_file_missing_in_the_broker_folder_names_setup_sh` | Checks that schema file missing in the broker folder names setup sh. | `messages` |
| `components/common/tests/test_common.py::test_set_start_gives_the_first_folder_of_the_search` | A part gives the folder of its project. | `config` |
| `components/common/tests/test_common.py::test_date_time_format_is_checked` | Jsonschema does not check date-time without an extra package. | `messages` |
| `components/common/tests/test_common.py::test_agent_api_events_validate` | Checks that agent api events validate. | `messages` |
| `components/common/tests/test_common.py::test_sse_round_trip` | Checks that sse round trip. | `sse` |
| `components/common/tests/test_common.py::test_sse_split_in_multibyte_characters` | Checks that sse split in multibyte characters. | `sse` |
| `components/common/tests/test_common.py::test_git_commit_and_memory` | Checks that git commit and memory. | `gitinfo` |
| `components/common/tests/test_common.py::test_version_from_image` | Checks that version from image. | `gitinfo` |
| `components/common/tests/test_common.py::test_version_from_git` | Checks that version from git. | `gitinfo` |
| `components/common/tests/test_common.py::test_public_context_checks_certificates` | Checks that public context checks certificates. | `tls` |
| `components/common/tests/test_common.py::test_start_values_keep_restart_keys` | Checks that start values keep restart keys. | `config` |
| `components/common/tests/test_types.py::test_mypy_strict` | Checks that mypy strict. | All interfaces: static type check |
| `components/discord_voice_code/tests/test_types.py::test_mypy_strict` | Checks that mypy strict. | All interfaces: static type check |
| `components/discord_voice_code/tests/test_voice_logic.py::test_speech_pause_ends_utterance_and_cuts_after_the_last_speech` | Checks that speech pause ends utterance and cuts after the last speech. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_pauses_shorter_than_the_silence_time_stay_inside` | Checks that pauses shorter than the silence time stay inside. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_packet_gap_counts_as_silence` | Checks that packet gap counts as silence. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_noise_is_discarded` | Checks that noise is discarded. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_maximum_length_and_timer_start_at_first_speech` | Checks that maximum length and timer start at first speech. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_frames_split_over_packets` | Checks that frames split over packets. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_reset_resets_the_vad_state` | Checks that reset resets the vad state. | `segmenter` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_guard` | Checks that guard. | `guard` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_sentences` | Checks that sentences. | `feedback` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_automatic_cues_speak_only_the_latest_status` | Checks that automatic cues speak only the latest status. | `feedback` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_on_demand_cue_has_a_cooldown_and_resets_the_timer` | Checks that on demand cue has a cooldown and resets the timer. | `feedback` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_reply_waits_for_the_cue` | Checks that reply waits for the cue. | `feedback` |
| `components/discord_voice_code/tests/test_voice_logic.py::test_text_is_spoken_sentence_by_sentence_and_the_next_is_made_while_one_plays` | Checks that text is spoken sentence by sentence and the next is made while one plays. | `feedback` |

## 2. Component tests

None.

## 3. Functional tests

| Test | Description | Requirement |
| --- | --- | --- |
| `components/discord_voice_code/tests/test_bot_flow.py::test_spoken_command_is_sent_unchanged_and_the_reply_spoken` | Checks that spoken command is sent unchanged and the reply spoken. | REQ-033 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_reply_in_another_language_uses_its_voice_without_a_load` | Checks that reply in another language uses its voice without a load. | REQ-001, REQ-010 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_guard_discards_incomplete_input` | Checks that guard discards incomplete input. | REQ-021 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_empty_transcription_sends_nothing` | Checks that empty transcription sends nothing. | REQ-042 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_restart_keys_keep_the_start_value` | A menu change of a restart key does not change the running bot. | REQ-101, REQ-103, REQ-105 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_typed_command_waits_with_an_hourglass_while_claude_is_busy` | A typed command waits in the queue while Claude works, then goes out. | REQ-045 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_no_reaction_when_the_server_refuses_and_long_replies_are_split` | Checks that no reaction when the server refuses and long replies are split. | REQ-050 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_server_not_reachable_is_spoken_once` | Checks that server not reachable is spoken once. | REQ-027 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_audio_conversion_and_sounds` | Checks that audio conversion and sounds. | REQ-029, REQ-030, REQ-031 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_voice_presence_joins_for_allowed_users_and_leaves_when_empty` | Checks that voice presence joins for allowed users and leaves when empty. | REQ-011 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_restart_sends_the_reply_then_ends_with_exit_code_3` | Checks that restart sends the reply then ends with exit code 3. | REQ-061 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_log_lines_go_to_the_log_channel_only` | Checks that log lines go to the log channel only. | REQ-087 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_noise_and_end_of_utterance_are_debug` | Checks that noise and end of utterance are debug. | REQ-015 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_server_log_lines_go_to_the_log_channel_only` | ERROR lines are status cues; no line goes to the bot log file. | REQ-037, REQ-087 |
| `components/discord_voice_code/tests/test_bot_flow.py::test_no_connection_notice_while_a_command_is_in_delivery` | The command in delivery speaks the reason; the one-time notice does not play. | REQ-042 |
| `components/discord_voice_code/tests/test_maintenance.py::test_menus` | Checks that menus. | UI-02 |
| `components/discord_voice_code/tests/test_maintenance.py::test_status_when_server_is_down` | Checks that status when server is down. | REQ-037 |
| `components/discord_voice_code/tests/test_maintenance.py::test_pack` | Checks that pack. | UI-02 |
| `components/discord_voice_code/tests/test_maintenance.py::test_channel_handler_batches_and_keeps_lines_on_failure` | Checks that channel handler batches and keeps lines on failure. | REQ-042 |
| `components/discord_voice_code/tests/test_maintenance.py::test_channel_handler_drops_the_lowest_level_with_a_summary` | Merge similar lines, then drop the lowest level and report the dropped lines. | REQ-087 |
| `components/discord_voice_code/tests/test_maintenance.py::test_downloader_url_files` | Checks that downloader url files. | REQ-077 |
| `components/discord_voice_code/tests/test_maintenance.py::test_downloader_repository_at_a_revision` | REQ-077: a model is a repository at a fixed revision; the file list comes from the API. | REQ-077 |
| `components/discord_voice_code/tests/test_maintenance.py::test_downloader_without_the_server_needs_a_completed_download` | Without the server, only a file with a correct marker is used. | REQ-077 |
| `components/discord_voice_code/tests/test_maintenance.py::test_model_plan` | Checks that model plan. | UI-02 |
| `components/discord_voice_code/tests/test_maintenance.py::test_back_is_first_and_escaped` | Discord showed "0. | UI-02 |
| `components/discord_voice_code/tests/test_server_layer.py::test_scripted_conversation` | Checks that scripted conversation. | UI-04 |
| `components/discord_voice_code/tests/test_server_layer.py::test_failed_command_ends_with_its_notice` | Checks that failed command ends with its notice. | REQ-042 |
| `components/discord_voice_code/tests/test_server_layer.py::test_command_sent_again_with_the_same_id` | Checks that command sent again with the same id. | QAS-004 |
| `components/discord_voice_code/tests/test_server_layer.py::test_server_not_reachable` | Checks that server not reachable. | REQ-027 |
| `components/discord_voice_code/tests/test_server_layer.py::test_wrong_password` | Checks that wrong password. | UI-04 |
| `components/discord_voice_code/tests/test_server_layer.py::test_reconnect_after_the_stream_breaks` | Checks that reconnect after the stream breaks. | QAS-007 |
| `components/discord_voice_code/tests/test_server_layer.py::test_stopped_server_refuses_commands_and_other_calls` | Checks that stopped server refuses commands and other calls. | UI-04 |
| `components/discord_voice_code/tests/test_server_layer.py::test_delivery_notices_every_interval_then_fails_or_succeeds` | A notice with the reason every DELIVERY_NOTICE_INTERVAL, up to DELIVERY_TIMEOUT. | REQ-027 |
| `components/discord_voice_code/tests/test_server_layer.py::test_typed_command_waits_in_the_queue_while_the_server_is_busy` | Busy does not count against DELIVERY_TIMEOUT; no notice while queued. | REQ-045 |
| `components/discord_voice_code/tests/test_server_layer.py::test_delivery_to_an_unreachable_server` | Checks that delivery to an unreachable server. | REQ-027 |
| `components/discord_voice_code/tests/test_server_layer.py::test_cli_loads_no_discord_and_no_audio_library` | Checks that cli loads no discord and no audio library. | REQ-095, REQ-096 |
| `components/discord_voice_code/tests/test_server_layer.py::test_committed_configuration_loads` | Checks that committed configuration loads. | REQ-101, REQ-103, REQ-105 |
| `components/discord_voice_code/tests/test_server_layer.py::test_configuration_checks` | Checks that configuration checks. | REQ-101, REQ-103, REQ-105 |
| `components/discord_voice_code/tests/test_server_layer.py::test_local_values_of_the_machine` | REQ-101 and REQ-105: local values replace the defaults; menus write only the local file. | REQ-101, REQ-105 |
| `components/discord_voice_code/tests/test_server_layer.py::test_log_event_is_not_in_the_bot_log` | The server keeps its own log file. | REQ-087 |

## 4. Integration tests

| Test | Description | Requirement or QAS |
| --- | --- | --- |
| **MISSING:** an integration test of the agent client with the real Agent Broker (mark `target_broker`) | A command goes to the current agent and its reply comes back. | REQ-025, REQ-142 |
| **MISSING:** an integration test of the transcriber with the real audio service (mark `target_audio`) | A clip gives its text and its language. | REQ-020, QAS-001 |

## 5. QAS tests

| Test | Description | QAS |
| --- | --- | --- |
| `components/discord_voice_code/tests/test_target.py::test_qas_015_start_time` | Checks that qas 015 start time. | QAS-015 |
| `components/discord_voice_code/tests/test_target.py::test_qas_001_speech_to_command` | Checks that qas 001 speech to command. | QAS-001 |
| `components/discord_voice_code/tests/test_target.py::test_qas_002_reply_to_speech` | Checks that qas 002 reply to speech. | QAS-002 |
| `components/discord_voice_code/tests/test_target.py::test_qas_014_silence_detection` | Checks that qas 014 silence detection. | QAS-014 |
| **MISSING:** a test of QAS-003 | The response measure of QAS-003. | QAS-003 |
| **MISSING:** a test of QAS-008 | The response measure of QAS-008. | QAS-008 |
| **MISSING:** a test of QAS-010 | The response measure of QAS-010. | QAS-010 |
| **MISSING:** a test that checks the logs for secret values | No secret value in the logs, at all levels. | QAS-011 |

## 6. Manual tests

| Test | Description | Requirement or QAS |
| --- | --- | --- |
| M-01 | Join the voice channel, speak a command and hear the reply, with the bot in Discord. Expected: sounds 1, 2 and 3, the status cues and the spoken reply. | UI-01, REQ-011, REQ-025, REQ-033 |
| M-02 | Speak a command in the car. Expected: the command goes out complete, and the car noise starts no utterance. | REQ-016, QAS-014 |
| **MISSING:** M-03 | Leave and join the voice channel again, then speak. Expected: the bot gets audio again. | REQ-011, QAS-008 |
