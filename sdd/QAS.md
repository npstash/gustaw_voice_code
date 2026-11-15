# Quality Attribute Scenarios — Voice Code

Quality attribute scenarios in the ADD (SEI) format. Each scenario is measurable and testable. The artifacts are the containers and components of [DESIGN.md](DESIGN.md).

Values are uppercase names. Their defaults are in [Default values](#default-values), in [SRS.md](SRS.md#default-values), in [DESIGN.md](DESIGN.md#12-default-values), or in the design of the project that defines them.

Tests on the target machine: tests that the owner runs on the target machine, in the container of the voice client (`run.sh qas`). They run without Discord, with the committed sample files in `components/discord_voice_code/tests/fixtures/audio/`.

---

## QAS-001 — Time from speech to command

- **Quality attribute:** Performance
- **Source of stimulus:** The user
- **Stimulus:** Ends a spoken command of SAMPLE_SPEECH_SHORT (10 s) or SAMPLE_SPEECH_LENGTH (30 s) of speech. The voice client detects the end of the utterance.
- **Environment:** Normal operation on the target machine. The audio service runs and its models are loaded. The denoiser, the owner check and the guard as in the configuration.
- **Artifact:** Voice client: audio layer and server layer; the audio service
- **Response:** The voice client applies the denoiser and sends the utterance to the audio service with the preferences that TRANSCRIPTION_SWITCH (10 s) selects (REQ-023). It applies the owner check and the guard, and sends the command to the Agent Broker.
- **Response measure:** Time from the detection of the end of the utterance to the send of the command ≤ SPEECH_TO_COMMAND_MAX (2 s), for both lengths. The time includes the call to the audio service. The silence before the detection, SILENCE_TIMEOUT (2500 ms), does not count.
- **Related ADR:** [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md), [ADR-20261115-service_split](adr/ADR-20261115-service_split.md)
- **Verification (test):** `test_qas_001_speech_to_command` (target machine), with sample speech of SAMPLE_SPEECH_SHORT (10 s) and SAMPLE_SPEECH_LENGTH (30 s).

## QAS-002 — Time from reply to speech

- **Quality attribute:** Performance
- **Source of stimulus:** The current agent, through the Agent Broker
- **Stimulus:** Sends a reply of SAMPLE_REPLY_WORDS (200) words. Its first sentence has up to SAMPLE_SENTENCE_WORDS (30) words.
- **Environment:** Normal operation on the target machine. All models are loaded.
- **Artifact:** Voice client: server layer, feedback, speech engine
- **Response:** The voice client makes the speech of the first sentence and starts to transmit it. It makes the speech of the next sentences while it transmits (REQ-034).
- **Response measure:** Time from the receipt of the reply to the start of the speech transmission ≤ REPLY_TO_SPEECH_MAX (0.5 s)
- **Related ADR:** [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md)
- **Verification (test):** `test_qas_002_reply_to_speech` (target machine), with sample replies in English and Polish.

## QAS-003 — Push of agent events

- **Quality attribute:** Performance (responsiveness of the status cues)
- **Source of stimulus:** Claude Code
- **Stimulus:** Reports a new activity, or ends a command.
- **Environment:** Normal operation. One client is connected to the session stream through the Agent Broker.
- **Artifact:** Claude server: event hub and API; the Agent Broker; voice client: server layer
- **Response:** The Claude server sends the status or the reply on each stream of the session. The Agent Broker passes it to each connected client, without a request of the client.
- **Response measure:** Time from the SDK event to the receipt by the client ≤ EVENT_PUSH_MAX (0.5 s)
- **Related ADR:** —
- **Verification (test):** **MISSING:** a test that measures the time. `test_voice_command_gives_status_and_reply` checks only the events.

## QAS-004 — Command sent again

- **Quality attribute:** Reliability
- **Source of stimulus:** A client
- **Stimulus:** Gets no answer and sends the same command again with the same ID.
- **Environment:** The network fails after the Claude server received the command.
- **Artifact:** Claude server: API and session
- **Response:** The Claude server runs the command one time in the session. It answers the second request with the status `duplicate`.
- **Response measure:** Number of runs of the command = 1
- **Related ADR:** [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md)
- **Verification (test):** `test_duplicate_and_busy` (Claude server), `test_command_sent_again_with_the_same_id` (voice client)

## QAS-005 — Claude Code ends

- **Quality attribute:** Availability
- **Source of stimulus:** Claude Code
- **Stimulus:** The process of an open session ends. The end after SESSION_CLOSE_GRACE (60 s) does not count.
- **Environment:** Normal operation, with or without an open command.
- **Artifact:** Claude server: session and its watchdog
- **Response:** The server resumes the session after each value of CLAUDE_RESTART_BACKOFF (1, 5, 30 s) in turn. After more than CLAUDE_MAX_RESTARTS (3) failures in CLAUDE_RESTART_WINDOW (10 min), it stops the retries, logs an ERROR and sends a notice. **MISSING:** if the limit counts the failures of each session or of all sessions.
- **Response measure:** First resume after the first value of CLAUDE_RESTART_BACKOFF (1, 5, 30 s). No retry after the limit.
- **Related ADR:** —
- **Verification (test):** `test_crash_resumes_session_and_fails_open_command`, `test_repeated_crashes_stop_the_retries`, `test_failed_resume_starts_new_session_and_sends_the_command_again`

## QAS-006 — Silent command

- **Quality attribute:** Availability
- **Source of stimulus:** Claude Code
- **Stimulus:** Sends no event for SILENCE_RESTART (3600 s) while a command is open.
- **Environment:** A command is open.
- **Artifact:** Claude server: session and its watchdog; the restart policy of Docker Compose
- **Response:** The server sends a notice of kind `command_dropped`, logs an ERROR and ends with RESTART_EXIT_CODE (3). Docker starts the container again (REQ-152). The server resumes the session when a stream names it. The dropped command is not sent again. **MISSING:** the effect on the other sessions.
- **Response measure:** Restart at SILENCE_RESTART (3600 s) after the last event. The dropped command runs 0 more times.
- **Related ADR:** —
- **Verification (test):** `test_silence_check_drops_command_and_restarts`

## QAS-007 — Connection to the server lost

- **Quality attribute:** Availability
- **Source of stimulus:** The network, or a restart of the Agent Broker or of the Claude server
- **Stimulus:** The session stream breaks.
- **Environment:** Normal operation. A reply can be ready while the client is not connected.
- **Artifact:** Voice client: server layer and watchdog; the Agent Broker; Claude server: event hub
- **Response:** The client speaks "unreachable" one time and connects again every RECONNECT_INTERVAL (5 s). At each connection, the Claude server sends the state of the session. Then it sends the last reply one time, if it is not older than REPLY_REPLAY (600 s) and no stream got it. REPLY_REPLAY is defined in the [DESIGN of the Agent Broker](https://github.com/npstash/gustaw_agent_broker/blob/main/sdd/DESIGN.md), section 12. **MISSING:** if the client library of the Agent Broker uses RECONNECT_INTERVAL.
- **Response measure:** Interval between tries = RECONNECT_INTERVAL (5 s). A reply not older than REPLY_REPLAY (600 s) reaches the client 1 time.
- **Related ADR:** [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md)
- **Verification (test):** `test_reconnect_after_the_stream_breaks`, `test_server_not_reachable`, `test_server_not_reachable_is_spoken_once`, `test_last_reply_replay`, `test_reply_too_old_is_not_replayed`

## QAS-008 — Voice connection lost

- **Quality attribute:** Availability
- **Source of stimulus:** Discord
- **Stimulus:** The voice connection of the bot ends.
- **Environment:** An allowed user is in the voice channel.
- **Artifact:** Voice client: bot watchdog
- **Response:** The voice client joins again every VOICE_REJOIN (10 s) and logs each try.
- **Response measure:** Interval between tries = VOICE_REJOIN (10 s)
- **Related ADR:** —
- **Verification (test):** **MISSING:** no automatic test. `test_voice_presence_joins_for_allowed_users_and_leaves_when_empty` covers only the presence.

## QAS-009 — Request from another machine

- **Quality attribute:** Security
- **Source of stimulus:** A program on another machine in the network
- **Stimulus:** Sends a request to the port SERVER_PORT (38444) of the target machine.
- **Environment:** The Claude server listens only on `127.0.0.1`, with no authentication (REQ-151). The Agent Broker authenticates the clients.
- **Artifact:** Claude server: API
- **Response:** The request does not reach the Claude server.
- **Response measure:** Requests from another machine that have an effect = 0
- **Related ADR:** [ADR-20261115-service_split](adr/ADR-20261115-service_split.md)
- **Verification (test):** **MISSING:** a test of the listen address.

## QAS-010 — Identity of the Agent Broker

- **Quality attribute:** Security
- **Source of stimulus:** A program in the network
- **Stimulus:** Answers a connection of the voice client with a certificate that is not the certificate of the Agent Broker.
- **Environment:** Normal operation.
- **Artifact:** Voice client: server layer and the client library of the Agent Broker
- **Response:** The client stops the connection and sends no credentials.
- **Response measure:** Connections accepted with another certificate = 0
- **Related ADR:** [ADR-20261115-service_split](adr/ADR-20261115-service_split.md)
- **Verification (test):** **MISSING:** a test with another certificate.

## QAS-011 — Secrets

- **Quality attribute:** Security
- **Source of stimulus:** The system
- **Stimulus:** Uses a secret: a token or a password.
- **Environment:** Normal operation, all log levels.
- **Artifact:** All containers; common: vault
- **Response:** The system gets the secret only from the vault. It does not write the secret to the repository, to a log or to Discord.
- **Response measure:** Secret values in the repository, the logs and the Discord channels = 0
- **Related ADR:** —
- **Verification (test):** `test_git_credential_helper`. **MISSING:** a test that checks the log lines for secret values.

## QAS-012 — New client

- **Quality attribute:** Modifiability
- **Source of stimulus:** The owner
- **Stimulus:** Adds a new client, e.g. a phone app or a RAG client.
- **Environment:** Development.
- **Artifact:** Claude server; the Agent Broker
- **Response:** The new client uses the Agent Broker with its client library and its message schema. The Claude server does not change.
- **Response measure:** Changes in the Claude server = 0
- **Related ADR:** [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md), [ADR-20261115-service_split](adr/ADR-20261115-service_split.md)
- **Verification (test):** Review. The command-line mode is a second client that needed no change of the server.

## QAS-013 — Tests without Discord and secrets

- **Quality attribute:** Testability
- **Source of stimulus:** CI
- **Stimulus:** Runs the tests of the components.
- **Environment:** GitHub Actions, without Discord, audio libraries or secrets.
- **Artifact:** Claude server; voice client: server layer and command-line mode; common
- **Response:** The tests run against a fake SDK client, a fake server and fake secrets.
- **Response measure:** Tests that need Discord, audio or secrets in CI = 0
- **Related ADR:** [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md)
- **Verification (test):** CI workflow `tests.yml`; `test_scripted_conversation`, `test_cli_loads_no_discord_and_no_audio_library`

## QAS-014 — Silence detection

- **Quality attribute:** Performance (correct end of an utterance)
- **Source of stimulus:** The user, in a moving car
- **Stimulus:** Speaks a command in car noise, with pauses of up to SAMPLE_PAUSE (2.4 s). Or only car noise comes.
- **Environment:** The reference samples: car noise (Prius, 6 s), FLEURS speech in English and Polish, their mixes at a signal-to-noise ratio of 20, 10, 5 and 0 dB, and speech with pauses of 1.0, 2.0 and 2.4 s.
- **Artifact:** Voice client: segmenter with the provider `silero` and voice activity detection
- **Response:** The voice client finds the speech, keeps the pauses inside the utterance, ends the utterance after SILENCE_TIMEOUT (2500 ms) and cuts the audio after the last speech.
- **Response measure:**
  - Noise only (24 s): frames marked as speech ≤ NOISE_SPEECH_MAX (1%), and 0 utterances.
  - A pause of up to SAMPLE_PAUSE (2.4 s) splits 0 utterances.
  - At a signal-to-noise ratio of 5 dB or more: the detected end of speech is within END_TOLERANCE of the reference end.
  - The audio of the utterance ends POST_SPEECH_AUDIO (150 ms) after the detected end of speech.
- **Related ADR:** [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md)
- **Verification (test):** `test_qas_014_silence_detection` (target machine).

## QAS-015 — Start time

- **Quality attribute:** Availability
- **Source of stimulus:** Docker
- **Stimulus:** Starts the voice client.
- **Environment:** The model files are present.
- **Artifact:** Voice client: engines
- **Response:** The voice client loads all its models: the voices and the voice activity detection model (REQ-006). The speech recognition models are in the audio service.
- **Response measure:** Time from the start of the process to the end of the model load ≤ START_MAX (60 s)
- **Related ADR:** [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md), [ADR-20261115-service_split](adr/ADR-20261115-service_split.md)
- **Verification (test):** `test_qas_015_start_time` (target machine).

---

## Scenario register

| ID | Attribute | Measure | ADR | Test |
| :-: | :-: | :-: | :-: | :-: |
| QAS-001 | Performance | ≤ SPEECH_TO_COMMAND_MAX (2 s) | ADR-20261027-move_to_nuc15, ADR-20261115-service_split | target machine |
| QAS-002 | Performance | ≤ REPLY_TO_SPEECH_MAX (0.5 s) | ADR-20261027-move_to_nuc15 | target machine |
| QAS-003 | Performance | ≤ EVENT_PUSH_MAX (0.5 s) | — | **MISSING** |
| QAS-004 | Reliability | 1 run | ADR-20261003-server_client_split | yes |
| QAS-005 | Availability | backoff, limit | — | yes |
| QAS-006 | Availability | restart at SILENCE_RESTART (3600 s) | — | yes |
| QAS-007 | Availability | RECONNECT_INTERVAL (5 s), 1 replay | ADR-20261003-server_client_split | yes |
| QAS-008 | Availability | VOICE_REJOIN (10 s) | — | **MISSING** |
| QAS-009 | Security | 0 effects | ADR-20261115-service_split | **MISSING** |
| QAS-010 | Security | 0 accepted | ADR-20261115-service_split | **MISSING** |
| QAS-011 | Security | 0 secret values | — | partial |
| QAS-012 | Modifiability | 0 server changes | ADR-20261003-server_client_split, ADR-20261115-service_split | review |
| QAS-013 | Testability | 0 such tests in CI | ADR-20261003-server_client_split | yes |
| QAS-014 | Performance | NOISE_SPEECH_MAX (1%), 0 splits, END_TOLERANCE | ADR-20261027-move_to_nuc15 | target machine |
| QAS-015 | Availability | ≤ START_MAX (60 s) | ADR-20261027-move_to_nuc15, ADR-20261115-service_split | target machine |

## Default values

| Name | Default | Unit | Configuration key | Meaning |
| --- | --- | --- | --- | --- |
| SPEECH_TO_COMMAND_MAX | 2 | s | — | Maximum time from the end of an utterance to the send of the command |
| SAMPLE_SPEECH_LENGTH | 30 | s | — | Speech in the long test utterance of QAS-001 |
| SAMPLE_SPEECH_SHORT | 10 | s | — | Speech in the short test utterance of QAS-001 |
| REPLY_TO_SPEECH_MAX | 0.5 | s | — | Maximum time from the receipt of a reply to the start of speech |
| SAMPLE_REPLY_WORDS | 200 | words | — | Length of the test reply of QAS-002 |
| SAMPLE_SENTENCE_WORDS | 30 | words | — | Maximum length of the first sentence of the test reply of QAS-002 |
| EVENT_PUSH_MAX | 0.5 | s | — | Maximum time from an SDK event to the receipt by the client |
| NOISE_SPEECH_MAX | 1 | % | — | Maximum share of noise frames marked as speech |
| SAMPLE_PAUSE | 2.4 | s | — | Longest pause inside the test utterances of QAS-014 |
| END_TOLERANCE | **MISSING** | ms | — | Maximum error of the detected end of speech; set after the first target test |
| START_MAX | 60 | s | — | Maximum time to load all models at start |
| CLAUDE_RESTART_BACKOFF | 1, 5, 30 | s | server `watchdog.claude_restart_backoff_s` | Waits before the resumes after a crash |
| CLAUDE_MAX_RESTARTS | 3 | — | server `watchdog.claude_max_restarts` | Maximum failures in CLAUDE_RESTART_WINDOW |
| CLAUDE_RESTART_WINDOW | 10 | min | — | Time window of CLAUDE_MAX_RESTARTS |
| SILENCE_RESTART | 3600 | s | server `claude.silence_restart_s` | Time without SDK events that restarts the server |
| RECONNECT_INTERVAL | 5 | s | client `server.reconnect_s` | Interval of the reconnect tries |
| VOICE_REJOIN | 10 | s | client `watchdog.voice_rejoin_s` | Interval of the voice rejoin tries |
