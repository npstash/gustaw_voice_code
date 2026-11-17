# ADR-20261115-service_split: Use an agent broker and an audio service; move the Claude server to its own project

- ADL entry: `20261115-01` to `20261115-27`, `20261117-09` to `20261117-13` in [ADL.md](../ADL.md)
- Name: Nestor
- Commit: 40d86ef1d4e4
- Status: Accepted
- Changed: 2026-11-17. The Claude server moves to its own project `gustaw_claude_server` (ADL `20261117-09` to `20261117-13`).

## Context

Voice Code has two containers on nuc15 ([DESIGN.md](../DESIGN.md), section 4):

- The voice client does all audio work: speech detection, speech to text with Whisper on the GPU, text to speech.
- The Claude server holds one Claude Code session and gives an HTTPS API with an event stream.

The owner made a draft of a larger architecture for nuc15. Voice Code is one part of it. Three needs come from the draft:

- **More than one agent.** OpenCode runs on nuc15 as a second coding agent. The voice client must be able to use it.
- **More than one client.** A future RAG client must use the agents and the speech to text. Its recordings are long.
- **Speaker functions.** Voice Code must accept only the commands of the owner. Later versions must tell speakers apart.

The current design cannot give this:

- The API of the Claude server knows one agent and one session.
- Speech to text is inside the voice client. No other program can use it.
- The models are loaded in the voice client. A second user of the models would load them a second time.

Four new projects hold the reusable parts. Each one has its own design:

- [Agent Broker](https://github.com/npstash/gustaw_agent_broker/blob/main/sdd/DESIGN.md): one API for several agents.
- [Audio service](https://github.com/npstash/gustaw_audio_service/blob/main/sdd/DESIGN.md): speech to text for several clients.
- [Persona DB](https://github.com/npstash/gustaw_persona_db/blob/main/sdd/DESIGN.md): voice fingerprints and identities.
- [Claude server](https://github.com/npstash/gustaw_claude_server/blob/main/sdd/DESIGN.md): the agent for Claude Code behind the Agent Broker. It comes from voice_code (step 3).

Out of scope of this ADR: RAG and its parts, the inside of OpenCode and its model providers, the real speaker provider of the audio service, the inside of Persona DB.

## Decision

### Target architecture

```mermaid
flowchart TD
    U[Owner<br/><i>Discord app</i>] -->|voice, text| D[Discord]
    D --> VC
    subgraph VCS[voice_code]
        VC[Voice client]
    end
    subgraph CSS[gustaw_claude_server]
        CS[Claude server]
    end
    VC -->|clips, HTTP on 127.0.0.1| AS[Audio service]
    VC -->|commands, events; HTTPS| AB[Agent Broker]
    AB -->|agent API, HTTP on 127.0.0.1| CS
    AB -->|OpenCode API, HTTP on 127.0.0.1| OC[OpenCode]
    AB -->|Docker socket| DK[Docker engine]
    AS -->|HTTP on 127.0.0.1| PD[Persona DB]
    CS --> CC[Claude Code]
```

### Voice client

The voice client keeps: Discord, the segmenter, text to speech, the command handling. It gets a denoiser and an agent client. It loses the local speech to text.

**Segmenter.** The segmenter becomes a provider. SEGMENTER_PROVIDER (`silero`) selects it. The current implementation is the default.

**Denoiser.** A new provider. DENOISER_PROVIDER (`none`) selects it.

- The denoiser works on a finished clip, before the clip goes to the audio service. The segmenter works on the audio that is not denoised.
- The interface is: clip in, clip out.
- The provider `none` returns the clip with no change.

**Transcriber.** The transcriber provider calls the audio service with HTTP. The Whisper code, the Whisper models and their download leave the voice client.

- The request is a WAV file, 16 kHz mono, with `model=auto` and the vocabulary prompt.
- For a clip up to `switch_s` the preferences are `quality, performance`. For a longer clip they are `performance, quality`. Both are performance requests. This keeps the current model selection.
- AUDIO_SERVICE_URL (`http://127.0.0.1:38445`) gives the address.

**Owner check.** OWNER_IDENTITY (empty) is the ID of the owner in Persona DB.

- Empty: no check.
- Set: the voice client sends `speakers=identify`. It accepts the command only if the identity of the result is OWNER_IDENTITY.
- If the result says `not_possible`, or the identity is missing, the voice client rejects the command and says so.
- The check works only when the audio service has a real speaker provider.

**Agent client.** The voice client uses the client library of the Agent Broker.

- One broker client with CLIENT_ID (`voice_code`).
- AGENT (`claude`) gives the default agent. A slash command changes the current agent. The state folder holds the current agent.
- The state folder holds one session ID for each agent.
- For the current agent, the voice client takes the stored session ID. If it has none, or the session is gone, it creates a session and stores the new ID.
- The workspace of a new session is WORKSPACE (`voice_code_workspace`), one value for each agent. For this default value only, the voice client sends `force`.
- One session client is open at a time. After a change of agent, the old session client stays until it expects no more events, then it closes.
- A change to another session of the same agent is not a part of this change.
- The broker stream gives the lifecycle and log events of the agents.

### Claude server

The Claude server becomes an agent behind the broker.

- It leaves voice_code. It is the project `gustaw_claude_server`, in the private repository `npstash/gustaw_claude_server`.
- Only the Agent Broker calls it. voice_code knows it only as the agent `claude` of the broker.
- It has no components. It does not use or copy `common` of voice_code. It implements each function that it needs. `common` is only a reference.
- It finds the Agent Broker through its own `dependencies.txt`. The broker gives it only the schema file.

- It implements the agent API of the Agent Broker (DESIGN of the Agent Broker, section 6.2). The schema file comes from the submodule. The copy in `common` is removed.
- It holds several sessions. Each session is bound to one workspace folder under WORKSPACE_ROOT (`/workspace`).
- It stores the client ID of a session as the tag of the Claude session.
- It lists all Claude sessions of all workspaces. A session with no tag has the client `null`.
- One Claude Code process serves one open session. The process starts when a stream names the session, or at the first command.
- The process ends when no stream names the session and no command runs, after SESSION_CLOSE_GRACE (60 s).
- One command runs at a time in each session. Several sessions work in parallel.
- It keeps the language detection of the replies.
- It loses TLS and authentication. It listens on `127.0.0.1`, port SERVER_PORT (38444).
- It loses `POST /session/start`, `stop`, `restart` and `POST /server/restart`. The session stream, the broker and Docker replace them.
- It keeps `GET /status` as an operation of the agent API. `AgentStatus` replaces the content of `ServerStatus`.

### Deployment

- The launcher loop is removed. Each project has its own Docker Compose file and `update.sh`. voice_code defines the voice client. gustaw_claude_server defines the Claude server. Both use the restart policy `unless-stopped`.
- The images hold the code. `update.sh` on the host pulls, builds and runs `docker compose up -d`. A restart of a container does not update the code.
- The containers keep the host network.
- The host folder `~/repos/claude-code` is mounted as `/workspace` in the Claude server. The Compose file of gustaw_claude_server gives its path relative to the project folder. The current clone becomes the workspace `personal_workspace-01`.
- voice_code finds the Agent Broker through `dependencies.txt`. The image build takes the client library, the schema and the certificate from that folder.
- gustaw_claude_server finds the Agent Broker through its own `dependencies.txt`. Its image build takes only the schema from that folder.
- The broker restarts the container of the Claude server. The container name is `claude_code_server`.

### Secrets

| Entry in `vault-voice_code` | Change |
| --- | --- |
| `Claude Code voice_code 01` | Moved to the new vault `vault-claude_server` of gustaw_claude_server. Only the Claude server uses it. |
| `Voice Code server API 01` | Renamed to `Agent Broker API 01`. It is a copy of the login of the broker. Only the voice client uses it. |
| `Voice Code server TLS 01` | Deleted. The broker has a new key in its own vault. |
| Other entries | No change. |

`certtool` and the certificate file leave the component `common`. They are in the Agent Broker repository.

### New default values

| Name | Default | Unit | Part | Meaning |
| --- | --- | --- | --- | --- |
| SEGMENTER_PROVIDER | `silero` | — | Voice client | Segmenter provider |
| DENOISER_PROVIDER | `none` | — | Voice client | Denoiser provider |
| AUDIO_SERVICE_URL | `http://127.0.0.1:38445` | — | Voice client | Address of the audio service |
| OWNER_IDENTITY | empty | — | Voice client | Identity of the owner in Persona DB; empty means no check |
| AGENT | `claude` | — | Voice client | Default agent |
| CLIENT_ID | `voice_code` | — | Voice client | Client ID at the broker |
| WORKSPACE | `voice_code_workspace` | — | Voice client | Workspace of a new session, for each agent |
| WORKSPACE_ROOT | `/workspace` | — | Claude server | Root of the session workspaces |
| SESSION_CLOSE_GRACE | 60 | s | Claude server | Time before the process of an unused session ends |
| SERVER_PORT | 38444 (was 38443) | — | Claude server | Port on `127.0.0.1` |

## Consequences

### Earlier decisions that change

| ADL entry | Earlier decision | After this ADR |
| --- | --- | --- |
| `20261003-08` | Run one command at a time | One command at a time in each session; several sessions in parallel |
| `20261003-11`, `20261003-28` | One long-running Claude session; all commands go to it | Several sessions; a process for each open session |
| `20261003-55` | The voice client does all audio work | The audio service does speech to text |
| `20261003-58` | Write the server; no ready-made wrapper | No change for the Claude server; OpenCode is a second agent behind the broker |
| `20261003-60` | Only the voice client checks the allowed users | No change; the owner check by voice is added in the voice client |
| `20261003-61` | Clients authenticate to the server with basic authentication over HTTPS | Clients authenticate to the broker; the Claude server has no authentication and no TLS |
| `20261027-02`, `20261027-03` | The launcher loop on the host builds and runs the containers | Docker Compose with a restart policy; a host script for the update |
| `20261027-23` | The build context comes from git archive | The build context also holds files of the Agent Broker |
| `20261003-54` | Split the system into a Claude server and a voice client | The Claude server is a separate project behind the Agent Broker |
| `20261115-23` | Docker Compose runs the voice client and the Claude server | Each project has its own Compose file |

The proposed ADR [ADR-20261029-images_from_registry](ADR-20261029-images_from_registry.md) is rejected. This ADR removes the launcher in another way.

### Documents that change at acceptance

- DESIGN: sections 3 to 9 and 12. The API of section 6.1 and the schema of section 8.3 move to the Agent Broker.
- SRS: the requirements for the launcher (REQ-071 to REQ-075), the model download, the session control and the server restart. New requirements for the agent selection, the owner check, the denoiser.
- QAS: QAS-001 now includes the call to the audio service. QAS-012 (new client) is met by the broker.
- The parts of DESIGN, SRS and QAS about the Claude server move to the SDD of gustaw_claude_server.
- TODO: Whisper large-v3 gave a wrong language for one short Polish clip.

### Gains

- A second agent and a second client need no change in the Claude server.
- voice_code holds only the voice client. Its tests cover only its direct dependencies.
- One copy of the speech models serves all clients.
- A voice command has priority on the GPU over each other request.
- The update of one service does not restart the others.

### Costs and risks

- More parts: five services in place of two, and one more repository and vault. A voice command passes the audio service, the broker and an agent.
- The Claude server needs the largest change: several sessions in parallel, each with its own process.
- QAS-001 has a small margin. Measured on nuc15: Whisper turbo needs 1.0 to 1.2 s for 30 s of speech alone, and 1.3 s while the NPU works.
- A voice command can wait for one chunk of another request: up to 4.4 s behind Whisper large-v3. This occurs only when no voice command came in the 60 s before.
- Clips up to `switch_s` use Whisper large-v3, which needs about 1.3 s for 5 s of speech.
- The owner check does not work until the audio service has a real speaker provider.
- Not measured: the start time of a Claude Code process for a resumed session. It adds to the first command after a session change.
- Not tested: Discord voice with the new containers.
- The services on `127.0.0.1` have no authentication. Each process on nuc15 can call them.
- The broker holds the Docker socket. A fault in the broker can affect each container on nuc15.

### Order of the implementation

1. Agent Broker: the schema, the provider `agent_api`, the client library, the new certificate.
2. Claude server: the agent API with several sessions.
3. Claude server: the move to the project `gustaw_claude_server`, with its vault, its deployment and its SDD.
4. Voice client: the agent client. The system works again with one agent.
5. Audio service with Whisper; then the transcriber provider of the voice client.
6. Deployment with Compose; removal of the launcher.
7. The provider `opencode` of the broker; the agent selection in the voice client.
8. Parakeet in the audio service; the denoiser provider.
9. Persona DB, a real speaker provider, the owner check.
