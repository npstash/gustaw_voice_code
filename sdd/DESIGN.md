# Design — Voice Code

The full view of the architecture. This is the source of truth for the intended architecture. For the reasons, see the ADRs and the [ADL](ADL.md). The structure follows the C4 model, levels 1 to 3.

Diagrams are Mermaid `flowchart` with C4 conventions. Values are uppercase names. Their defaults are in [Default values](#12-default-values), in [SRS.md](SRS.md#default-values), in [QAS.md](QAS.md#default-values), or in the design of the project that defines them.

Voice Code uses three services of other projects. Their designs define their interfaces:

- [DESIGN of the Agent Broker][broker]: one API for several agents. It owns the message schema. The agents are behind it. Voice Code does not call an agent directly.
- [DESIGN of the audio service][audio]: speech to text for several clients.
- [DESIGN of Persona DB][persona]: voice fingerprints and identities. Only the audio service uses it.

[broker]: https://github.com/npstash/gustaw_agent_broker/blob/main/sdd/DESIGN.md
[audio]: https://github.com/npstash/gustaw_audio_service/blob/main/sdd/DESIGN.md
[persona]: https://github.com/npstash/gustaw_persona_db/blob/main/sdd/DESIGN.md

## 1. Overview

Voice Code lets the owner speak to a coding agent while driving and hear the result. A Discord bot sends each utterance to the audio service for the speech to text. The bot sends the text to an agent through the Agent Broker. The bot speaks the reply in the voice channel.

## 2. Architectural drivers

- Functional requirements: [SRS.md](SRS.md). Main features: audio input and output (1), text interaction (2), lifecycle (3), administration (4), AI agent (5).
- Quality attributes: [QAS.md](QAS.md). Main drivers: time from speech to command (QAS-001), time from reply to speech (QAS-002), push of agent events (QAS-003), recovery (QAS-004, QAS-007, QAS-008), security (QAS-010, QAS-011), silence detection in a car (QAS-014), start time (QAS-015).
- Constraints:
  - All components are free. Discord is the only remote service of Voice Code for the conversation. GitHub and Hugging Face are used only for git and for model downloads.
  - The target platform is Ubuntu Server 26.04 LTS. Each process container runs in a Docker container (section 9). Python 3.14 in the images; 3.12 or later for the tests.
  - The audio service does the speech recognition on the GPU of the target machine (section 9.1).
  - The voice client uses the agents only through the Agent Broker.
  - pip installs the Python dependencies. The image adds the system packages (section 9.3).

## 3. System context (C4 level 1)

System boundary: the voice client is inside the system. The Agent Broker and its agents, the audio service, Persona DB, the vault of the project and Docker are outside.

```mermaid
flowchart TD
    O["Owner<br/><i>person, Discord app on the phone</i>"]
    D["Discord<br/><i>external system</i>"]
    S["Voice Code<br/><i>this system</i>"]
    AS["Audio service<br/><i>external system, project gustaw_audio_service</i>"]
    PD["Persona DB<br/><i>external system, project gustaw_persona_db</i>"]
    AB["Agent Broker<br/><i>external system, project gustaw_agent_broker</i>"]
    AG["Agents<br/><i>external systems behind the broker, e.g. the Claude server</i>"]
    H["Hugging Face<br/><i>external system</i>"]
    V[("Vault<br/><i>repository tool</i>")]
    DK["Docker engine<br/><i>host</i>"]
    P["Phone app<br/><i>future client</i>"]

    O -->|speaks, types, reads, listens| D
    D <-->|voice and text, Discord gateway| S
    S -->|clips, HTTP on 127.0.0.1| AS
    AS -->|fingerprints, HTTP on 127.0.0.1| PD
    S -->|commands, events, HTTPS| AB
    AB -->|commands, events| AG
    S -->|downloads models, HTTPS| H
    S -->|reads secrets| V
    DK -->|starts, restarts| S
    P -.->|commands, events, HTTPS| AB
```

- **Owner:** The only user. Speaks and types in Discord. Maintains the system through the Discord text channels.
- **Discord:** Carries the voice channel, the text channel, the log channel and the command channel.
- **Audio service:** Changes each clip to text. On request, it tells who spoke ([DESIGN of the audio service][audio]).
- **Persona DB:** Holds the voice fingerprints and the identities. The audio service uses it; Voice Code does not call it.
- **Agent Broker:** Gives one API for several agents ([DESIGN of the Agent Broker][broker]). It controls the container of each agent.
- **Agents:** The coding agents behind the Agent Broker, e.g. the Claude server (project gustaw_claude_server) and OpenCode. Voice Code knows them only by their names at the broker.
- **Hugging Face:** The source of the voices and of the voice activity detection model.
- **Vault:** The secrets: the repository `vault-voice_code` (VAULT). See [maya/tools/auth](https://github.com/npstash/maya-agent-kit/blob/main/tools/auth/README.md).
- **Docker engine:** Starts and restarts the container with the restart policy of the Compose file.
- **Phone app:** A future client of the Agent Broker. It is not implemented. The Agent Broker is reachable on the LAN.

## 4. Containers (C4 level 2)

```mermaid
flowchart TD
    D["Discord"]
    AS["Audio service<br/><i>external system</i>"]
    AB["Agent Broker<br/><i>external system</i>"]
    subgraph S["Voice Code"]
        VC["Voice client<br/><i>Python, Pycord, Piper, Silero, client library of the Agent Broker</i><br/>component discord_voice_code"]
    end
    DK["Docker engine<br/><i>Compose, restart policy</i>"]

    D <-->|voice, text, Discord gateway| VC
    VC -->|clips, HTTP on 127.0.0.1| AS
    VC -->|commands, HTTPS, basic auth| AB
    AB -->|events, SSE over HTTPS| VC
    DK -->|starts, restarts| VC
```

| Container | Technology | Responsibility | Folder |
| --- | --- | --- | --- |
| Voice client | Python, Pycord, Piper, Silero VAD, aiohttp, client library of the Agent Broker | Audio work: capture, segmentation, denoise, speech output. Sends each clip to the audio service. Owner check, guard. Agent selection and the session of each agent. Typed commands. The Discord maintenance channels. The command-line mode. Checks the allowed users. | [components/discord_voice_code](../components/discord_voice_code/README.md) |

- The container runs on the target machine with the host network.
- It has its own Docker image, configuration files, state folder, log file and watchdog.
- Docker Compose defines the container with the restart policy `unless-stopped` (section 9.2).

## 5. Components (C4 level 3)

The component `common` ([components/common](../components/common/README.md)) is a library that the voice client installs. Section 5.1 describes it. Section 5.2 refers to it.

### 5.1 common

| Component | Responsibility |
| --- | --- |
| `config` | Reads the default values and the local values (YAML) and merges them. Writes changes only to the local file and keeps its comments. Checks the types and the validators. |
| `vault` | Gets secrets from the vault through the vault tool, at the configured paths. `FakeSecrets` for tests. |
| `logs` | Log lines with time, level, component and message. The log file gets all levels. One level for each component selects the lines that go out. Log file rotation. |
| `tls` | The public TLS context with the certificate check of the OS. **MISSING:** the part that gives the client context for the certificate of the Agent Broker: `tls`, or the client library. |
| `messages` | Checks each message against `messages.schema.json` of the Agent Broker (section 8.3). Keeps no copy of the schema. |
| `sse` | Encodes and decodes Server-Sent Events. |
| `gitinfo` | Uptime, git commit and free memory for the status. The version for the start line. |

### 5.2 Voice client

```mermaid
flowchart TD
    D["Discord"]
    AS["Audio service"]
    AB["Agent Broker"]
    subgraph VC["Voice client"]
        BOT["bot<br/><i>states, pipeline, presence, watchdog</i>"]
        subgraph AL["Audio layer"]
            CAP["capture"]
            AUD["audio"]
            SEG["segmenter<br/><i>provider</i>"]
            DEN["denoiser<br/><i>provider</i>"]
            TRN["transcriber<br/><i>provider, HTTP</i>"]
            OWN["owner check"]
            ENG["engines<br/><i>Piper, Silero</i>"]
            GRD["guard"]
            FB["feedback"]
            SND["sounds"]
            PLAN["plan"]
        end
        subgraph SLY["Server layer"]
            AC["agent client<br/><i>broker client, session client, current agent</i>"]
        end
        MEN["menus"]
        LC["logchannel"]
        DL["downloader"]
        CLI["cli"]
        COM["common<br/><i>see 5.1</i>"]
    end

    D -->|audio| CAP
    CAP --> AUD --> SEG --> BOT
    BOT --> DEN
    BOT --> TRN
    TRN -->|HTTP| AS
    BOT --> OWN
    BOT --> GRD
    BOT --> FB
    SEG --> ENG
    FB --> ENG
    FB --> SND
    FB -->|audio| D
    BOT --> AC
    MEN --> AC
    CLI --> AC
    AC -->|HTTPS, SSE| AB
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
| `segmenter` | Audio | A provider, selected by SEGMENTER_PROVIDER (`silero`). Finds the start and the end of each utterance (REQ-015, REQ-016, REQ-145). Cuts the audio after the last speech. One segmenter for each speaker. Works on the audio that is not denoised. |
| denoiser | Audio | A provider, selected by DENOISER_PROVIDER (`none`). Clip in, clip out (REQ-144). |
| transcriber | Audio | A provider that sends each clip to the audio service with HTTP (REQ-020, REQ-022, REQ-023). |
| owner check | Audio | When OWNER_FILTER_ENABLED (false) is true, accepts a spoken command only from OWNER_IDENTITY (empty) (REQ-143). |
| `engines` | Audio | Piper (speech) and Silero (voice activity detection), each behind an interface. Loads all models at start (REQ-006). |
| `guard` | Audio | Checks and removes the guard phrase (REQ-021). |
| `feedback` | Audio | Spoken output sentence by sentence, status cues and spoken messages (REQ-033 to REQ-044). |
| `sounds` | Audio | Makes sounds 1, 2 and 3 in code. |
| `plan` | Audio | Gives the model folders and files of each stage and language (REQ-006, REQ-077). |
| agent client | Server | The broker client and the session client of the Agent Broker. The current agent and the session of each agent (REQ-140 to REQ-142). Commands and their delivery (REQ-027). The streams (QAS-004, QAS-007). |
| `menus` | — | The command channel and its menus (UI-02). The change of agent (REQ-141). |
| `logchannel` | — | Sends the log lines of the voice client and the `log` events of the agents to the log channel. The component of an agent line is the name of the agent. Merges similar lines. Drops the lowest level when too many lines wait (REQ-087). |
| `downloader` | — | Downloads the model files from Hugging Face repositories at fixed revisions, or from URLs. Marks each completed download (REQ-077). |
| `cli` | — | The command-line mode (UI-04). |
| `install_pycord` | — | Installs Pycord from the archive of the pinned commit, with a patch. |
| `settings` | — | The configuration of the voice client: validators, keys that apply at once (section 8.5). |
| `common` | — | See section 5.1. |

The implementation selects the module names of the denoiser, the transcriber, the owner check and the agent client ([TODO.md](TODO.md)).

- The audio layer and the server layer are separate. Each can be tested by hand without the other.
- The server layer has three inputs: speech through the audio layer, typed commands and the command-line mode.
- All models of the voice client stay in memory from the start (REQ-006). Nothing is loaded on demand.
- The text after the guard goes to the agent. The voice client does not change the text. The command has the mode `voice`. The agent repairs the recognition errors, e.g. with the rule voice-mode of maya-agent-kit.

Segmenter:

- SEGMENTER_PROVIDER (`silero`) selects the provider. The provider `silero` is the implementation below.

Voice activity detection:

- Engine: Silero VAD (ONNX, onnxruntime, CPU). One model; one state for each speaker.
- Frames of VAD_FRAME (32 ms). A frame is speech if the probability is at least VAD_THRESHOLD (0.5).
- Silero ignores steady car noise. webrtcvad marked all car noise as speech (benchmark of 2026-10-27).

Denoiser:

- DENOISER_PROVIDER (`none`) selects the provider.
- The denoiser works on a finished clip, before the clip goes to the audio service.
- The interface is: clip in, clip out. The provider `none` returns the clip with no change.

Speech to text:

- The audio service does the speech to text ([DESIGN of the audio service][audio], section 6.1). The voice client loads no speech recognition model.
- The transcriber sends `POST /v1/audio/transcriptions` to AUDIO_SERVICE_URL (`http://127.0.0.1:38445`). Section 6.1 gives the fields.
- The preferences select the model in the audio service. A clip of up to TRANSCRIPTION_SWITCH (10 s) gets `quality,performance`: the accurate model. A longer clip gets `performance,quality`: the fast model. Both are performance requests (REQ-023).
- The voice client sends no language. The audio service detects the language of each clip (REQ-007).
- The voice client always asks for `verbose_json`. It uses the `text` of the result. It writes the detected language to the log at DEBUG.
- The audio service is not reachable or answers with an error: the voice client speaks the message "error", drops the utterance and logs an ERROR (REQ-020).
- The audio service answers `429`: the voice client tries again until DELIVERY_TIMEOUT (30 s) ends. It waits the time of the header `Retry-After` before each try.

Owner check:

- OWNER_IDENTITY (empty) is the ID of the owner in Persona DB.
- The owner check is on only if OWNER_IDENTITY is set and OWNER_FILTER_ENABLED (false) is true.
- Off: the voice client sends no `speakers` field and accepts the command of each speaker.
- On: the voice client sends `speakers=identify`. It accepts the command only if the `identity` of the speaker in the result is OWNER_IDENTITY.
- On, and the identity is another identity: the voice client drops the command with no spoken message and logs it at INFO.
- On, and `speakers_status` is `not_possible` or the identity is missing: the voice client rejects the command and says so (REQ-143).
- The check works only when the audio service has a real speaker provider.
- The owner check comes before the guard (REQ-021). The guard does not get a command that the owner check drops or rejects.

Agent client:

- The voice client uses the client library of the Agent Broker ([DESIGN of the Agent Broker][broker], section 6.4).
- One broker client with CLIENT_ID (`voice_code`). It reads the broker stream: the lifecycle and log events of the agents.
- AGENT (`claude`) gives the default agent. A numbered command in the command channel changes the current agent (REQ-141, UI-02). The state folder holds the current agent.
- The state folder holds one session ID for each agent.
- For the current agent, the voice client takes the stored session ID. If it has none, or the session is gone, it creates a session and stores the new ID (REQ-142).
- The session is gone when the Agent Broker answers `404` for the session stream or for a command. After a `404` for a command, the voice client drops that command and says so (REQ-142).
- The command-line mode selects the agent and the session with the same rules.
- The workspace of a new session is WORKSPACE (`voice_code_workspace`), one value for each agent. For this default value only, the voice client sends `force`.
- One session client is open at a time. After a change of agent, the old session client stays until it expects no more events. Then it closes (section 7.6).
- A change to another session of the same agent is out of scope.

Speech output:

- Engine: Piper (ONNX, onnxruntime, CPU). One medium voice for each language, both in memory.
- `feedback` cuts a text into sentences. It makes the speech of the first sentence, starts to play it, and makes the speech of the next sentence while one plays (REQ-034). The output lock stays with one text until its last sentence ends.

## 6. Interfaces

### 6.1 Container interfaces

**Voice client: Agent Broker.** The voice client uses the client library of the Agent Broker ([DESIGN of the Agent Broker][broker], sections 6.1 and 6.4). HTTPS to BROKER_URL (`https://localhost:38443`), with the login of the vault entry `Agent Broker API 01` (section 8.6). The voice client trusts the certificate of the Agent Broker (section 9.2). It uses:

| Part | Use |
| --- | --- |
| Broker client | Made with BROKER_URL and CLIENT_ID (`voice_code`). Reads the broker stream. Lists the agents (menus 1 and 6). Starts, stops and restarts the current agent (menus 2 to 4). Reads and sets the configuration of the current agent (menus 7 and 9). Creates a session, or returns a session client for a stored session ID. |
| Session client | Sends the commands with the mode (`voice` or `text`). Gives the events of the session stream. Closes after a change of agent. |

**Voice client: audio service.** HTTP, `POST /v1/audio/transcriptions` at AUDIO_SERVICE_URL (`http://127.0.0.1:38445`) ([DESIGN of the audio service][audio], section 6.1). Form fields:

| Field | Value |
| --- | --- |
| `file` | The clip after the denoiser, WAV with 16 kHz mono PCM |
| `model` | `auto` |
| `prompt` | VOCABULARY_PROMPT |
| `preferences` | `quality,performance` up to TRANSCRIPTION_SWITCH (10 s); `performance,quality` for a longer clip |
| `speakers` | `identify` only when the owner check is on (section 5.2); no field when it is off |
| `response_format` | `verbose_json`, always |

**Voice client: Discord.**

| Interface | Description |
| --- | --- |
| Voice channel, audio in | Speech of the allowed users (UI-01). |
| Voice channel, audio out | Sounds, status cues, replies and spoken messages. |
| Text channel | Typed commands in; replies and reactions out (UI-01). Needs the Message Content intent. |
| Text chat of the voice channel | Not used (REQ-139). |
| Command channel | Numbered commands in; answers and menus out (UI-02). |
| Log channel | Log lines out (UI-03). |

**Voice client: command line.**

| Operation | Description |
| --- | --- |
| `run.sh cli` | Host: the command-line mode in the container of the voice client: commands on standard input, events on standard output (UI-04). |
| `run.sh qas` | Host: the tests on the target machine in the container of the voice client (QAS-001, QAS-002, QAS-014, QAS-015). |
| `run.sh build` | Host: builds the image one time from the current commit. |
| `run.sh download` | Host: only the model download (REQ-077), in the container. |
| `run.sh test` | Installs the test dependencies in a venv and runs the tests. CI uses it. |

**common: command line.** `test` runs the tests.

**voice_code: update.** `update.sh` on the host pulls the repository, builds the image and runs `docker compose up -d` (section 7.4).

### 6.2 Component interfaces

| Component | Interface | Used by |
| --- | --- | --- |
| `settings` | Load the default and local configuration; keys that apply at restart; resolve a path | `bot`, `cli` |
| `config` | Configuration file: get, set, items, save; validators | `settings`, `menus` |
| `vault` | Secrets: open, get; fake secrets for tests | `bot`, `cli` |
| `logs` | Logger of a component; set and read levels; setup; handlers | all |
| `tls` | Public TLS context | `downloader`, `bot` |
| `messages` | Validate a message or an event against the schema of the Agent Broker; error body | `api` |
| `sse` | Encode an event; decode a stream | `api` |
| `gitinfo` | Uptime, git commit, version, free memory | `bot` |
| `bot` | Run the bot; audio callback | `__main__` |
| `capture` | Audio sink and audio source for Pycord | `bot` |
| `audio` | Downmix, resample, conversion for Discord | `capture`, `bot`, `feedback` |
| `segmenter` | Feed audio, check time; returns an utterance | `bot` |
| denoiser | Clip in, clip out | `bot` |
| transcriber | Clip in; text and, on request, the speaker identity out | `bot` |
| owner check | Accept or reject a transcription result | `bot` |
| `engines` | Voices and voice activity detection | `feedback`, `segmenter` |
| `guard` | Apply the guard phrase to a text | `bot` |
| `feedback` | Say a text sentence by sentence or a message key; play a sound; status cues | `bot` |
| `sounds` | PCM of sounds 1, 2 and 3 | `bot` |
| `plan` | Model names and files of each language | `bot`, `downloader` |
| agent client | Current agent, change of agent, session of the current agent, send a command, wait for a state, configuration of an agent; event callback | `bot`, `menus`, `cli` |
| `menus` | Handle a text of the command channel | `bot` |
| `logchannel` | Log handler that sends batches to a channel | `bot` |
| `downloader` | Fetch the model files | `bot` |
| `cli` | Command-line entry point | `run.sh cli` |
| `install_pycord` | Install the pinned Pycord archive | image build |

## 7. Key flows

### 7.1 Spoken command

```mermaid
sequenceDiagram
    actor U as Owner
    participant D as Discord
    participant VC as Voice client
    participant AS as Audio service
    participant AB as Agent Broker
    participant AG as Agent
    U->>D: speaks
    D->>VC: audio packets
    VC->>VC: segmenter ends the utterance (sound 2)
    VC->>VC: denoiser
    VC->>AS: POST /v1/audio/transcriptions (WAV, model auto, preferences, prompt)
    AS-->>VC: result (text, language, and speakers if the owner check is on)
    VC->>VC: owner check, guard
    VC->>AB: POST /agents/{agent}/sessions/{id}/commands (mode voice)
    AB->>AG: command
    AG-->>AB: accepted
    AB-->>VC: 202 accepted (sound 3)
    loop while the agent works
        AG-->>AB: status
        AB-->>VC: SSE status
        VC->>D: status cue every NARRATION_INTERVAL
    end
    AG-->>AB: reply (message, language)
    AB-->>VC: SSE reply
    VC->>D: speech of the reply, text of the reply
    VC->>D: sound 1 (listening)
```

### 7.2 Typed command

```mermaid
sequenceDiagram
    actor U as Owner
    participant D as Discord
    participant VC as Voice client
    participant AB as Agent Broker
    participant AG as Agent
    U->>D: types a message in the text channel
    D->>VC: message
    VC->>AB: POST /agents/{agent}/sessions/{id}/commands (mode TYPED_MODE)
    opt the session is busy
        AB-->>VC: 409 busy, or state working
        VC->>D: reaction ⏳, the command waits in the queue, no time limit
        AB-->>VC: state idle
        VC->>D: remove ⏳
        VC->>AB: POST .../commands (the same ID)
    end
    loop other reason, up to DELIVERY_TIMEOUT
        AB-->>VC: no connection, 503 agent_unavailable, or state stopped
        VC->>D: every DELIVERY_NOTICE_INTERVAL: spoken reason, "please wait, retrying"
        VC->>AB: POST .../commands (the same ID)
    end
    alt accepted
        AB->>AG: command
        AG-->>AB: accepted
        AB-->>VC: 202 accepted
        VC->>D: reaction 👍
        AG-->>AB: reply
        AB-->>VC: SSE reply
        VC->>D: reply as text, and as speech in the voice channel
    else DELIVERY_TIMEOUT ends
        VC->>D: spoken reason, "command delivery failed", no reaction
    end
```

- `503` `agent_unavailable` of the Agent Broker is the reason "unreachable" (REQ-027). The voice client waits and tries again.

### 7.3 Reconnect and reply replay

```mermaid
sequenceDiagram
    participant VC as Voice client
    participant AB as Agent Broker
    participant AG as Agent
    VC-xAB: session stream breaks, or no data for HEARTBEAT_TIMEOUT
    VC->>VC: speak "unreachable" one time, if no command is in delivery
    loop until the stream works
        VC->>AB: GET /agents/{agent}/sessions/{id}/events
    end
    AB->>AG: session stream
    AG-->>AB: state
    AB-->>VC: state
    opt last reply not older than REPLY_REPLAY and no stream got it
        AG-->>AB: reply
        AB-->>VC: reply
    end
```

- HEARTBEAT_TIMEOUT (45 s) is defined in the [DESIGN of the Agent Broker][broker], section 12.
- The session client of the client library tries again every RECONNECT_INTERVAL (5 s). The [DESIGN of the Agent Broker][broker], section 12, defines it.

### 7.4 Update of the code

```mermaid
flowchart TD
    A["Owner runs update.sh on the host"] --> B["Pull the repository"]
    B --> C["Build the image<br/>docker compose build"]
    C --> D["Start the container<br/>docker compose up -d"]
    E["A container ends"] --> F["Docker starts it again<br/>restart policy unless-stopped, same image"]
```

- Only `update.sh` changes the code of a container. A restart of a container does not update the code.
- The Compose file defines the container of the voice client (section 9.5). Each other project has its own Compose file.

### 7.5 Server configuration change

```mermaid
sequenceDiagram
    actor U as Owner
    participant VC as Voice client
    participant AB as Agent Broker
    participant AG as Agent
    U->>VC: 9 (server configuration)
    VC->>AB: GET /agents/{agent}/config
    AB->>AG: read the configuration
    AG-->>AB: ConfigValues
    AB-->>VC: ConfigValues
    VC-->>U: numbered parameters
    U->>VC: [number] [value]
    VC->>AB: PUT /agents/{agent}/config/{key}
    AB->>AG: set the value
    AG->>AG: apply and save
    AG-->>AB: ConfigSetResult (now or at_restart)
    AB-->>VC: ConfigSetResult
    VC-->>U: answer
```

- `{agent}` is the current agent. The server log levels of menu 7 also act on the current agent (REQ-064).

### 7.6 Change of agent

```mermaid
sequenceDiagram
    actor U as Owner
    participant VC as Voice client
    participant AB as Agent Broker
    U->>VC: 6 (agent) in the command channel
    VC->>AB: GET /agents
    AB-->>VC: AgentList
    VC-->>U: numbered agents
    U->>VC: [number] [name]
    VC->>VC: make the new agent the current agent, store it in the state folder
    VC->>VC: take the stored session ID of the new agent
    opt no stored session ID, or the session is gone
        VC->>AB: POST /agents/{agent}/sessions (client CLIENT_ID, workspace WORKSPACE, force only for the default)
        AB-->>VC: 201 Session
        VC->>VC: store the new session ID for the agent
    end
    VC->>AB: new session client: GET /agents/{agent}/sessions/{id}/events
    AB-->>VC: state
    VC->>VC: the old session client stays until it expects no more events, then closes
```

- At start, the voice client takes the session of the current agent with the same steps (REQ-142).
- The `menus` component handles the command (UI-02). An unknown name gives an error line and no change.
- The session is gone when the Agent Broker answers `404` for the session stream or for a command.

## 8. Data model

### 8.1 State of the agents

Voice Code keeps no state of an agent. Each agent keeps its sessions behind the Agent Broker. The voice client keeps only the session ID of each agent (section 8.2).

### 8.2 State of the voice client

| Item | Where | Content |
| --- | --- | --- |
| Bot state | memory | Listening, Working or Speaking |
| Latest status | memory | The last `status` event |
| Loaded models | memory | The Piper voice of each language, the Silero model |
| Log buffer | memory | Up to LOG_BUFFER_LINES (500) lines that wait for the log channel, and the counts of the dropped lines |
| Current agent | state file | The name of the current agent |
| Session IDs | state file | One session ID for each agent |
| Session clients | memory | The session client of the current agent; for a short time after a change of agent, also the old one |

The state file is one JSON file in the state folder (section 8.7). The implementation selects its name ([TODO.md](TODO.md)).

### 8.3 Message schemas

The Agent Broker owns the message schema: `messages.schema.json` ([DESIGN of the Agent Broker][broker], section 8.2). Voice Code keeps no copy. The voice client reads the file from the folder of the Agent Broker that `dependencies.txt` gives. A message that does not agree with its schema is an error.

Notice kinds of the agents that the voice client handles:

| Kind | Meaning |
| --- | --- |
| `lifecycle` | The Claude session started, was resumed, is new, stopped, crashed, or was interrupted. |
| `command_failed` | A command ended with an error result. `text` holds the error text of the agent. |
| `command_dropped` | The silence check ends the process of the session. The open command is dropped. |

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

The implementation adds the key and the texts of the message for a command that the owner check rejects (REQ-143, [TODO.md](TODO.md), step 9).

### 8.5 Configuration files

The voice client has two YAML files (REQ-101):

- The default values: `config/config.yaml`, committed, in the image.
- The local values: `.local_assets/config/local.yaml` in the state folder of the component, on the host. It holds only the keys that differ from the defaults. The menus and `PUT /config/{key}` write only this file (REQ-103). The owner can edit it by hand.

At start, the local values replace the defaults of the same keys. A local key that the defaults do not have gets a WARNING and is not used (REQ-105). A relative path starts at the folder of the component. The files hold no secrets, only the names of vault entries. The committed default files are the reference:

- [config.yaml](../components/discord_voice_code/config/config.yaml)

| Section | Container | Content |
| --- | --- | --- |
| `discord` | client | Guild ID; IDs of the voice, text, log and command channels; ALLOWED_USERS (the owner), TYPED_MODE (`text`) |
| `segmenter` | client | VAD_THRESHOLD (0.5), SILENCE_TIMEOUT (2500 ms), POST_SPEECH_AUDIO (150 ms), MIN_UTTERANCE (500 ms), MAX_UTTERANCE (90000 ms) |
| `guard` | client | GUARD_ENABLED (false), GUARD_PHRASE (`do it`) |
| `language` | client | SUPPORTED_LANGUAGES (`en`, `pl`), DEFAULT_LANGUAGE (`en`) |
| `transcription` | client | TRANSCRIPTION_SWITCH (10 s), VOCABULARY_PROMPT |
| `vad` | client | The Silero model |
| `feedback` | client | The Piper voice of each language, NARRATION_INTERVAL (15 s), STATUS_COOLDOWN (10 s) |
| `watchdog` | client | HEARTBEAT (60 s), VOICE_REJOIN (10 s) |
| `logging` | client | The level of each component: LOG_LEVEL (INFO). It selects the lines that go to the log channel. |
| `models` | client | Each model: a Hugging Face repository with a fixed revision and an optional list of its files, or a list of file URLs with SHA-256 |
| `credentials` | client | VAULT and the vault entry of each secret |
| The implementation selects it | client | SEGMENTER_PROVIDER (`silero`), DENOISER_PROVIDER (`none`), AUDIO_SERVICE_URL (`http://127.0.0.1:38445`), OWNER_IDENTITY (empty), OWNER_FILTER_ENABLED (false), AGENT (`claude`), CLIENT_ID (`voice_code`), WORKSPACE (`voice_code_workspace`), BROKER_URL (`https://localhost:38443`) |

When a change applies:

- A change by hand applies after a restart of the container.
- A change from a menu applies at once, except for the keys in the table below.
- The process keeps the start values of these keys until it restarts. The menus show when each change applies.

| Container | Keys that apply only after a restart |
| --- | --- |
| Voice client | All keys, except: `discord.text_channel_id`, `discord.command_channel_id`, `discord.allowed_user_ids`, `discord.typed_mode`, `guard.*`, `feedback.narration_interval_s`, `feedback.status_cooldown_s`, `watchdog.*`, `logging.levels.*` |

- **MISSING:** when a change of each new key of the voice client applies.
- The voice client refuses a value that stops its next start, e.g. a model name that is not in `models`.

### 8.6 Vault entries

The vault is the repository `vault-voice_code` (VAULT). It holds only the secrets of the voice client.

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Agent Broker API 01` | `username`, `password`: a copy of the login of the Agent Broker | Voice client |
| `Hugging Face nespambox@gmail.com` | `token` | `downloader` |

- The Agent Broker keeps its TLS key in its own vault ([DESIGN of the Agent Broker][broker], section 8.4).
- The clone on the host enrols one time: `enrol`, then `approve-enrol` in a trusted clone. Its key file is `vaults/vault-voice_code/clone.[name].key`. In the container, the key file is plain, because a container has no OS keyring. Only the account of the container (UID 1000) can read it.
- The Compose file mounts the vault folder of the host into the container, with write access: the vault tool writes its access log there.
- The container needs no GitHub credential for the code: `update.sh` pulls on the host. See [clone-keys.md](https://github.com/npstash/maya-agent-kit/blob/main/tools/auth/docs/clone-keys.md).

### 8.7 Local files

All local files are in the gitignored `.local_assets/` of each component. This folder is the state folder: the Compose file mounts it into the container. It stays when the image or the container changes.

| File | Component | Content |
| --- | --- | --- |
| `config/local.yaml` | client | The local configuration values (section 8.5) |
| `logs/` | client | Log files with all levels (LOG_FILE_SIZE (5 MB), LOG_FILE_COUNT (5 files)) |
| `models/` | client | The model files of the downloader, one folder for each model |
| The state file; the implementation selects the name | client | JSON: the current agent and the session ID of each agent (section 8.2) |
| `build/` | client | The build context of the last image (section 9.5) |

## 9. Deployment

- Deployment and configuration: [INSTRUCTIONS.md](../INSTRUCTIONS.md).
- The changes to the OS of the target machine and how to undo them: [deployment/nuc15_changes.md](../deployment/nuc15_changes.md).

### 9.1 Target machine

```mermaid
flowchart TD
    subgraph N["nuc15 — Ubuntu Server 26.04 LTS"]
        U["update.sh<br/><i>host, run by the owner</i>"]
        subgraph CL["clone: projects/voice_code, maya, vaults/vault-voice_code, Agent Broker"]
            CF["compose.yaml"]
        end
        subgraph DK["Docker, host network, restart policy unless-stopped"]
            CS["Claude server container<br/>claude_code_server<br/><i>other project</i>"]
            VC["Voice client container"]
            AB["Agent Broker container<br/><i>other project</i>"]
            AS["Audio service container<br/><i>other project, GPU, NPU</i>"]
            PD["Persona DB container<br/><i>other project</i>"]
            OC["OpenCode container<br/><i>other project</i>"]
        end
        U -->|pull, build, up| CF
        CF --> VC
        VC -->|HTTPS| AB
        VC -->|HTTP| AS
        AB -->|agent API| CS
        AB --> OC
        AB -->|Docker socket, restart| CS
        AS --> PD
    end
```

| Item | Value |
| --- | --- |
| Name | `nuc15`, LAN address 192.168.100.209 (Wi-Fi) |
| Model | ASUS NUC 15 Pro+ |
| CPU | Intel Core Ultra 5 225H, 14 cores (4 P, 8 E, 2 LP E), AVX2, AVX-VNNI |
| GPU | Intel Arc 130T (integrated, 7 Xe cores). It uses the main memory: no own memory. The audio service uses it. |
| NPU | Intel AI Boost (NPU 3720). The audio service uses it. |
| Memory | 32 GB (30 GB usable) |
| OS | Ubuntu Server 26.04.1 LTS, kernel 7.0 |
| Host software | Docker Engine with Compose and buildx, git. The NAS of the machine is not part of the system. |

### 9.2 Processes and network

- Docker Compose defines the voice client with the restart policy `unless-stopped`. Docker starts it again after an end and at boot, unless the owner stopped it.
- The image holds the code. `update.sh` on the host pulls, builds and runs `docker compose up -d` (section 7.4). A restart of the container does not update the code.
- The container uses the network of the host.
- The voice client connects to the Agent Broker at BROKER_URL (`https://localhost:38443`). It connects to the audio service at AUDIO_SERVICE_URL (`http://127.0.0.1:38445`). The firewall of the host is off.
- The container runs as UID and GID 1000, the account of the owner on the host. It has no GPU device files.
- The voice client trusts the certificate of the Agent Broker from the folder of the Agent Broker ([DESIGN of the Agent Broker][broker], section 9). It checks the certificate and the host name.
- Connections to public services (Discord, Hugging Face) use the certificate check of the OS through `truststore`.
- A future phone app is a client of the Agent Broker.

### 9.3 Dependencies

| Dependency | Container | Use |
| --- | --- | --- |
| `py-cord` (archive of pull request 3159) | Voice client | Discord and DAVE voice receive. Needs `davey`, `PyNaCl` and `libopus0`. `install_pycord.py` installs it. |
| `davey` | Voice client | DAVE encryption |
| `piper-tts` (with `onnxruntime`) | Voice client | Speech |
| `onnxruntime` | Voice client | Silero VAD |
| `soxr`, `numpy` | Voice client | Resampling |
| Client library of the Agent Broker | Voice client | Broker client and session client. From the folder of the Agent Broker that `dependencies.txt` gives. |
| `messages.schema.json` of the Agent Broker | Voice client | The message schema. From the folder of the Agent Broker. |
| `aiohttp` | Voice client | HTTP client and server, SSE |
| `ruamel.yaml` | Voice client | Configuration |
| `cryptography` | Voice client | Vault |
| `jsonschema` | Voice client | Check of the messages |
| `truststore` | Voice client | Certificate check of the OS |
| `pytest` | Voice client | Tests |
| Ubuntu packages | Voice client | `python3`, `python3-venv`, `ca-certificates`, `git` |
| Ubuntu packages, voice client image | Voice client | `libopus0`. No Intel GPU runtime. |
| Docker Engine, Compose, buildx | Host | Image and container |

- The voice client has two requirement files. `requirements.txt` holds the server layer and the command-line mode. `requirements-audio.txt` holds Discord and the model libraries. The test path installs only `requirements.txt` and `requirements-dev.txt`.
- voice_code finds the Agent Broker through `dependencies.txt` (rule submodule-dependencies of maya-agent-kit).

### 9.4 Tests

- CI (GitHub Actions of the repository voice_code) tests `common` and the server layer of the voice client. It checks out the public repository `maya-agent-kit` in the layout of section 9.5. It uses a fake server and fake secrets (QAS-013).
- The repository of the Agent Broker is private. CI skips the tests that need the files of the Agent Broker: the client library and the schema.
- Tests of the voice logic have the pytest mark `voice`. CI does not run them.
- A test that needs an element of the target environment has the pytest mark `target`. `run.sh test` and CI do not run these tests.
- Each such test also has a mark `target_<element>` for each element that it needs. A test can need more than one element.

| Mark | Element | Tests |
| --- | --- | --- |
| `target_machine` | The hardware of the target machine (section 9.1). The time limits of QAS.md apply only there. | QAS-001, QAS-002, QAS-015 |
| `target_models` | The model files of the voice client. | QAS-002, QAS-014, QAS-015 |
| `target_audio` | The audio service. | QAS-001 |
| `target_agent` | A real agent behind the Agent Broker. | The tests of the agent client with a real agent |

- `run.sh qas` runs the tests with the mark `target` of the voice client in its container.
- `-m target_<element>` selects the tests of one element.
- The samples of the QAS tests are in `components/discord_voice_code/tests/fixtures/audio/`.
- The audio of Discord is tested by hand, with the bot in Discord.

### 9.5 Images

- `update.sh` builds the image from the clone of the host (`docker compose build`). The build context is `.local_assets/build/` of the component. It holds `git archive` of the current commit of voice_code and of `maya/tools/auth`. It also holds the client library, the schema and the certificate of the Agent Broker. Thus the image holds only committed code.
- The image has the layout of the workspace: `/workspace/projects/voice_code/`, `/workspace/maya/tools/auth/`, `/workspace/vaults/vault-voice_code/` (mounted). The voice client finds `maya-agent-kit`, the vault and the Agent Broker with `dependencies.txt` of voice_code, in the clone and in the image (rule submodule-dependencies of maya-agent-kit).
- The Agent Broker files are in the image at `/workspace/projects/gustaw/gustaw_agent_broker/` (workspace layout). The build context holds only the needed files, from `git archive HEAD` of the broker clone.
- Base image: `ubuntu:26.04`. Python 3.14 of Ubuntu; a venv with the pinned requirements.
- The Compose file is `compose.yaml` in the voice_code folder. It names the image, the container, the restart policy, the mounts and the network.
- The vault has no fixed path: `update.sh` finds the vault folder with `dependencies.txt` and gives it to Compose.

| Mount (host → container) | Container |
| --- | --- |
| `components/discord_voice_code/.local_assets/` → the same path in `/workspace` | Voice client |
| The folder of VAULT on the host → `/workspace/vaults/vault-voice_code` | Voice client |


## 10. Architecture decisions

The full reasons are in the ADRs and the [ADL](ADL.md).

- [ADR-20261003-server_client_split](adr/ADR-20261003-server_client_split.md): Split the system into a Claude server and a voice client.
- [ADR-20261027-move_to_nuc15](adr/ADR-20261027-move_to_nuc15.md): Move Voice Code to nuc15, Ubuntu and Docker, with new speech models.
- [ADR-20261115-service_split](adr/ADR-20261115-service_split.md): Use an agent broker and an audio service; move the Claude server to its own project.

## 11. Open issues

The open issues are in [TODO.md](TODO.md).

## 12. Default values

| Name | Default | Unit | Configuration key | Meaning |
| --- | --- | --- | --- | --- |
| SEGMENTER_PROVIDER | `silero` | — | client; the implementation selects it | Segmenter provider |
| DENOISER_PROVIDER | `none` | — | client; the implementation selects it | Denoiser provider |
| AUDIO_SERVICE_URL | `http://127.0.0.1:38445` | — | client; the implementation selects it | Address of the audio service |
| OWNER_IDENTITY | empty | — | client; the implementation selects it | Identity of the owner in Persona DB; empty means no check |
| OWNER_FILTER_ENABLED | false | — | client; the implementation selects it | Owner check on or off; on needs OWNER_IDENTITY too |
| AGENT | `claude` | — | client; the implementation selects it | Default agent |
| CLIENT_ID | `voice_code` | — | client; the implementation selects it | Client ID at the Agent Broker |
| WORKSPACE | `voice_code_workspace` | — | client; the implementation selects it | Workspace of a new session, for each agent |
| BROKER_URL | `https://localhost:38443` | — | client; the implementation selects it | Address of the Agent Broker |
| VAD_FRAME | 32 | ms | — | Frame length of Silero VAD at 16 kHz (512 samples) |
| VAD_THRESHOLD | 0.5 | — | client `segmenter.vad_threshold` | Minimum speech probability of a speech frame: 0.1 to 0.9 |
| EXTRA_APT_PACKAGES | (none) | — | host `.env` file: `EXTRA_APT_PACKAGES` | More Ubuntu packages for the server image |
