# Design — Voice Code

The full view of the architecture. This is the source of truth for the intended architecture. For the reasons, see the ADRs and the [ADL](ADL.md). The structure follows the C4 model, levels 1 to 3.

Diagrams are Mermaid `flowchart` with C4 conventions. Values are uppercase names. Their defaults are in [Default values](#12-default-values), in [SRS.md](SRS.md#default-values) or in [QAS.md](QAS.md#default-values).

## 1. Overview

Voice Code lets the owner speak to Claude Code while driving and hear the result. A Discord bot transcribes the speech and sends the text to a server that keeps one Claude Code session. The bot speaks the reply in the voice channel.

## 2. Architectural drivers

- Functional requirements: [SRS.md](SRS.md). Main features: audio input and output (1), text interaction (2), lifecycle (3), administration (4), AI agent (5).
- Quality attributes: [QAS.md](QAS.md). Main drivers: time from speech to command (QAS-001), time from reply to speech (QAS-002), push of server events (QAS-003), recovery (QAS-004 to QAS-008), security of the API (QAS-009 to QAS-011), new clients without server changes (QAS-012).
- Constraints:
  - All components are free. Discord and the Claude service are the only remote services for the conversation. GitHub and Hugging Face are used only for git and for model downloads.
  - The target platform is Windows. Python 3.12 or later.
  - The target machine is small (section 9.1). The CPU has no AVX.
  - Claude Code runs only through the Claude Agent SDK for Python, never by UI automation.
  - pip installs all dependencies. Claude Code is the only external program, and the SDK wheel bundles it.

## 3. System context (C4 level 1)

System boundary: the Claude server, the voice client and the Claude Code process are inside the system. The vault of the repository, the working repository and the Windows Task Scheduler are outside.

```mermaid
flowchart TD
    O["Owner<br/><i>person, Discord app on the phone</i>"]
    D["Discord<br/><i>external system</i>"]
    S["Voice Code<br/><i>this system</i>"]
    A["Claude service<br/><i>external system, Anthropic</i>"]
    G["GitHub<br/><i>external system</i>"]
    H["Hugging Face<br/><i>external system</i>"]
    V[("Vault<br/><i>repository tool</i>")]
    R[("Working repository<br/><i>git clone</i>")]
    T["Task Scheduler<br/><i>Windows</i>"]
    P["Phone app<br/><i>future client</i>"]

    O -->|speaks, types, reads, listens| D
    D <-->|voice and text, Discord gateway| S
    S -->|prompts, HTTPS| A
    S -->|reads and changes files, runs git| R
    R -->|git push, HTTPS| G
    S -->|downloads models, HTTPS| H
    S -->|reads secrets| V
    T -->|starts at boot| S
    P -.->|HTTPS API through Tailscale| S
```

- **Owner:** The only user. Speaks and types in Discord. Maintains the system through the Discord text channels.
- **Discord:** Carries the voice channel, the text channel, the log channel and the command channel.
- **Claude service:** The model behind Claude Code.
- **GitHub:** The remote of the working repository.
- **Hugging Face:** The source of the speech and repair models.
- **Vault:** The secrets. See [shared/tools/auth](../../../shared/tools/auth/README.md).
- **Working repository:** The repository that Claude works on (CLAUDE_REPO).
- **Task Scheduler:** Starts the launchers at boot.
- **Phone app:** A future client. It is not implemented.

## 4. Containers (C4 level 2)

```mermaid
flowchart TD
    D["Discord"]
    subgraph S["Voice Code"]
        VC["Voice client<br/><i>Python, Pycord, whisper.cpp, Piper</i><br/>component discord_voice_code"]
        CS["Claude server<br/><i>Python, aiohttp, Claude Agent SDK</i><br/>component claude_code_server"]
        CC["Claude Code<br/><i>native binary, child process</i>"]
        L1["Launcher<br/><i>run.bat, run.sh</i>"]
        L2["Launcher<br/><i>run.bat, run.sh</i>"]
    end
    A["Claude service"]
    R[("Working repository")]

    D <-->|voice, text, Discord gateway| VC
    VC -->|commands, control, HTTPS, basic auth| CS
    CS -->|events, SSE over HTTPS| VC
    CS -->|prompts, events, Agent SDK, stdio| CC
    CC -->|HTTPS| A
    CC -->|files, git| R
    L1 -->|starts, restarts| VC
    L2 -->|starts, restarts| CS
```

| Container | Technology | Responsibility | Folder |
| --- | --- | --- | --- |
| Voice client | Python, Pycord, whisper.cpp, llama.cpp, Piper, aiohttp | All audio work: capture, segmentation, transcription, guard, repair, speech. Typed commands. The Discord maintenance channels. The command-line mode. Checks the allowed users. | [components/discord_voice_code](../components/discord_voice_code/README.md) |
| Claude server | Python, aiohttp, Claude Agent SDK | Owns the Claude Code session. Gives the HTTPS API and the event stream. Contains nothing about audio or Discord. | [components/claude_code_server](../components/claude_code_server/README.md) |
| Claude Code | Native binary, bundled in the SDK wheel | Runs the agent. The SDK starts it as a child process of the Claude server. | — |
| Launcher (one for each process container) | Batch, Bash | Gets the latest commit of the current branch, updates the venv, starts the container in a loop. | `run.bat`, `run.sh` of each component |

- The HTTPS API (section 6.1) is the only interface between the voice client and the Claude server.
- The two containers can run on different machines. Both run on the target machine now.
- Each process container has its own launcher, configuration file, vault location, log file and watchdog.

## 5. Components (C4 level 3)

The component `common` ([components/common](../components/common/README.md)) is a library that both containers install. Section 5.1 describes it. Section 5.2 refers to it.

### 5.1 Claude server

```mermaid
flowchart TD
    C["Clients"]
    subgraph CS["Claude server"]
        API["api<br/><i>HTTPS API, SSE</i>"]
        SES["session<br/><i>Claude session, commands, watchdog</i>"]
        HUB["hub<br/><i>events, last reply</i>"]
        ST["status<br/><i>status texts, approval lines</i>"]
        LANG["language<br/><i>reply language</i>"]
        SL["slash<br/><i>slash command parser</i>"]
        SF["statefile<br/><i>session ID</i>"]
        SET["settings<br/><i>configuration</i>"]
        subgraph COM["common"]
            CFG["config"]
            VLT["vault"]
            LOG["logs"]
            TLS["tls"]
            MSG["messages"]
            SSE["sse"]
        end
    end
    GCH["git_credential<br/><i>helper process</i>"]
    CC["Claude Code"]

    C -->|HTTPS| API
    API --> SES
    API --> HUB
    API --> MSG
    API --> SSE
    SES --> HUB
    SES --> ST
    SES --> LANG
    SES --> SL
    SES --> SF
    SES -->|Agent SDK| CC
    CC -->|git starts it| GCH
    GCH --> VLT
    SET --> CFG
```

| Component | Responsibility |
| --- | --- |
| `api` | The HTTPS API and the event stream. Basic authentication. Checks each message against the schemas. Sends a keep-alive comment every KEEP_ALIVE (15 s). |
| `session` | The Claude session: start, resume, stop, commands, slash commands, permissions. The watchdog: resume after a crash, silence restart (QAS-005, QAS-006). |
| `hub` | Sends events to each subscribed client. Keeps the last reply for REPLY_REPLAY (600 s). Sends the server log lines as `log` events, a maximum of LOG_EVENT_RATE (20 events/s) in each second. |
| `status` | Makes the short status texts from tool use and text blocks. Makes the approval log lines. |
| `language` | Detects the language of each reply with `lingua-language-detector` (REQ-002 to REQ-004). |
| `slash` | Finds a slash command in a command text (REQ-132). |
| `statefile` | Reads and writes the saved session ID. |
| `settings` | The configuration of the server: validators, keys that apply at restart (section 8.5). |
| `git_credential` | The git credential helper of the working repository. Git starts it as a separate process. |
| `app` | Starts the server: configuration, vault, logs, TLS, API, session. Gives the log lines at or above the level of each component to `hub`. Ends with the exit code. |

Components of `common`:

| Component | Responsibility |
| --- | --- |
| `config` | Reads and writes a YAML configuration file. Keeps the comments. Checks the types and the validators. |
| `vault` | Gets secrets from the vault. `FakeSecrets` for tests. |
| `logs` | Log lines with time, level, component and message. The log file gets all levels. One level for each component selects the lines that go out. Log file rotation. |
| `tls` | TLS contexts: the server context, the client context with the committed certificate, the public context with the certificate check of the OS. |
| `certtool` | Makes a new server key pair. Writes the key to the vault. |
| `messages` | Checks each message against the message schema (section 8.3). |
| `sse` | Encodes and decodes Server-Sent Events. |
| `gitinfo` | Uptime, git commit and free memory for the status. |
| `tasks` | PowerShell scripts that register and remove the scheduled tasks. |

### 5.2 Voice client

```mermaid
flowchart TD
    D["Discord"]
    CS["Claude server"]
    subgraph VC["Voice client"]
        BOT["bot<br/><i>states, pipeline, presence, watchdog</i>"]
        subgraph AL["Audio layer"]
            CAP["capture"]
            AUD["audio"]
            SEG["segmenter"]
            ENG["engines<br/><i>Whisper, repair model, Piper</i>"]
            GRD["guard"]
            REP["repair"]
            FB["feedback"]
            SND["sounds"]
            PLAN["plan"]
        end
        subgraph SLY["Server layer"]
            SC["server_client"]
        end
        MEN["menus"]
        LC["logchannel"]
        DL["downloader"]
        CLI["cli"]
        COM["common<br/><i>see 5.1</i>"]
    end

    D -->|audio| CAP
    CAP --> AUD --> SEG --> BOT
    BOT --> ENG
    BOT --> GRD
    BOT --> REP
    BOT --> FB
    FB --> SND
    FB -->|audio| D
    BOT --> SC
    MEN --> SC
    CLI --> SC
    SC -->|HTTPS, SSE| CS
    D -->|command channel| MEN
    LC -->|log channel| D
    DL --> PLAN
    BOT --> COM
```

| Component | Layer | Responsibility |
| --- | --- | --- |
| `bot` | — | The Discord bot: the states Listening, Working and Speaking; the pipeline; the presence in the voice channel; typed commands; the bot watchdog (QAS-008). |
| `capture` | Audio | Receives the audio of each speaker from Pycord. Plays PCM into the voice channel. |
| `audio` | Audio | Converts 48 kHz stereo to 16 kHz mono with soxr, and back for playback. |
| `segmenter` | Audio | Finds the end of each utterance with webrtcvad (REQ-015). One segmenter for each speaker. |
| `engines` | Audio | Whisper (transcription), the repair model and Piper (speech), each behind an interface. Loads and unloads the heavy models. |
| `guard` | Audio | Checks and removes the guard phrase (REQ-021). |
| `repair` | Audio | Optional. Makes the repair prompt and cleans the output. See below. |
| `feedback` | Audio | Spoken output, status cues and spoken messages (REQ-033 to REQ-044). |
| `sounds` | Audio | Makes sounds 1, 2 and 3 in code. |
| `plan` | Audio | Selects the model files of each language (REQ-006 to REQ-010). |
| `server_client` | Server | Commands and their delivery (REQ-027), event stream, reconnect, calls to the server API (QAS-004, QAS-007). |
| `menus` | — | The command channel and its menus (UI-02). |
| `logchannel` | — | Sends the log lines of the voice client and the `log` events of the server to the log channel. Merges similar lines. Drops the lowest level when too many lines wait (REQ-087). |
| `downloader` | — | Downloads the model files. Marks each completed download (REQ-077). |
| `cli` | — | The command-line mode (UI-04). |
| `install_pycord` | — | Installs Pycord from the archive of the pinned commit, with a patch. |
| `settings` | — | The configuration of the voice client: validators, keys that apply at once (section 8.5). |
| `common` | — | See section 5.1. |

- The audio layer and the server layer are separate. Each can be tested by hand without the other.
- The server layer has three inputs: speech through the audio layer, typed commands and the command-line mode.
- Only one heavy model is in memory at a time: load Whisper, transcribe, unload it; load the repair model, repair, unload it. Piper voices stay in memory.

Repair:

- Repair is optional (REPAIR_ENABLED (false)). It is off on the target machine: one repair took 64 s and changed the meaning of the command (2026-10-07).
- Engine: llama.cpp through `llama-cpp-python`. Model: Qwen2.5-0.5B-Instruct, 4-bit Q4_K_M.
- The prompt asks for one cleaned instruction on one line. It fixes misheard technical and git words. It must never add intent. The prompt is in the current language.
- The prompt gets the last REPAIR_CONTEXT_TURNS (3) turns. A turn is one command and its reply, in memory. If the prompt is longer than REPAIR_CONTEXT_TOKENS (2048 tokens), the oldest turns go first.
- The model writes a dash for unusable input. The client changes it to an empty text (REQ-025).
- Without repair, the text after the guard goes to the Claude server.

## 6. Interfaces

### 6.1 Container interfaces

**Claude server: HTTPS API.** Each request needs HTTP basic authentication. Port SERVER_PORT (38443) on SERVER_HOST (`0.0.0.0`). Section 8.3 gives the schema of each message.

| Operation | Description |
| --- | --- |
| `POST /commands` | Body `CommandRequest`. Starts a command. Answer `202` `CommandAccepted`: `accepted`, or `duplicate` for the ID of the last command (runs nothing). `409` `busy` in a state other than `idle`. |
| `GET /events` | SSE stream of `state`, `status`, `reply`, `notice` and `log` events. At each connection: the current `state`, then the last reply if it is not older than REPLY_REPLAY (600 s) and was not sent. Only live events. A keep-alive comment every KEEP_ALIVE (15 s). |
| `GET /status` | `ServerStatus`: uptime, git commit, session state and ID, current command, current language. |
| `POST /session/start` | Opens the Claude session and resumes the saved session. `SessionResult`. |
| `POST /session/stop` | Interrupts the running command, then closes the session. `SessionResult`. |
| `POST /session/restart` | Stop, then start. `SessionResult`. |
| `POST /server/restart` | `RestartResult`, then the server ends with RESTART_EXIT_CODE (3). |
| `GET /config` | `ConfigValues`: all configuration values. The configuration holds no secrets. |
| `GET /config/{key}` | `ConfigValue`: one value. Dotted key, e.g. `claude.model`. |
| `PUT /config/{key}` | Body `ConfigSetRequest`. Applies the value at once and saves it. `ConfigSetResult` with `applied`: `now` or `at_restart`. |
| Errors | `ErrorResponse` with `400`, `401`, `404` or `409`. |

All operations except `GET /events` are stateless REST requests.

**Voice client: Discord.**

| Interface | Description |
| --- | --- |
| Voice channel, audio in | Speech of the allowed users (UI-01). |
| Voice channel, audio out | Sounds, status cues, replies and spoken messages. |
| Text channel | Typed commands in; replies and reactions out (UI-01). Needs the Message Content intent. |
| Text chat of the voice channel | Not used (REQ-139). |
| Command channel | Numbered commands in; answers and menus out (UI-02). |
| Log channel | Log lines out (UI-03). |

**Voice client: command line and launcher.**

| Operation | Description |
| --- | --- |
| `run.bat` / `run.sh` | Starts the bot in the launcher loop. |
| `run.bat cli` / `run.sh cli` | The command-line mode: commands on standard input, events on standard output (UI-04). |
| `run.bat test` / `run.sh test` | Installs the test dependencies and runs the tests. |
| `run.bat native` | Builds the model libraries without AVX (section 9.3). |

**Claude server: launcher.** `run.bat` / `run.sh` start the server in the launcher loop. `test` runs the tests.

**common: launcher.** `test` runs the tests. `cert` makes a new server key pair.

**Claude Code: Claude Agent SDK.** The `session` component uses `ClaudeSDKClient`: connect with the options (working directory, resume, model, effort, permission mode, `can_use_tool`, `disallowed_tools` `AskUserQuestion`, environment with the Claude token, partial messages), send a prompt, receive the messages, interrupt, read the slash commands with `get_server_info`.

**git_credential: git credential protocol.** Git starts the helper with `get`, `store` or `erase`. For `get`, the helper writes the GitHub token from the vault entry CLAUDE_GIT_CREDENTIALS.

### 6.2 Component interfaces

| Component | Interface | Used by |
| --- | --- | --- |
| `api` | aiohttp application with the routes of 6.1 | `app` |
| `session` | Start, stop, restart, run a command, silence check, heartbeat; state | `api`, `app` |
| `hub` | Subscribe, publish, state, status, reply, notice; last reply | `api`, `session` |
| `status` | Status text of a tool, a retry or a stream event; approval line | `session` |
| `language` | Update the reply language from a text; reset to the default | `session` |
| `slash` | Parse a slash command; names from the SDK command list | `session` |
| `statefile` | Read and write the session ID | `session` |
| `settings` (both containers) | Load the configuration; keys that apply at restart; resolve a path | `app`, `bot`, `cli` |
| `git_credential` | Command-line entry point for git | git |
| `config` | Configuration file: get, set, items, save; validators | `settings`, `menus`, `api` |
| `vault` | Secrets: open, get; fake secrets for tests | `app`, `bot`, `cli`, `git_credential`, `certtool` |
| `logs` | Logger of a component; set and read levels; setup; handlers | all |
| `tls` | Server, client and public TLS contexts | `app`, `server_client`, `downloader`, `bot` |
| `certtool` | Make a key pair; write the key to the vault | owner (`run cert`) |
| `messages` | Validate a message or an event; error body | `api`, `server_client` |
| `sse` | Encode an event; decode a stream | `api`, `server_client` |
| `gitinfo` | Uptime, git commit, free memory | `app`, `bot` |
| `bot` | Run the bot; audio callback | `__main__` |
| `capture` | Audio sink and audio source for Pycord | `bot` |
| `audio` | Downmix, resample, conversion for Discord | `capture`, `bot`, `feedback` |
| `segmenter` | Feed audio, check time; returns an utterance | `bot` |
| `engines` | Transcriber, repairer and voice interfaces | `bot`, `feedback` |
| `guard` | Apply the guard phrase to a text | `bot` |
| `repair` | Turns; build and fit the prompt; clean the output | `bot` |
| `feedback` | Say a text or a message key; play a sound; status cues | `bot` |
| `sounds` | PCM of sounds 1, 2 and 3 | `bot` |
| `plan` | Model names and files of each language | `bot`, `downloader` |
| `server_client` | Start, close, send a command, wait for a state, status, session, restart, configuration; event callback | `bot`, `menus`, `cli` |
| `menus` | Handle a text of the command channel | `bot` |
| `logchannel` | Log handler that sends batches to a channel | `bot` |
| `downloader` | Fetch the model files | `bot` |
| `cli` | Command-line entry point | launcher |
| `install_pycord` | Install the pinned Pycord archive | launcher |

## 7. Key flows

### 7.1 Spoken command

```mermaid
sequenceDiagram
    actor U as Owner
    participant D as Discord
    participant VC as Voice client
    participant CS as Claude server
    participant CC as Claude Code
    U->>D: speaks
    D->>VC: audio packets
    VC->>VC: segmenter ends the utterance (sound 2)
    VC->>VC: transcribe, guard, repair
    VC->>CS: POST /commands (mode voice)
    CS-->>VC: 202 accepted (sound 3)
    CS->>CC: VOICE_MODE_PREFIX + text
    loop while Claude works
        CC-->>CS: stream events
        CS-->>VC: SSE status
        VC->>D: status cue every NARRATION_INTERVAL
    end
    CC-->>CS: result
    CS-->>VC: SSE reply (message, language)
    VC->>D: speech of the reply, text of the reply
    VC->>D: sound 1 (listening)
```

### 7.2 Typed command

```mermaid
sequenceDiagram
    actor U as Owner
    participant D as Discord
    participant VC as Voice client
    participant CS as Claude server
    participant CC as Claude Code
    U->>D: types a message in the text channel
    D->>VC: message
    VC->>CS: POST /commands (mode TYPED_MODE)
    opt Claude is busy
        CS-->>VC: 409 busy, or state working
        VC->>D: reaction ⏳; the command waits in the queue, no time limit
        CS-->>VC: state idle
        VC->>D: remove ⏳
        VC->>CS: POST /commands (the same ID)
    end
    loop other reason, up to DELIVERY_TIMEOUT
        CS-->>VC: no connection, or state stopped
        VC->>D: every DELIVERY_NOTICE_INTERVAL: spoken reason, "please wait, retrying"
        VC->>CS: POST /commands (the same ID)
    end
    alt accepted
        CS-->>VC: 202 accepted
        VC->>D: reaction 👍
        CS->>CC: text, or slash command without prefix
        CC-->>CS: result
        CS-->>VC: SSE reply
        VC->>D: reply as text, and as speech in the voice channel
    else DELIVERY_TIMEOUT ends
        VC->>D: spoken reason, "command delivery failed", no reaction
    end
```

### 7.3 Reconnect and reply replay

```mermaid
sequenceDiagram
    participant VC as Voice client
    participant CS as Claude server
    VC-xCS: event stream breaks
    VC->>VC: speak "unreachable" one time, if no command is in delivery
    loop every RECONNECT_INTERVAL
        VC->>CS: GET /events
    end
    CS-->>VC: state
    opt last reply not older than REPLY_REPLAY and not sent
        CS-->>VC: reply
    end
```

### 7.4 Crash of Claude Code

```mermaid
sequenceDiagram
    participant CS as Claude server
    participant CC as Claude Code
    participant VC as Voice client
    CC-xCS: process ends
    opt command open
        CS-->>VC: notice command_failed
    end
    loop each value of CLAUDE_RESTART_BACKOFF, up to CLAUDE_MAX_RESTARTS in CLAUDE_RESTART_WINDOW
        CS->>CC: start with resume (saved session ID)
    end
    alt resumed
        CS-->>VC: notice lifecycle
    else limit reached
        CS->>CS: log ERROR
        CS-->>VC: notice lifecycle (stopped)
    end
```

### 7.5 Silence restart

```mermaid
sequenceDiagram
    participant CC as Claude Code
    participant CS as Claude server
    participant L as Launcher
    participant VC as Voice client
    Note over CC,CS: command open, no SDK event for SILENCE_RESTART
    CS-->>VC: notice command_dropped
    CS->>CS: log ERROR
    CS->>L: exit RESTART_EXIT_CODE
    L->>L: git pull, update venv
    L->>CS: start
    CS->>CC: resume the saved session
    VC->>CS: reconnect (7.3)
```

### 7.6 Launcher loop

```mermaid
flowchart TD
    A["Get the latest commit of the current branch<br/>git pull --ff-only, submodules"] -->|failed| B["Log the error"]
    A -->|done| C
    B --> C["Create or update the venv<br/>pinned requirements"]
    C --> D["Start the container"]
    D --> E{"Exit code"}
    E -->|0| F["Stop the launcher"]
    E -->|RESTART_EXIT_CODE| A
    E -->|other| G["Wait CRASH_RESTART_DELAY"] --> A
```

On Windows, the loop runs from a copy of `run.bat` in `.local_assets\launcher\`. Thus a pull can change `run.bat`. A change of `run.bat` applies at the next manual start.

### 7.7 Server configuration change

```mermaid
sequenceDiagram
    actor U as Owner
    participant VC as Voice client
    participant CS as Claude server
    U->>VC: 9 (server configuration)
    VC->>CS: GET /config
    CS-->>VC: ConfigValues
    VC-->>U: numbered parameters
    U->>VC: [number] [value]
    VC->>CS: PUT /config/{key}
    CS->>CS: apply and save
    CS-->>VC: ConfigSetResult (now or at_restart)
    VC-->>U: answer
```

## 8. Data model

### 8.1 State of the Claude server

The Claude session and its event stream are the only state of the server.

| Item | Where | Content |
| --- | --- | --- |
| Session | memory | The `ClaudeSDKClient`, the state (`idle`, `working`, `stopped`), the current language, the slash command names |
| Last command ID | memory | Detects a duplicate command |
| Last reply | memory | The reply, the time when it was ready, the flag "sent" |
| Session ID | `.local_assets/state/session.json` | The ID of the last Claude session. Written each time Claude reports it. |

The server keeps no status or notice events.

### 8.2 State of the voice client

| Item | Where | Content |
| --- | --- | --- |
| Bot state | memory | Listening, Working or Speaking |
| Latest status | memory | The last `status` event |
| Repair turns | memory | The last REPAIR_CONTEXT_TURNS (3 turns) commands and replies |
| Loaded models | memory | The Piper voices and the language of the loaded models |
| Log buffer | memory | Up to LOG_BUFFER_LINES (500) lines that wait for the log channel, and the counts of the dropped lines |

### 8.3 Message schemas

The schema below defines each message between a client and the Claude server (JSON Schema, draft 2020-12). It is the contract of the API. A message that does not agree with its schema is an error. The component `common` has a copy in `messages.schema.json`. A test checks that the copy is equal to this schema.

| Message | Direction | Carrier |
| --- | --- | --- |
| `CommandRequest` | client → server | Body of `POST /commands` |
| `CommandAccepted` | server → client | Answer to `POST /commands` (`202`) |
| `ConfigSetRequest` | client → server | Body of `PUT /config/{key}` |
| `ConfigValue` | server → client | Answer to `GET /config/{key}` |
| `ConfigValues` | server → client | Answer to `GET /config` |
| `ConfigSetResult` | server → client | Answer to `PUT /config/{key}` |
| `ServerStatus` | server → client | Answer to `GET /status` |
| `SessionResult` | server → client | Answer to `POST /session/start`, `/stop`, `/restart` |
| `RestartResult` | server → client | Answer to `POST /server/restart` |
| `ErrorResponse` | server → client | Answer with status `400`, `401`, `404` or `409` |
| `StateEvent`, `StatusEvent`, `ReplyEvent`, `NoticeEvent`, `LogEvent` | server → client | SSE `GET /events`: the field `event` holds the type (`state`, `status`, `reply`, `notice`, `log`), the field `data` holds the JSON body. SSE events have no `id`. |

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "voice_code/messages",
  "$defs": {
    "SessionState": { "enum": ["idle", "working", "stopped"] },
    "Language": { "type": "string", "pattern": "^[a-z]{2}$", "description": "ISO 639-1 code, for example en or pl" },

    "CommandRequest": {
      "type": "object",
      "properties": {
        "id": { "type": "string", "format": "uuid", "description": "Made by the client. A repeated ID runs nothing." },
        "text": { "type": "string", "minLength": 1 },
        "mode": { "enum": ["voice", "text"], "default": "text" }
      },
      "required": ["id", "text"],
      "additionalProperties": false
    },
    "CommandAccepted": {
      "type": "object",
      "properties": {
        "id": { "type": "string", "format": "uuid" },
        "status": { "enum": ["accepted", "duplicate"] }
      },
      "required": ["id", "status"],
      "additionalProperties": false
    },

    "ConfigSetRequest": {
      "type": "object",
      "properties": { "value": {} },
      "required": ["value"],
      "additionalProperties": false
    },
    "ConfigValue": {
      "type": "object",
      "properties": {
        "key": { "type": "string", "description": "Dotted path, for example claude.permission_mode" },
        "value": {}
      },
      "required": ["key", "value"],
      "additionalProperties": false
    },
    "ConfigValues": {
      "type": "object",
      "properties": {
        "values": { "type": "array", "items": { "$ref": "#/$defs/ConfigValue" } }
      },
      "required": ["values"],
      "additionalProperties": false
    },
    "ConfigSetResult": {
      "type": "object",
      "properties": {
        "key": { "type": "string" },
        "value": {},
        "applied": { "enum": ["now", "at_restart"] }
      },
      "required": ["key", "value", "applied"],
      "additionalProperties": false
    },

    "ServerStatus": {
      "type": "object",
      "properties": {
        "uptime_s": { "type": "integer", "minimum": 0 },
        "git_commit": { "type": "string" },
        "session_state": { "$ref": "#/$defs/SessionState" },
        "session_id": { "type": ["string", "null"] },
        "current_command": { "type": ["string", "null"], "format": "uuid" },
        "language": { "$ref": "#/$defs/Language" }
      },
      "required": ["uptime_s", "git_commit", "session_state", "session_id", "current_command", "language"],
      "additionalProperties": false
    },
    "SessionResult": {
      "type": "object",
      "properties": { "session_state": { "$ref": "#/$defs/SessionState" } },
      "required": ["session_state"],
      "additionalProperties": false
    },
    "RestartResult": {
      "type": "object",
      "properties": { "status": { "const": "restarting" } },
      "required": ["status"],
      "additionalProperties": false
    },
    "ErrorResponse": {
      "type": "object",
      "properties": {
        "error": { "enum": ["bad_request", "unauthorized", "not_found", "busy"] },
        "message": { "type": "string" }
      },
      "required": ["error", "message"],
      "additionalProperties": false
    },

    "StateEvent": {
      "type": "object",
      "properties": { "state": { "$ref": "#/$defs/SessionState" } },
      "required": ["state"],
      "additionalProperties": false
    },
    "StatusEvent": {
      "type": "object",
      "properties": {
        "kind": { "enum": ["activity"] },
        "text": { "type": "string" }
      },
      "required": ["kind", "text"],
      "additionalProperties": false
    },
    "ReplyEvent": {
      "type": "object",
      "properties": {
        "command_id": { "type": "string", "format": "uuid" },
        "message": { "type": "string" },
        "language": { "$ref": "#/$defs/Language" }
      },
      "required": ["command_id", "message", "language"],
      "additionalProperties": false
    },
    "NoticeEvent": {
      "type": "object",
      "properties": {
        "kind": { "enum": ["lifecycle", "command_failed", "command_dropped"] },
        "command_id": { "type": ["string", "null"], "format": "uuid" },
        "text": { "type": "string" }
      },
      "required": ["kind", "command_id", "text"],
      "additionalProperties": false
    },
    "LogEvent": {
      "type": "object",
      "properties": {
        "component": { "type": "string" },
        "level": { "enum": ["ERROR", "WARNING", "INFO", "DEBUG"] },
        "time": { "type": "string" },
        "message": { "type": "string" }
      },
      "required": ["component", "level", "time", "message"],
      "additionalProperties": false
    }
  }
}
```

Notice kinds:

| Kind | Meaning |
| --- | --- |
| `lifecycle` | The Claude session started, was resumed, is new, stopped, crashed, or was interrupted. |
| `command_failed` | A command ended with an error result. `text` holds the error text of Claude Code. |
| `command_dropped` | The silence check restarts the server. The open command is dropped. |

How the server sees the end of a command:

| Condition | What Claude Code reports | Server action |
| --- | --- | --- |
| Normal end | `ResultMessage`, subtype `success` | `reply` |
| Usage limit or spend limit | Error result, e.g. "You've hit your session limit · resets 3:45pm" | `notice` `command_failed` |
| Authentication failure, low credit, context too long, failed compaction | Error result | `notice` `command_failed` |
| API errors (5xx, 529, timeouts) | Up to 10 retries with back-off, each a `system` event `api_retry`, then an error result | `status` while it retries, then `notice` `command_failed` |
| Connection lost during a response | Up to 3 automatic continuations, then an incomplete result | `reply` or `notice` `command_failed` |
| Interrupt | Result with `terminal_reason` `aborted_streaming` or `aborted_tools` | `notice` `lifecycle` |
| Process ends | `ProcessError` or `ResultError` | Watchdog (7.4) |

### 8.4 Spoken messages

| Key | English | Polish |
| --- | --- | --- |
| `incomplete` | The input was incomplete. Say it again. | Polecenie było niepełne. Powtórz je. |
| `no_command` | I did not get a command. | Nie rozpoznałem polecenia. |
| `unreachable` | Server not reachable. | Serwer jest niedostępny. |
| `stopped` | Claude is stopped. | Claude jest zatrzymany. |
| `busy` | Claude is busy. | Claude jest zajęty. |
| `refused` | The server refused the command. | Serwer odrzucił polecenie. |
| `retrying` | Please wait, retrying. | Proszę czekać, ponawiam. |
| `delivery_failed` | Command delivery failed. | Nie udało się dostarczyć polecenia. |
| `empty_reply` | Claude gave no answer. | Claude nie dał odpowiedzi. |
| `error` | Error. | Błąd. |

### 8.5 Configuration files

Each process container has one YAML file, `config/config.yaml`. A relative path in it starts at the folder of the component. The files hold no secrets, only the names of vault entries. The committed files are the reference:

- Claude server: [config.yaml](../components/claude_code_server/config/config.yaml)
- Voice client: [config.yaml](../components/discord_voice_code/config/config.yaml)

| Section | Container | Content |
| --- | --- | --- |
| `listen` | server | SERVER_HOST (`0.0.0.0`), SERVER_PORT (38443), the certificate file |
| `server` | server | REPLY_REPLAY (600 s) |
| `server` | client | SERVER_URL (`https://192.168.100.207:38443`), the certificate file, RECONNECT_INTERVAL (5 s) |
| `claude` | server | CLAUDE_REPO, CLAUDE_GIT_CREDENTIALS, PERMISSION_MODE (`auto`), CLAUDE_MODEL (`opus`), CLAUDE_EFFORT (`medium`), VOICE_MODE_PREFIX, SILENCE_RESTART (3600 s) |
| `discord` | client | Guild ID; IDs of the voice, text, log and command channels; ALLOWED_USERS (the owner), TYPED_MODE (`text`) |
| `segmenter` | client | VAD_FRAME (20 ms), VAD_AGGRESSIVENESS (2), PACKET_GAP (2000 ms), SILENCE_TIMEOUT (2000 ms), MIN_UTTERANCE (500 ms), MAX_UTTERANCE (90000 ms) |
| `guard` | client | GUARD_ENABLED (false), GUARD_PHRASE (`do it`) |
| `language` | both | LANGUAGE_MODE (`single`, client), SUPPORTED_LANGUAGES (`en`, `pl`), LANGUAGE_THRESHOLD (0.70, server), DEFAULT_LANGUAGE (`en`, both) |
| `transcription` | client | The Whisper model of each language, TRANSCRIPTION_THREADS (4) |
| `repair` | client | REPAIR_ENABLED (false), the model, REPAIR_MAX_TOKENS (640 tokens), REPAIR_TEMPERATURE (0.0), REPAIR_CONTEXT_TOKENS (2048 tokens), REPAIR_CONTEXT_TURNS (3 turns) |
| `feedback` | client | The Piper voice of each language, NARRATION_INTERVAL (15 s), STATUS_COOLDOWN (10 s) |
| `watchdog` | both | HEARTBEAT (60 s); VOICE_REJOIN (10 s, client); CLAUDE_RESTART_BACKOFF (1, 5, 30 s), CLAUDE_MAX_RESTARTS (3, server) |
| `logging` | both | The level of each component: LOG_LEVEL (INFO, client), SERVER_LOG_LEVEL (ERROR, server). It selects the lines that go out: to the log channel (client), to the clients (server). |
| `models` | client | The files of each model: URL and an optional SHA-256 |
| `credentials` | both | The vault home and the vault entry of each secret |

When a change applies:

- A change by hand applies after a restart of the container.
- A change from a menu or from `PUT /config/{key}` applies at once, except for the keys in the table below.
- The process keeps the start values of these keys until it restarts. The menus show when each change applies.

| Container | Keys that apply only after a restart |
| --- | --- |
| Claude server | `listen.*`, `credentials.*`, `claude.repo_path`, `claude.permission_mode` |
| Voice client | All keys, except: `discord.text_channel_id`, `discord.command_channel_id`, `discord.allowed_user_ids`, `discord.typed_mode`, `server.reconnect_s`, `guard.*`, `feedback.narration_interval_s`, `feedback.status_cooldown_s`, `watchdog.*`, `logging.levels.*` |

- `claude.model` goes to the open session through the SDK. `claude.effort` has no SDK call: the server sends `/effort` to the session when it is idle. Clients see no reply and no state change for it.
- `claude.git_credentials` applies at the next git operation: the helper reads the configuration file each time. It gets the vault home from the start of the server.
- `language.default` (server) applies at the next session start (REQ-004).
- The voice client refuses a value that stops its next start: a model name that is not in `models`, or a certificate file that does not exist.

### 8.6 Vault entries

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Voice Code server API 01` | `username`, `password` | Voice client and Claude server |
| `Claude Code voice_code 01` | `token` (from `claude setup-token`) | Claude server |
| `Voice Code server TLS 01` | `private_key` (PEM) | Claude server |
| CLAUDE_GIT_CREDENTIALS | `token` (GitHub) | `git_credential` |

Each machine that runs a container opens the vault with its own clone key from `enrol`: `vault-home/clone.[name].key`. Its key passphrase is in the OS keyring, or the key file is plain and only the account of the container can read it. See [clone-keys.md](../../../shared/tools/auth/docs/clone-keys.md).

### 8.7 Local files

All local files are in the gitignored `.local_assets/` of each component.

| File | Component | Content |
| --- | --- | --- |
| `logs/` | both | Log files with all levels (LOG_FILE_SIZE (5 MB), LOG_FILE_COUNT (5 files)) and the launcher log |
| `state/session.json` | server | The saved session ID |
| `tls/` | server | The private key, only while the server loads it |
| `models/` | client | The model files of the downloader |
| `launcher/` | both | The copy of `run.bat` that runs the loop |
| `wheels/` | client | The wheels that `run.bat native` builds |

## 9. Deployment

- Deployment and configuration: [INSTRUCTIONS.md](../INSTRUCTIONS.md).
- The changes to the OS of the target machine and how to undo them: [deployment/](../deployment/README.md).

### 9.1 Target machine

```mermaid
flowchart TD
    subgraph Z["zotac1 — Windows 10 Pro"]
        TS["Task Scheduler"]
        subgraph C1["components/claude_code_server"]
            L2["run.bat loop"] --> CS["Claude server<br/>Python venv"]
            CS --> CC["Claude Code"]
        end
        subgraph C2["components/discord_voice_code"]
            L1["run.bat loop"] --> VC["Voice client<br/>Python venv"]
        end
        TS -->|at boot| L1
        TS -->|at boot| L2
        VC -->|"HTTPS SERVER_URL"| CS
    end
```

| Item | Value |
| --- | --- |
| Name | `zotac1` |
| Model | ZOTAC ZBOX CI329 nano |
| CPU | Intel Celeron N4100, 4 cores, 1.1–2.4 GHz. No AVX. |
| Memory | 4 GB installed, 3.83 GB usable |
| OS | Windows 10 Pro, version 21H2, build 19044 |
| Python | 3.14, in `C:\Program Files\Python314`. No `py` launcher. |

The hardware will change. The memory measurements of 2026-10-07 are not a requirement now.

### 9.2 Processes and network

- Windows Task Scheduler starts both launchers at boot, also when nobody logs in. The scripts are in [components/common/tasks](../components/common/tasks/).
- The server listens on SERVER_HOST (`0.0.0.0`), port SERVER_PORT (38443). A client on another machine needs a Windows Firewall rule for the port.
- The server uses a self-signed certificate, committed in [components/common/tls/server.crt](../components/common/tls/server.crt): ECDSA P-256, valid CERT_VALIDITY (10 years). The private key is in the vault.
- At start, the server writes the key to `.local_assets/tls/` with access for its own account only, loads it and deletes the file.
- The voice client trusts only the committed certificate and does not check the host name.
- Connections to public services (Discord, Hugging Face) use the certificate check of the OS through `truststore`.
- A future phone app connects to the server through Tailscale.

### 9.3 Dependencies

| Dependency | Container | Use |
| --- | --- | --- |
| `py-cord` (archive of pull request 3159) | Voice client | Discord and DAVE voice receive. Needs `davey` and `PyNaCl`. `install_pycord.py` installs it. |
| `davey` | Voice client | DAVE encryption |
| `webrtcvad-wheels` | Voice client | Voice activity detection |
| `soxr`, `numpy` | Voice client | Resampling |
| `pywhispercpp` | Voice client | Whisper. On the N4100: the Celeron wheel. |
| `llama-cpp-python` | Voice client | Repair. On the N4100: the Celeron wheel. |
| `piper-tts` (with `onnxruntime`) | Voice client | Speech. Needs the Visual C++ Redistributable. |
| `aiohttp` | Both | HTTPS client and server, SSE |
| `lingua-language-detector` | Claude server | Language of replies |
| `claude-agent-sdk` 0.2.159 | Claude server | Claude Code. The Windows wheel bundles Claude Code. |
| `ruamel.yaml` | Both | Configuration |
| `cryptography` | Both | Vault, certificate tool |
| `jsonschema` | Both | Check of the messages |
| `truststore` | Both | Certificate check of the OS |
| `pytest` | Both | Tests |
| Python 3.12 or later, Git for Windows | Both | Runtime, launcher updates, Bash tool of Claude Code |
| Microsoft C++ Build Tools | Voice client | `run.bat native` |

- The voice client has two requirement files. `requirements.txt` holds the server layer and the command-line mode. `requirements-audio.txt` holds Discord and the model libraries. The test path installs only `requirements.txt` and `requirements-dev.txt`.
- The prebuilt wheels of `pywhispercpp` and `llama-cpp-python` stop with an illegal instruction on the N4100. `run.bat native` builds them for SSE 4.2 only. The wheels are committed in [deployment/celeron](../deployment/celeron/README.md). The launcher installs the wheels that agree with its Python version and with the pins, when the list of wheels changes.

### 9.4 Tests

- CI tests the Claude server, `common` and the server layer of the voice client. It uses a fake SDK client, a fake server and fake secrets (QAS-013).
- Tests of the voice logic have the pytest mark `voice`. CI does not run them.
- The audio layer is tested by hand, with the bot in Discord.
- The tests of QAS-001 and QAS-002 run on the target machine (QAS.md).

## 10. Architecture decisions

The full reasons are in the ADRs and the [ADL](ADL.md).

- [ADR-20261003-162900-00](adr/ADR-20261003-162900-00.md): Split the system into a Claude server and a voice client.

## 11. Open issues

The open issues are in [TODO.md](TODO.md).

## 12. Default values

| Name | Default | Unit | Configuration key | Meaning |
| --- | --- | --- | --- | --- |
| KEEP_ALIVE | 15 | s | — | Interval of the SSE keep-alive comment |
| SERVER_HOST | `0.0.0.0` | — | server `listen.host` | Interfaces that the server listens on |
| SERVER_PORT | 38443 | — | server `listen.port` | Port of the HTTPS API |
| SERVER_URL | `https://192.168.100.207:38443` | — | client `server.url` | Address of the server for the voice client |
| CERT_VALIDITY | 10 | years | — | Validity of the server certificate |
| VAD_FRAME | 20 | ms | client `segmenter.frame_ms` | Frame length of the voice activity detection: 10, 20 or 30 |
| VAD_AGGRESSIVENESS | 2 | — | client `segmenter.vad_aggressiveness` | Aggressiveness of webrtcvad: 0 to 3 |
| TRANSCRIPTION_THREADS | 4 | — | client `transcription.threads` | Threads of Whisper |
| REPAIR_ENABLED | false | — | client `repair.enabled` | Repair on or off |
| REPAIR_MAX_TOKENS | 640 | tokens | client `repair.max_tokens` | Maximum output of the repair model |
| REPAIR_TEMPERATURE | 0.0 | — | client `repair.temperature` | Temperature of the repair model: 0.0 to 0.2 |
| REPAIR_CONTEXT_TOKENS | 2048 | tokens | client `repair.context_tokens` | Context window of the repair model |
| REPAIR_CONTEXT_TURNS | 3 | turns | client `repair.context_turns` | Recent turns in the repair prompt |
