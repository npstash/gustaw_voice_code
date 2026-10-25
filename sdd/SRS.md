# Software Requirements Specification (SRS) — Voice Code

The required behaviour of Voice Code. The containers are the **voice client** (the Discord bot) and the **Claude server**. See [DESIGN.md](DESIGN.md), section 4. A requirement for "the system" applies to both.

**Requirement format:** EARS

Values are uppercase names. Their defaults are in [Default values](#default-values), or in the document that the table names.

---

## 1. Audio

### 1.1 Languages

#### REQ-001 — Supported languages

The system shall support the languages in SUPPORTED_LANGUAGES.

#### REQ-002 — Language of a reply

When a reply is complete, the Claude server shall give the reply the language that it detects in the reply text.

#### REQ-003 — Uncertain language

If the confidence of the language detection is less than LANGUAGE_THRESHOLD, then the Claude server shall keep the current language.

#### REQ-004 — Language at session start

When a Claude session starts, the Claude server shall set the current language to DEFAULT_LANGUAGE.

#### REQ-005 — Change of language

The voice client shall not detect or change the language of a command. Claude changes the language of its replies.

- Given: the language is English · When: the user asks in English for Polish replies · Then: the next reply is in Polish

#### REQ-006 — One language in memory

Where LANGUAGE_MODE is `single`, the voice client shall keep the speech models of one language in memory at a time.

#### REQ-007 — Multilingual models

Where LANGUAGE_MODE is `multilingual`, the voice client shall detect the language of speech automatically and keep a voice for each language.

#### REQ-008 — Models of a reply language

When a reply has a language that the loaded models do not cover, the voice client shall load the models of that language before it speaks the reply.

#### REQ-009 — No recording during a model change

While the voice client loads the models of another language, the voice client shall not record speech.

#### REQ-010 — Language at start

When the voice client starts, the voice client shall load the models of DEFAULT_LANGUAGE.

### 1.2 Audio input

#### REQ-011 — Join the voice channel

When an allowed user enters the voice channel, the voice client shall join the voice channel.

#### REQ-012 — Leave the voice channel

When no user is in the voice channel, the voice client shall leave the voice channel. Other bots do not count as users.

#### REQ-013 — Allowed users

The voice client shall accept speech and commands only from the users in ALLOWED_USERS. The value `*` allows all users.

#### REQ-014 — Recording state

The voice client shall record speech only in the Listening state.

#### REQ-015 — End of an utterance

The voice client shall end an utterance at the first of these events: no audio packet for PACKET_GAP, or no speech for SILENCE_TIMEOUT.

#### REQ-016 — Maximum length of an utterance

When an utterance reaches MAX_UTTERANCE, the voice client shall end the utterance. The time starts at the first speech after a pause.

#### REQ-017 — Noise

If an utterance has less than MIN_UTTERANCE of speech, then the voice client shall discard it. Non-speech at the end does not count.

#### REQ-018 — Audio before the first speech

The voice client shall keep PRE_SPEECH_AUDIO of audio before the first speech of an utterance.

#### REQ-019 — New utterance

When an utterance ends, or the guard discards an input, the voice client shall start the next utterance with a new time.

#### REQ-020 — Local transcription

The voice client shall transcribe each utterance on the local machine.

#### REQ-021 — Guard phrase

Where GUARD_ENABLED is true, the voice client shall accept a transcription only if it ends with GUARD_PHRASE. Case, spaces and punctuation at the end do not count.

#### REQ-022 — Remove the guard phrase

When a transcription ends with GUARD_PHRASE, the voice client shall remove the phrase before it sends the command.

#### REQ-023 — Incomplete input

If GUARD_ENABLED is true and the transcription does not end with GUARD_PHRASE, then the voice client shall discard the input, speak the message "incomplete" and listen again.

#### REQ-024 — No command

If the text of an utterance is empty after processing, then the voice client shall speak the message "no command" and listen again.

#### REQ-025 — Send a spoken command

When an utterance gives a command text, the voice client shall send the text to the Claude server with the mode `voice`.

#### REQ-026 — No recording during work

While Claude works on a command, the voice client shall not record speech.

#### REQ-027 — Send only when idle

The voice client shall send a command only when the Claude server reports the state `idle`.

#### REQ-028 — Stopped Claude

If the Claude server reports the state `stopped`, then the voice client shall wait up to STOPPED_WAIT, then speak the message "stopped".

### 1.3 Audio output

#### REQ-029 — Sound at the start of listening

When the voice client starts to listen, the voice client shall play sound 1.

#### REQ-030 — Sound at the end of an utterance

When the voice client ends an utterance and starts to process it, the voice client shall play sound 2.

#### REQ-031 — Sound for an accepted command

When the Claude server accepts a spoken command, the voice client shall play sound 3.

#### REQ-032 — Different sounds

The voice client shall make sounds 1, 2 and 3 different from each other.

#### REQ-033 — Speak the reply

When a reply comes, the voice client shall speak the full reply. It shall not shorten a reply.

#### REQ-034 — Speak the notices

When a notice comes, the voice client shall speak the notice.

#### REQ-035 — Commands of other clients

The voice client shall speak the replies and the notices also for commands from other clients.

#### REQ-036 — Not in the voice channel

While the voice client is not in the voice channel, the voice client shall not speak and shall not keep replies or notices for later.

#### REQ-037 — Status cues

While Claude works, the voice client shall speak the latest status every NARRATION_INTERVAL. It shall not speak older statuses.

#### REQ-038 — Status on demand

When the user speaks while Claude works, the voice client shall speak the latest status at once, without sound 1, a maximum of one time in STATUS_COOLDOWN.

#### REQ-039 — Interval after a cue

When a status cue plays, the voice client shall start the NARRATION_INTERVAL again.

#### REQ-040 — Server errors as status

When a log event of level ERROR comes from the Claude server, the voice client shall use it as a status for the cues. It shall never speak log events of other levels.

#### REQ-041 — Reply after a cue

If a status cue plays when a reply comes, then the voice client shall speak the reply after the cue ends.

#### REQ-042 — Server not reachable

When the Claude server becomes not reachable, the voice client shall speak the message "unreachable" one time.

#### REQ-043 — Other failure messages

If a command cannot go to Claude, then the voice client shall speak the reason: "busy", "stopped" or "failed". If Claude gives an empty reply, it shall speak "empty reply".

#### REQ-044 — Language of the messages

The voice client shall speak its own messages in the current language. The texts are in [DESIGN.md](DESIGN.md), section 8.4.

## 2. Text interaction

### 2.1 Typed commands

#### REQ-045 — Typed command

When an allowed user writes a message in the text channel, the voice client shall send the message to the Claude server as a command. Audio processing does not apply.

#### REQ-046 — Mode of a typed command

The voice client shall send a typed command with the mode TYPED_MODE. A change of TYPED_MODE applies to the next command.

#### REQ-047 — Typed command outside Listening

If a typed message comes in a state other than Listening, then the voice client shall log the message and discard it.

#### REQ-048 — Accepted typed command

When the Claude server accepts a typed command, the voice client shall add the reaction 👍 to the message.

#### REQ-049 — Refused typed command

If the Claude server does not accept a typed command, then the voice client shall add no reaction and speak the reason.

#### REQ-050 — Reply as text

When a reply comes, the voice client shall write the reply into the text channel, also when it is not in the voice channel.

#### REQ-051 — Long reply

If a reply is longer than DISCORD_MESSAGE_MAX, then the voice client shall write it in more than one message.

#### REQ-052 — Only replies in the text channel

The voice client shall write only replies into the text channel.

#### REQ-053 — Always on

The voice client shall always accept typed commands.

#### REQ-139 — Text chat of the voice channel

The voice client shall not read and not write the text chat of the voice channel.

### 2.2 Command channel

#### REQ-054 — Users of the command channel

The voice client shall accept commands in the command channel only from the users in ALLOWED_USERS.

#### REQ-055 — Numbered commands

The voice client shall end each output in the command channel with the numbered list of the available commands.

#### REQ-056 — No status header

The voice client shall not show a status at the top of an output. The Status command gives the status.

#### REQ-057 — Status

When the user selects Status, the voice client shall show the status of the voice client and of the Claude server. See UI-02.

#### REQ-058 — Start Claude

When the user selects Start Claude, the Claude server shall open the Claude session and resume the saved session.

#### REQ-059 — Stop Claude

When the user selects Stop Claude, the Claude server shall interrupt the running command, then close the Claude session.

#### REQ-060 — Restart Claude

When the user selects Restart Claude, the Claude server shall stop the Claude session, then start it.

#### REQ-061 — Restart bot

When the user selects Restart bot, the voice client shall send its answer, then end with RESTART_EXIT_CODE.

#### REQ-062 — Restart server

When the user selects Restart server, the Claude server shall end with RESTART_EXIT_CODE.

#### REQ-063 — The bot always runs

The voice client shall run while the Claude session is stopped. Start, Stop and Restart Claude act only on the Claude session.

#### REQ-064 — Log levels

When the user sends a component number and a level in the log level menu, the voice client shall apply the level at once and save it in its configuration.

#### REQ-140 — Levels of the server components

When the user sets the level of all server components in the log level menu, the voice client shall set the level of each server component through the server configuration API.

#### REQ-065 — Edit the configuration

When the user sends a parameter number and a value in the configuration menu, the voice client shall check the type of the value and save it in its configuration file. The change applies after Restart bot.

#### REQ-066 — Server configuration

When the user sends a parameter number and a value in the server configuration menu, the voice client shall send the value to the Claude server.

#### REQ-067 — No write of the server configuration

The voice client shall not write the configuration file of the Claude server.

#### REQ-068 — Remote control

The system shall accept remote control only through the command channel and the API of the Claude server.

## 3. Lifecycle

#### REQ-069 — Start at boot

When the machine starts, the system shall start the Claude server and the voice client, also when no user logs in.

#### REQ-070 — Scheduled tasks by hand

The system shall register and remove its start tasks only by scripts that the owner runs by hand. The install script shall show the tasks before it registers them.

#### REQ-071 — Latest code at start

When a launcher starts its container, the launcher shall first get the latest `main` of the clone.

#### REQ-072 — Failed update

If the launcher cannot get the latest `main`, then the launcher shall log the error and start the current code.

#### REQ-073 — Exit codes

When a container stops, the launcher shall stop at exit code 0, start again at once at RESTART_EXIT_CODE, and start again after CRASH_RESTART_DELAY at other codes.

#### REQ-074 — Manual restart

The system shall apply new code, a changed configuration file and changed secrets only at a restart. A push to `main` does not restart a container.

#### REQ-075 — Launcher output

The launcher shall show its steps and the commit of the code on the console and in the launcher log.

#### REQ-076 — Dependency versions

The system shall not change a dependency version automatically. The owner changes a pin by hand.

## 4. Administration and maintenance

### 4.1 Model downloader

#### REQ-077 — Check the models at start

When the voice client starts, the voice client shall check each model file that its configuration uses. Where LANGUAGE_MODE is `single`, this includes the models of all languages.

#### REQ-078 — Complete file

If a model file has the size that the server gives, and the correct SHA-256 when the configuration gives one, then the voice client shall not download it again.

#### REQ-079 — Download

If a model file is missing or incomplete, then the voice client shall download it to a temporary file and rename it when it is complete.

#### REQ-080 — Continue and retry

If a download stops, then the voice client shall continue the partial file and try a maximum of DOWNLOAD_ATTEMPTS times.

#### REQ-081 — Download progress

While the voice client downloads a model file, the voice client shall log the progress.

### 4.2 Logs

#### REQ-082 — Log line

The system shall write each log line with the time, the level, the component and the message.

#### REQ-083 — Level of each component

The system shall have one log level for each component. The default is LOG_LEVEL for the voice client and SERVER_LOG_LEVEL for the Claude server.

#### REQ-141 — All levels in the log files

The system shall write all lines, at all levels, to the log files. The level of a component selects only the lines that go out of the container.

#### REQ-084 — Content of INFO

The system shall log at INFO the results that the user sees and the lifecycle changes: commands, replies, notices, status texts, starts, stops, connections, joins and leaves.

#### REQ-085 — Content of DEBUG

The system shall log at DEBUG the frequent lines that only show activity: utterances, discarded noise, transcriptions, guard discards, spoken messages, status cues, present model files, health lines.

#### REQ-086 — Unexpected error

If an unexpected error occurs, then the container shall write the error with its traceback to its log file before it stops.

#### REQ-087 — Voice client log

The voice client shall write all its lines to its log file, and the lines at or above the level of each component to the log channel.

#### REQ-088 — Log channel messages

The voice client shall group log lines into messages of up to DISCORD_MESSAGE_MAX and send a maximum of one message in LOG_SEND_INTERVAL.

#### REQ-089 — Lines before the connection

When the voice client connects to Discord, the voice client shall send the last LOG_BUFFER_LINES lines from before the connection to the log channel.

#### REQ-090 — Server log

The Claude server shall write all its lines to its log file.

#### REQ-091 — Server log lines to the clients

The Claude server shall send each line at or above the level of its component to the clients as a log event.

#### REQ-142 — Rate of log events

The Claude server shall send a maximum of LOG_EVENT_RATE log events in each second. The next event that goes out shall give the number of dropped lines.

#### REQ-143 — Server lines in the log channel

When a log event comes, the voice client shall write it only into the log channel, as the component `server`. The levels of the voice client shall not filter these lines.

#### REQ-092 — Log file size

The system shall start a new log file at LOG_FILE_SIZE and keep LOG_FILE_COUNT old files.

#### REQ-093 — Health line

The system shall write a health line at DEBUG every HEARTBEAT. The voice client line shows the voice connection, the server connection, the state and the free memory.

#### REQ-094 — Approvals and slash commands

The Claude server shall log at INFO each approved action and each slash command.

### 4.3 Command-line mode

#### REQ-095 — Command-line entry point

The voice client shall have a command-line mode that loads no Discord library, no audio library and no model.

#### REQ-096 — Commands from standard input

In the command-line mode, the voice client shall read one command from each line of standard input and send it with the mode `text`.

#### REQ-097 — One command at a time

In the command-line mode, the voice client shall wait for the end of each command before it sends the next command.

#### REQ-098 — Print the events

In the command-line mode, the voice client shall print each server event as the event type and its JSON body.

#### REQ-099 — No maintenance in the command-line mode

In the command-line mode, the voice client shall give no maintenance channels, no configuration changes and no log output.

#### REQ-100 — Live server

In the command-line mode, the voice client shall connect to a live server with the configuration, the credentials and the certificate of the voice client.

### 4.4 Configuration

#### REQ-101 — One configuration file

The system shall have one configuration file for each container. The owner can edit it by hand.

#### REQ-102 — Read at start

The voice client shall read its configuration file only at start.

#### REQ-103 — Comments stay

When a menu changes the configuration file, the system shall keep the comments of the file.

#### REQ-104 — No secrets in the configuration

The system shall keep no secrets in the configuration files. The files give the names of vault entries.

#### REQ-105 — Secrets from the vault

The system shall get each secret only from the vault of the repository, with no fallback.

#### REQ-106 — Read the server configuration

When a client asks for the server configuration, the Claude server shall give all values, or one value.

#### REQ-107 — Set a server configuration value

When a client sets a server configuration value, the Claude server shall apply the value at once and save it to its configuration file.

#### REQ-108 — Value that needs a restart

If a value applies only at restart, then the Claude server shall save it and answer "applies at restart". These are `listen`, `credentials`, `claude.repo_path`, `claude.git_credentials` and `claude.permission_mode`.

## 5. AI agent

### 5.1 Claude session

#### REQ-109 — One persistent session

The Claude server shall keep one Claude Code session open and send all commands to it.

#### REQ-110 — One command at a time

The Claude server shall run one command at a time and accept a new command only in the state `idle`.

#### REQ-111 — Resume after a start

When the Claude server starts, the Claude server shall resume the saved Claude session.

#### REQ-112 — Failed resume

If the resume fails, then the Claude server shall start a new session, send a notice and log a WARNING. If a command was open, it shall send the command to the new session.

#### REQ-113 — Working repository

The Claude server shall run Claude on CLAUDE_REPO. CLAUDE_REPO must not be in the clone of the system.

#### REQ-114 — Model and effort

The Claude server shall start the session with the model CLAUDE_MODEL and the effort CLAUDE_EFFORT.

#### REQ-115 — Mode of a command

The Claude server shall accept a command with the mode `voice` or `text`. A command without a mode is a `text` command.

#### REQ-116 — Voice mode for Claude

When a voice command comes, the Claude server shall put VOICE_MODE_PREFIX before the text of the command.

#### REQ-117 — Clarifying questions

The Claude server shall make Claude ask clarifying questions in the reply text. The user answers with the next command.

#### REQ-118 — No time limit

The Claude server shall give a command no time limit while Claude sends events.

#### REQ-119 — Status

While Claude works, the Claude server shall send a status each time the status text changes. The text names the tool action, or gives the first STATUS_WORDS words of the current text block.

#### REQ-120 — Lifecycle notices

When the Claude session starts, resumes, is new, stops, crashes or is interrupted, the Claude server shall send a notice of kind `lifecycle`.

#### REQ-121 — Git push

When Claude uses git in CLAUDE_REPO, the system shall give git the GitHub token from the vault entry CLAUDE_GIT_CREDENTIALS. The log shall show only the entry name.

#### REQ-122 — Claude login

The Claude server shall log in to Claude with the long-lived token from the vault.

#### REQ-123 — No token check

The system shall not check the validity of tokens. A failure shows when a token is used.

### 5.2 Permissions

#### REQ-124 — Permission mode

The Claude server shall run Claude in the permission mode PERMISSION_MODE.

#### REQ-125 — Approve each prompt

When Claude asks for a permission, the Claude server shall allow the action and log it. A client never sees a permission prompt.

### 5.3 Command results

#### REQ-126 — Reply

When a command ends with success, the Claude server shall send a reply with the command ID, the message and the language.

#### REQ-127 — Failed command

If a command ends with an error result, then the Claude server shall send a notice of kind `command_failed` with the error text. It shall not wait and not retry. Examples: usage limit, spend limit, login expired, low credit, context too long.

#### REQ-128 — Expired login

If Claude reports an authentication failure, then the Claude server shall send a `command_failed` notice with the text "Claude login expired".

#### REQ-129 — Interrupted command

When a command is interrupted, the Claude server shall send a notice of kind `lifecycle`.

#### REQ-130 — Command open at a crash

If Claude Code ends while a command is open, then the Claude server shall send a `command_failed` notice for the command.

#### REQ-131 — Result without a command

If a result comes and no command is open, then the Claude server shall log the result and not send it to the clients.

### 5.4 Slash commands

#### REQ-132 — Slash command syntax

The Claude server shall treat a text that starts with `/name args` or `/claude name args` as a slash command. The prefix `/claude` is removed.

#### REQ-133 — No voice-mode prefix

The Claude server shall send a slash command to Claude Code without VOICE_MODE_PREFIX, in each mode.

#### REQ-134 — Unknown slash command

If the session does not know the name of a slash command, then the Claude server shall not send it and reply "Unknown command /name". Without a list of names, it shall send each slash command.

#### REQ-135 — Reply of a slash command

When a slash command ends, the Claude server shall reply with the output of the command in English, or "Done." if there is no output.

#### REQ-136 — Keep the model and the effort

When Claude Code confirms a change by `/model` or `/effort`, the Claude server shall save the value as CLAUDE_MODEL or CLAUDE_EFFORT.

#### REQ-137 — New session after /clear

When `/clear` starts a new session, the Claude server shall save the new session ID.

#### REQ-138 — Slash commands are typed

The voice client shall not interpret the text of a command and shall register no Discord commands. Slash commands are typed only.

---

## User interface

The same views apply to the Discord realization and to a future app on a desktop or a phone.

Principles:

- Each view has one purpose.
- Each action gets feedback: a sound, a reaction, a spoken message or a text.
- A spoken or a typed answer is enough for each action. Do not depend on a screen while the user drives.
- A menu gives numbered actions. A touch, a key or a typed number selects an action. In a submenu, Back (`0`) is the first entry.
- An error tells the reason in one short sentence.

### UI-01 — Conversation

- **Purpose:** Give commands to Claude and get the replies, by voice or by text.
- **Shows:** The replies as text (REQ-050, REQ-051).
- **Actions:**
  - Speak a command → sounds 2 and 3, status cues, spoken reply (REQ-025 to REQ-041).
  - Type a command → reaction, spoken and written reply (REQ-045 to REQ-049).
  - Speak while Claude works → the latest status (REQ-038).
- **Feedback:** Sounds 1 to 3 (REQ-029 to REQ-031), the reaction 👍 (REQ-048), spoken messages (REQ-042 to REQ-044).
- **Realization:** The Discord voice channel for speech, and a Discord text channel for typed commands and replies. The text chat of the voice channel is not used (REQ-139). In an app: a conversation screen with a microphone button and a reply list.

### UI-02 — Commands

- **Purpose:** Control and maintain the system.
- **Shows:** The output of the last command, then the numbered list of commands (REQ-055). No status header (REQ-056).
- **Actions:**

  | No. | Command | Requirements |
  | --- | --- | --- |
  | 1 | Status: voice client (uptime, commit, voice connection, state, free memory, model files, log levels) and Claude server (uptime, commit, session state and ID, current command, connection) | REQ-057 |
  | 2 | Start Claude | REQ-058 |
  | 3 | Stop Claude | REQ-059 |
  | 4 | Restart Claude | REQ-060 |
  | 5 | Restart bot | REQ-061 |
  | 6 | Restart server | REQ-062 |
  | 7 | Log levels: send `[number] [level]`; one entry for all voice client components, one for all server components | REQ-064, REQ-140 |
  | 8 | Edit configuration: send `[number] [value]`; a list is comma-separated; `0` goes back | REQ-065 |
  | 9 | Server configuration: send `[number] [value]` | REQ-066, REQ-107, REQ-108 |

- **Feedback:** The answer of the command in text. "applies at restart" for a value that needs a restart.
- **Realization:** The Discord command channel. In an app: a maintenance screen with a list of actions and a form for each value.

### UI-03 — Log

- **Purpose:** Follow what the system does, for troubleshooting.
- **Shows:** The log lines of the voice client and of the Claude server, at the levels of their components (REQ-087, REQ-091, REQ-143).
- **Actions:** None. The levels change in UI-02.
- **Feedback:** —
- **Realization:** The Discord log channel. In an app: a log screen with a level filter.

### UI-04 — Command line

- **Purpose:** Test the connection to the Claude server without Discord and without audio.
- **Shows:** Each server event as its type and JSON body (REQ-098).
- **Actions:** Type one command on each line (REQ-096).
- **Feedback:** The events of the server.
- **Realization:** `run.bat cli` or `run.sh cli` of the voice client.

---

## Default values

| Name | Default | Unit | Configuration key | Meaning |
| --- | --- | --- | --- | --- |
| SUPPORTED_LANGUAGES | `en`, `pl` | — | server `language.supported` | Languages of the system |
| DEFAULT_LANGUAGE | `en` | — | client and server `language.default` | Language at start and at session start |
| LANGUAGE_THRESHOLD | 0.70 | — | server `language.threshold` | Minimum confidence of the reply language detection |
| LANGUAGE_MODE | `single` | — | client `language.mode` | `single` or `multilingual` models |
| ALLOWED_USERS | the owner | Discord user IDs | client `discord.allowed_user_ids` | Users that the voice client accepts; `*` for all |
| PACKET_GAP | 2000 | ms | client `segmenter.packet_gap_ms` | Time without audio packets that ends an utterance |
| SILENCE_TIMEOUT | 2000 | ms | client `segmenter.silence_timeout_ms` | Time without speech that ends an utterance |
| MAX_UTTERANCE | 90000 | ms | client `segmenter.max_utterance_ms` | Maximum length of an utterance; a safety limit |
| MIN_UTTERANCE | 500 | ms | client `segmenter.min_utterance_ms` | Minimum speech in an utterance |
| PRE_SPEECH_AUDIO | 300 | ms | — | Audio kept before the first speech |
| GUARD_ENABLED | false | — | client `guard.enabled` | Guard on or off |
| GUARD_PHRASE | `do it` | — | client `guard.phrase` | The phrase that must end a spoken command |
| STOPPED_WAIT | 10 | s | — | Wait time while the server reports `stopped` |
| NARRATION_INTERVAL | 15 | s | client `feedback.narration_interval_s` | Interval of the automatic status cues |
| STATUS_COOLDOWN | 10 | s | client `feedback.status_cooldown_s` | Minimum time between two status cues on demand |
| TYPED_MODE | `text` | — | client `discord.typed_mode` | Mode of a typed command |
| DISCORD_MESSAGE_MAX | 2000 | characters | — | Maximum length of one Discord message |
| RESTART_EXIT_CODE | 3 | — | — | Exit code that requests a restart |
| CRASH_RESTART_DELAY | 10 | s | — | Wait before a start after a crash |
| DOWNLOAD_ATTEMPTS | 3 | — | — | Tries of each model file |
| LOG_LEVEL | INFO | — | client `logging.levels.[component]` | Default log level of each voice client component |
| SERVER_LOG_LEVEL | ERROR | — | server `logging.levels.[component]` | Default log level of each server component |
| LOG_EVENT_RATE | 20 | events/s | — | Maximum log events that the server sends in each second |
| LOG_SEND_INTERVAL | 2 | s | — | Minimum time between two messages in the log channel |
| LOG_BUFFER_LINES | 500 | lines | — | Lines kept before the Discord connection |
| LOG_FILE_SIZE | 5 | MB | — | Size of a log file before a new file starts |
| LOG_FILE_COUNT | 5 | files | — | Old log files kept |
| HEARTBEAT | 60 | s | client and server `watchdog.heartbeat_s` | Interval of the health line |
| CLAUDE_REPO | — | path | server `claude.repo_path` | The repository that Claude works on |
| CLAUDE_MODEL | `opus` | — | server `claude.model` | Model of the Claude session |
| CLAUDE_EFFORT | `medium` | — | server `claude.effort` | Effort of the Claude session |
| VOICE_MODE_PREFIX | `[Voice mode] This command was spoken. The reply will be spoken.` | — | server `claude.voice_mode_prefix` | Line before the text of a voice command |
| STATUS_WORDS | 6 | words | — | Words of a text block in a status |
| CLAUDE_GIT_CREDENTIALS | — | vault entry | server `claude.git_credentials` | Vault entry of the GitHub token |
| PERMISSION_MODE | `auto` | — | server `claude.permission_mode` | Permission mode of Claude Code |
