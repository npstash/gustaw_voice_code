# Design — Voice Code

The full view of the architecture. This is the source of truth for the intended architecture. For the reasons, see the ADRs and the [ADL](ADL.md). The structure follows the C4 model, levels 1 to 3.

Diagrams are Mermaid `flowchart` with C4 conventions. Values are uppercase names. Their defaults are in [Default values](#12-default-values), in [SRS.md](SRS.md#default-values) or in [QAS.md](QAS.md#default-values).

## 1. Overview

Voice Code lets the owner speak to Claude Code while driving and hear the result. A Discord bot transcribes the speech and sends the text to a server that keeps one Claude Code session. The bot speaks the reply in the voice channel.

## 2. Architectural drivers

- Functional requirements: [SRS.md](SRS.md). Main features: audio input and output (1), text interaction (2), lifecycle (3), administration (4), AI agent (5).
- Quality attributes: [QAS.md](QAS.md). Main drivers: time from speech to command (QAS-001), time from reply to speech (QAS-002), push of server events (QAS-003), recovery (QAS-004 to QAS-008), security of the API (QAS-009 to QAS-011), new clients without server changes (QAS-012), silence detection in a car (QAS-014), start time (QAS-015).
- Constraints:
  - All components are free. Discord and the Claude service are the only remote services for the conversation. GitHub and Hugging Face are used only for git and for model downloads.
  - The target platform is Ubuntu Server 26.04 LTS. Each process container runs in a Docker container (section 9). Python 3.14 in the images; 3.12 or later for the tests.
  - The target machine has an Intel Arc GPU (section 9.1). The speech recognition runs on it.
  - Claude Code runs only through the Claude Agent SDK for Python, never by UI automation.
  - pip installs the Python dependencies. The images add the system packages (section 9.3). The SDK wheel bundles Claude Code.

## 3. System context (C4 level 1)

System boundary: the Claude server, the voice client and the Claude Code process are inside the system. The vault of the project, the working repository and systemd of the host are outside.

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
    T["systemd<br/><i>host</i>"]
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
- **Hugging Face:** The source of the speech models and the voices.
- **Vault:** The secrets: the repository `vault-voice_code` (VAULT). See [maya/tools/auth](https://github.com/npstash/maya-agent-kit/blob/main/tools/auth/README.md).
- **Working repository:** The repository that Claude works on (CLAUDE_REPO).
- **systemd:** Starts the launchers at boot, when the owner installed the start units.
- **Phone app:** A future client. It is not implemented.

## 4. Containers (C4 level 2)

```mermaid
flowchart TD
    D["Discord"]
    subgraph S["Voice Code"]
        VC["Voice client<br/><i>Python, Pycord, OpenVINO, Piper, Silero</i><br/>component discord_voice_code"]
        CS["Claude server<br/><i>Python, aiohttp, Claude Agent SDK</i><br/>component claude_code_server"]
        CC["Claude Code<br/><i>native binary, child process</i>"]
        L1["Launcher<br/><i>run.sh, Docker Compose</i>"]
        L2["Launcher<br/><i>run.sh, Docker Compose</i>"]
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
| Voice client | Python, Pycord, OpenVINO GenAI (Whisper), Piper, Silero VAD, aiohttp | All audio work: capture, segmentation, transcription, guard, speech. Typed commands. The Discord maintenance channels. The command-line mode. Checks the allowed users. | [components/discord_voice_code](../components/discord_voice_code/README.md) |
| Claude server | Python, aiohttp, Claude Agent SDK | Owns the Claude Code session. Gives the HTTPS API and the event stream. Contains nothing about audio or Discord. | [components/claude_code_server](../components/claude_code_server/README.md) |
| Claude Code | Native binary, bundled in the SDK wheel | Runs the agent. The SDK starts it as a child process of the Claude server. | — |
| Launcher (one for each process container) | Bash, Docker Compose | Runs on the host. Gets the latest commit of the current branch, builds the image, runs the Docker container in a loop. | `run.sh` of each component |

- The HTTPS API (section 6.1) is the only interface between the voice client and the Claude server.
- The two containers can run on different machines. Both run on the target machine now.
- Each process container has its own launcher, Docker image, configuration files, state folder, log file and watchdog.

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
| `config` | Reads the default values and the local values (YAML) and merges them. Writes changes only to the local file and keeps its comments. Checks the types and the validators. |
| `vault` | Gets secrets from the vault through the vault tool, at the configured paths. `FakeSecrets` for tests. |
| `logs` | Log lines with time, level, component and message. The log file gets all levels. One level for each component selects the lines that go out. Log file rotation. |
| `tls` | TLS contexts: the server context, the client context with the committed certificate, the public context with the certificate check of the OS. |
| `certtool` | Makes a new server key pair. Writes the key to the vault. Reads `config/config.yaml` of the project common. |
| `messages` | Checks each message against the message schema (section 8.3). |
| `sse` | Encodes and decodes Server-Sent Events. |
| `gitinfo` | Uptime, git commit and free memory for the status. The version for the start line. |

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
            ENG["engines<br/><i>Whisper, Piper, Silero</i>"]
            GRD["guard"]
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
| `segmenter` | Audio | Finds the start and the end of each utterance with the voice activity detection (REQ-015, REQ-016). Cuts the audio after the last speech. One segmenter for each speaker. |
| `engines` | Audio | Whisper (transcription), Piper (speech) and Silero (voice activity detection), each behind an interface. Loads all models at start (REQ-006). |
| `guard` | Audio | Checks and removes the guard phrase (REQ-021). |
| `feedback` | Audio | Spoken output sentence by sentence, status cues and spoken messages (REQ-033 to REQ-044). |
| `sounds` | Audio | Makes sounds 1, 2 and 3 in code. |
| `plan` | Audio | Gives the model folders and files of each stage and language (REQ-006, REQ-077). |
| `server_client` | Server | Commands and their delivery (REQ-027), event stream, reconnect, calls to the server API (QAS-004, QAS-007). |
| `menus` | — | The command channel and its menus (UI-02). |
| `logchannel` | — | Sends the log lines of the voice client and the `log` events of the server to the log channel. Merges similar lines. Drops the lowest level when too many lines wait (REQ-087). |
| `downloader` | — | Downloads the model files from Hugging Face repositories at fixed revisions, or from URLs. Marks each completed download (REQ-077). |
| `cli` | — | The command-line mode (UI-04). |
| `install_pycord` | — | Installs Pycord from the archive of the pinned commit, with a patch. |
| `settings` | — | The configuration of the voice client: validators, keys that apply at once (section 8.5). |
| `common` | — | See section 5.1. |

- The audio layer and the server layer are separate. Each can be tested by hand without the other.
- The server layer has three inputs: speech through the audio layer, typed commands and the command-line mode.
- All models stay in memory from the start (REQ-006). The machine has enough memory; nothing is loaded on demand.
- The text after the guard goes to the Claude server. The voice client does not change the text. Claude Code repairs recognition errors: VOICE_MODE_PREFIX tells it that the command was spoken, and the rule voice-mode of maya-agent-kit tells it how to repair.

Transcription:

- Engine: Whisper through OpenVINO GenAI (`WhisperPipeline`), on TRANSCRIPTION_DEVICE (`GPU`). The NPU is not used: it is slower than the GPU, and its language detection fails.
- Two models stay loaded: `whisper-large-v3` (int8) for utterances of up to TRANSCRIPTION_SWITCH (10 s), and `whisper-large-v3-turbo` (int8) for longer utterances (REQ-023). large-v3 makes fewer errors in Polish; turbo is about 3 times faster.
- Whisper detects the language of each utterance (REQ-007). The detected language goes to the log at DEBUG.
- Each call gives VOCABULARY_PROMPT as the initial prompt (REQ-022), and turns on timestamps. With timestamps, the decoder does not drop a sentence of a long utterance.
- OpenVINO keeps the compiled models in the cache folder of the voice client. The first start compiles them; later starts load them from the cache (QAS-015).

Voice activity detection:

- Engine: Silero VAD (ONNX, onnxruntime, CPU). One model; one state for each speaker.
- Frames of VAD_FRAME (32 ms). A frame is speech if the probability is at least VAD_THRESHOLD (0.5).
- Silero ignores steady car noise. webrtcvad marked all car noise as speech (benchmark of 2026-10-27).

Speech output:

- Engine: Piper (ONNX, onnxruntime, CPU). One medium voice for each language, both in memory.
- `feedback` cuts a text into sentences. It makes the speech of the first sentence, starts to play it, and makes the speech of the next sentence while one plays (REQ-034). The output lock stays with one text until its last sentence ends.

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
| `run.sh` | Host: runs the launcher loop of the voice client (section 7.6). |
| `run.sh cli` | Host: the command-line mode in the container of the voice client: commands on standard input, events on standard output (UI-04). |
| `run.sh qas` | Host: the tests on the target machine in the container of the voice client (QAS-001, QAS-002, QAS-014, QAS-015). |
| `run.sh build` | Host: builds the image one time from the current commit. |
| `run.sh download` | Host: only the model download (REQ-077), in the container. |
| `run.sh test` | Installs the test dependencies in a venv and runs the tests. CI uses it. |

**Claude server: launcher.** `run.sh` runs the launcher loop of the server on the host. `build` builds the image one time. `test` runs the tests in a venv.

**common: launcher.** `test` runs the tests. `cert` makes a new server key pair.

**Claude Code: Claude Agent SDK.** The `session` component uses `ClaudeSDKClient`: connect with the options (working directory, resume, model, effort, permission mode, `can_use_tool`, `disallowed_tools` `AskUserQuestion`, environment with the Claude token, partial messages), send a prompt, receive the messages, interrupt, read the slash commands with `get_server_info`. Claude Code keeps its sessions in its home folder, in the state folder of the server: a resume works after a new image.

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
| `settings` (both containers) | Load the default and local configuration; keys that apply at restart; resolve a path | `app`, `bot`, `cli` |
| `git_credential` | Command-line entry point for git | git |
| `config` | Configuration file: get, set, items, save; validators | `settings`, `menus`, `api` |
| `vault` | Secrets: open, get; fake secrets for tests | `app`, `bot`, `cli`, `git_credential`, `certtool` |
| `logs` | Logger of a component; set and read levels; setup; handlers | all |
| `tls` | Server, client and public TLS contexts | `app`, `server_client`, `downloader`, `bot` |
| `certtool` | Make a key pair; write the key to the vault | owner (`run cert`) |
| `messages` | Validate a message or an event; error body | `api`, `server_client` |
| `sse` | Encode an event; decode a stream | `api`, `server_client` |
| `gitinfo` | Uptime, git commit, version, free memory | `app`, `bot` |
| `bot` | Run the bot; audio callback | `__main__` |
| `capture` | Audio sink and audio source for Pycord | `bot` |
| `audio` | Downmix, resample, conversion for Discord | `capture`, `bot`, `feedback` |
| `segmenter` | Feed audio, check time; returns an utterance | `bot` |
| `engines` | Transcriber, voices and voice activity detection | `bot`, `feedback`, `segmenter` |
| `guard` | Apply the guard phrase to a text | `bot` |
| `feedback` | Say a text sentence by sentence or a message key; play a sound; status cues | `bot` |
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
    VC->>VC: transcribe, guard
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
    L->>L: git pull, build the image
    L->>CS: start
    CS->>CC: resume the saved session
    VC->>CS: reconnect (7.3)
```

### 7.6 Launcher loop

```mermaid
flowchart TD
    A["Get the latest commit of the current branch<br/>git pull --ff-only: voice_code, maya-agent-kit, vault"] -->|failed| B["Log the error"]
    A -->|done| C
    B --> C["Build the image from the commit<br/>docker compose build"]
    C -->|failed| H["Log the error; use the last image"] --> D
    C -->|done| D["Run the container<br/>docker compose run --rm"]
    D --> E{"Exit code"}
    E -->|0| F["Stop the launcher"]
    E -->|RESTART_EXIT_CODE| A
    E -->|other| G["Wait CRASH_RESTART_DELAY"] --> A
```

- The launcher runs on the host. The container ends with the process; `--rm` deletes it. Logs and state stay in the host folders (section 8.7).
- Git replaces a changed `run.sh` with a new file. The running loop keeps the old file until it ends.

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
| Loaded models | memory | The two Whisper models, the Piper voice of each language, the Silero model |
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

Each process container has two YAML files (REQ-101):

- The default values: `config/config.yaml`, committed, in the image.
- The local values: `.local_assets/config/local.yaml` in the state folder of the component, on the host. It holds only the keys that differ from the defaults. The menus and `PUT /config/{key}` write only this file (REQ-103). The owner can edit it by hand.

At start, the local values replace the defaults of the same keys. A local key that the defaults do not have gets a WARNING and is not used (REQ-105). A relative path starts at the folder of the component. The files hold no secrets, only the names of vault entries. The committed default files are the reference:

- Claude server: [config.yaml](../components/claude_code_server/config/config.yaml)
- Voice client: [config.yaml](../components/discord_voice_code/config/config.yaml)
- certtool (project common): [config.yaml](../components/common/config/config.yaml): the certificate file, VAULT and the vault entry of the private key

| Section | Container | Content |
| --- | --- | --- |
| `listen` | server | SERVER_HOST (`0.0.0.0`), SERVER_PORT (38443), the certificate file |
| `server` | server | REPLY_REPLAY (600 s) |
| `server` | client | SERVER_URL (`https://127.0.0.1:38443`), the certificate file, RECONNECT_INTERVAL (5 s) |
| `claude` | server | The folder of CLAUDE_REPO in the container (`/repo`), CLAUDE_GIT_CREDENTIALS, PERMISSION_MODE (`auto`), CLAUDE_MODEL (`opus`), CLAUDE_EFFORT (`medium`), VOICE_MODE_PREFIX, SILENCE_RESTART (3600 s) |
| `discord` | client | Guild ID; IDs of the voice, text, log and command channels; ALLOWED_USERS (the owner), TYPED_MODE (`text`) |
| `segmenter` | client | VAD_THRESHOLD (0.5), SILENCE_TIMEOUT (2500 ms), POST_SPEECH_AUDIO (150 ms), MIN_UTTERANCE (500 ms), MAX_UTTERANCE (90000 ms) |
| `guard` | client | GUARD_ENABLED (false), GUARD_PHRASE (`do it`) |
| `language` | both | SUPPORTED_LANGUAGES (`en`, `pl`), LANGUAGE_THRESHOLD (0.70, server), DEFAULT_LANGUAGE (`en`, both) |
| `transcription` | client | TRANSCRIPTION_DEVICE (`GPU`), the accurate and the fast Whisper model, TRANSCRIPTION_SWITCH (10 s), VOCABULARY_PROMPT |
| `vad` | client | The Silero model |
| `feedback` | client | The Piper voice of each language, NARRATION_INTERVAL (15 s), STATUS_COOLDOWN (10 s) |
| `watchdog` | both | HEARTBEAT (60 s); VOICE_REJOIN (10 s, client); CLAUDE_RESTART_BACKOFF (1, 5, 30 s), CLAUDE_MAX_RESTARTS (3, server) |
| `logging` | both | The level of each component: LOG_LEVEL (INFO, client), SERVER_LOG_LEVEL (ERROR, server). It selects the lines that go out: to the log channel (client), to the clients (server). |
| `models` | client | Each model: a Hugging Face repository with a fixed revision and an optional list of its files, or a list of file URLs with SHA-256 |
| `credentials` | both | VAULT and the vault entry of each secret |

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
- The launcher reads two values of the host from the file `.env` in the voice_code folder (not committed): CLAUDE_REPO, the host folder that the server container mounts at `/repo`, and RENDER_GID, the group ID of the GPU device files. Without RENDER_GID, the launcher reads the group `render` of the host.

### 8.6 Vault entries

The vault is the repository `vault-voice_code` (VAULT). It holds only the secrets of the containers.

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Voice Code server API 01` | `username`, `password` | Voice client and Claude server |
| `Claude Code voice_code 01` | `token` (from `claude setup-token`) | Claude server |
| `Voice Code server TLS 01` | `private_key` (PEM) | Claude server |
| `GitHub npstash/all 01` (CLAUDE_GIT_CREDENTIALS) | `token` (GitHub) | `git_credential` |
| `Hugging Face nespambox@gmail.com` | `token` | `downloader` |

- The clone on the host enrols one time: `enrol`, then `approve-enrol` in a trusted clone. Its key file is `vaults/vault-voice_code/clone.[name].key`. In the containers, the key file is plain, because a container has no OS keyring. Only the account of the containers (UID 1000) can read it.
- The launcher mounts the vault folder of the host into both containers, with write access: the vault tool writes its access log there.
- The containers need no GitHub credential for the code: the launcher pulls on the host. See [clone-keys.md](https://github.com/npstash/maya-agent-kit/blob/main/tools/auth/docs/clone-keys.md).

### 8.7 Local files

All local files are in the gitignored `.local_assets/` of each component. This folder is the state folder: the launcher mounts it into the container. It stays when the image or the container changes.

| File | Component | Content |
| --- | --- | --- |
| `config/local.yaml` | both | The local configuration values (section 8.5) |
| `logs/` | both | Log files with all levels (LOG_FILE_SIZE (5 MB), LOG_FILE_COUNT (5 files)) and the launcher log |
| `state/session.json` | server | The saved session ID |
| `home/` | server | The home folder of Claude Code in the container: its sessions and settings |
| `tls/` | server | The private key, only while the server loads it |
| `models/` | client | The model files of the downloader, one folder for each model |
| `ov_cache/` | client | The compiled models of OpenVINO |
| `build/` | both | The build context of the last image (section 9.5) |

## 9. Deployment

- Deployment and configuration: [INSTRUCTIONS.md](../INSTRUCTIONS.md).
- The changes to the OS of the target machine and how to undo them: [deployment/nuc15_changes.md](../deployment/nuc15_changes.md).

### 9.1 Target machine

```mermaid
flowchart TD
    subgraph N["nuc15 — Ubuntu Server 26.04 LTS"]
        SD["systemd<br/><i>start units, installed by hand</i>"]
        subgraph CL["clone: projects/voice_code, maya, vaults/vault-voice_code"]
            L2["run.sh loop<br/>claude_code_server"]
            L1["run.sh loop<br/>discord_voice_code"]
        end
        subgraph DK["Docker, host network"]
            CS["Claude server container<br/>+ Claude Code"]
            VC["Voice client container<br/>GPU /dev/dri"]
        end
        R[("CLAUDE_REPO<br/>host folder")]
        SD -->|at boot| L1
        SD -->|at boot| L2
        L2 -->|build, run| CS
        L1 -->|build, run| VC
        VC -->|"HTTPS SERVER_URL"| CS
        CS -->|mount /repo| R
    end
```

| Item | Value |
| --- | --- |
| Name | `nuc15`, LAN address 192.168.100.209 (Wi-Fi) |
| Model | ASUS NUC 15 Pro+ |
| CPU | Intel Core Ultra 5 225H, 14 cores (4 P, 8 E, 2 LP E), AVX2, AVX-VNNI |
| GPU | Intel Arc 130T (integrated, 7 Xe cores). It uses the main memory: no own memory. |
| NPU | Intel AI Boost (NPU 3720). Not used. |
| Memory | 32 GB (30 GB usable) |
| OS | Ubuntu Server 26.04.1 LTS, kernel 7.0 |
| Host software | Docker Engine with Compose and buildx, git. The NAS of the machine is not part of the system. |

### 9.2 Processes and network

- systemd starts both launchers at boot, also when nobody logs in. The owner installs and removes the start units by hand with the scripts in [deployment/](../deployment/) (REQ-070).
- Both containers use the network of the host. The server listens on SERVER_HOST (`0.0.0.0`), port SERVER_PORT (38443). The voice client connects to SERVER_URL (`https://127.0.0.1:38443`). The firewall of the host is off.
- The containers run as UID and GID 1000, the account of the owner on the host. The voice client container gets the GPU device files (`/dev/dri`) and the group RENDER_GID.
- The server uses a self-signed certificate, committed in [components/common/tls/server.crt](../components/common/tls/server.crt): ECDSA P-256, valid CERT_VALIDITY (10 years), host names `nuc15` and `localhost`. The private key is in the vault.
- At start, the server writes the key to `.local_assets/tls/` with access for its own account only, loads it and deletes the file.
- The voice client trusts only the committed certificate and does not check the host name.
- Connections to public services (Discord, Hugging Face) use the certificate check of the OS through `truststore`.
- A future phone app connects to the server through Tailscale.

### 9.3 Dependencies

| Dependency | Container | Use |
| --- | --- | --- |
| `py-cord` (archive of pull request 3159) | Voice client | Discord and DAVE voice receive. Needs `davey`, `PyNaCl` and `libopus0`. `install_pycord.py` installs it. |
| `davey` | Voice client | DAVE encryption |
| `openvino-genai` (with `openvino`) | Voice client | Whisper on the GPU |
| `piper-tts` (with `onnxruntime`) | Voice client | Speech |
| `onnxruntime` | Voice client | Silero VAD |
| `soxr`, `numpy` | Voice client | Resampling |
| `aiohttp` | Both | HTTPS client and server, SSE |
| `lingua-language-detector` | Claude server | Language of replies |
| `claude-agent-sdk` 0.2.159 | Claude server | Claude Code. The Linux wheel bundles Claude Code. |
| `ruamel.yaml` | Both | Configuration |
| `cryptography` | Both | Vault, certificate tool |
| `jsonschema` | Both | Check of the messages |
| `truststore` | Both | Certificate check of the OS |
| `pytest` | Both | Tests |
| Ubuntu packages, both images | Both | `python3`, `python3-venv`, `ca-certificates`, `git` |
| Ubuntu packages, voice client image | Voice client | `libopus0`; the Intel GPU runtime: `libze1`, `libze-intel-gpu1`, `intel-opencl-icd`, `ocl-icd-libopencl1` |
| Ubuntu packages, server image | Claude server | The tools of Claude Code: `nodejs`, `npm`, `build-essential`, `curl`, `ripgrep`, `jq`, and the packages in EXTRA_APT_PACKAGES |
| Docker Engine, Compose, buildx | Host | Images and containers |

- The voice client has two requirement files. `requirements.txt` holds the server layer and the command-line mode. `requirements-audio.txt` holds Discord and the model libraries. The test path installs only `requirements.txt` and `requirements-dev.txt`.

### 9.4 Tests

- CI (GitHub Actions of the repository voice_code) tests the Claude server, `common` and the server layer of the voice client. It checks out the public repository `maya-agent-kit` in the layout of section 9.5. It uses a fake SDK client, a fake server and fake secrets (QAS-013).
- Tests of the voice logic have the pytest mark `voice`. CI does not run them.
- The tests on the target machine have the pytest mark `target`: `run.sh qas` runs them in the voice client container (QAS-001, QAS-002, QAS-014, QAS-015). Their samples are in `components/discord_voice_code/tests/fixtures/audio/`.
- The audio of Discord is tested by hand, with the bot in Discord.

### 9.5 Images

- The launcher builds the image of its container from the clone of the host (`docker compose build`). The build context is `.local_assets/build/` of the component. The launcher fills it with `git archive` of the current commit of voice_code and of `maya/tools/auth`. Thus the image holds only committed code.
- The image has the layout of the workspace: `/workspace/projects/voice_code/`, `/workspace/maya/tools/auth/`, `/workspace/vaults/vault-voice_code/` (mounted). The parts find `maya-agent-kit` and the vault with `dependencies.txt` of voice_code, in the clone and in the image (rule submodule-dependencies of maya-agent-kit).
- Base image: `ubuntu:26.04`. Python 3.14 of Ubuntu; a venv with the pinned requirements.
- The Compose file is `compose.yaml` in the voice_code folder. It names the images, the mounts, the devices and the network.

| Mount (host → container) | Container |
| --- | --- |
| `components/<part>/.local_assets/` → the same path in `/workspace` | Both |
| The folder of VAULT on the host (the launcher finds it) → `/workspace/vaults/vault-voice_code` | Both |
| CLAUDE_REPO → `/repo` | Claude server |
| `/dev/dri` (device) | Voice client |

## 10. Architecture decisions

The full reasons are in the ADRs and the [ADL](ADL.md).

- [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md): Split the system into a Claude server and a voice client.
- [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md): Move Voice Code to nuc15, Ubuntu and Docker, with new speech models.

## 11. Open issues

The open issues are in [TODO.md](TODO.md).

## 12. Default values

| Name | Default | Unit | Configuration key | Meaning |
| --- | --- | --- | --- | --- |
| KEEP_ALIVE | 15 | s | — | Interval of the SSE keep-alive comment |
| SERVER_HOST | `0.0.0.0` | — | server `listen.host` | Interfaces that the server listens on |
| SERVER_PORT | 38443 | — | server `listen.port` | Port of the HTTPS API |
| SERVER_URL | `https://127.0.0.1:38443` | — | client `server.url` | Address of the server for the voice client |
| CERT_VALIDITY | 10 | years | — | Validity of the server certificate |
| VAD_FRAME | 32 | ms | — | Frame length of Silero VAD at 16 kHz (512 samples) |
| VAD_THRESHOLD | 0.5 | — | client `segmenter.vad_threshold` | Minimum speech probability of a speech frame: 0.1 to 0.9 |
| TRANSCRIPTION_DEVICE | `GPU` | — | client `transcription.device` | OpenVINO device of Whisper: `GPU` or `CPU` |
| EXTRA_APT_PACKAGES | (none) | — | host `.env` file: `EXTRA_APT_PACKAGES` | More Ubuntu packages for the server image |
| RENDER_GID | the group `render` of the host | — | host `.env` file: `RENDER_GID` | Group of the GPU device files |
