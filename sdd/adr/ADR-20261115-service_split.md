# ADR-20261115-service_split: Use an agent broker and an audio service; move the Claude server to its own project

- ADL entry: `20261115-01` to `20261115-27`, `20261117-09`, `20261117-12`, `20261117-13` in [ADL.md](../ADL.md)
- Name: Nestor
- Commit: 40d86ef1d4e4
- Status: Accepted
- Changed: 2026-11-17. The Claude server leaves voice_code (ADL `20261117-09`, `20261117-12`, `20261117-13`).

## Context

Voice Code has two containers on nuc15 ([DESIGN.md](../DESIGN.md), section 4):

- The voice client does all audio work: speech detection, speech to text with Whisper on the GPU, text to speech.
- The Claude server holds one Claude Code session and gives an HTTPS API with an event stream.

The owner made a draft of a larger architecture for nuc15. Voice Code is one part of it. Three needs come from the draft:

- **More than one agent.** A second coding agent runs on nuc15. The voice client must be able to use it.
- **More than one client.** A future RAG client must use the agents and the speech to text. Its recordings are long.
- **Speaker functions.** Voice Code must accept only the commands of the owner. Later versions must tell speakers apart.

The current design cannot give this:

- The API of the Claude server knows one agent and one session.
- Speech to text is inside the voice client. No other program can use it.
- The models are loaded in the voice client. A second user of the models would load them a second time.

Separate projects give these functions through their APIs: the Agent Broker gives the agents, and the audio service gives the speech to text. Voice Code uses only these APIs. Each project can be replaced. The inside of each project is out of scope of this ADR.

## Decision

### Target architecture

```mermaid
flowchart TD
    U[Owner<br/><i>Discord app</i>] -->|voice, text| D[Discord]
    D --> VC
    subgraph VCS[voice_code]
        VC[Voice client]
    end
    VC -->|clips, HTTP on 127.0.0.1| AS[Audio service<br/><i>other project</i>]
    VC -->|commands, events; HTTPS| AB[Agent Broker<br/><i>other project</i>]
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

**Owner check.** OWNER_IDENTITY (empty) is the speaker identity of the owner in the results of the audio service.

- Empty: no check.
- Set: the voice client sends `speakers=identify`. It accepts the command only if the identity of the result is OWNER_IDENTITY.
- If the result says `not_possible`, or the identity is missing, the voice client rejects the command and says so.
- The check works only when the audio service gives speaker identities.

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

The Claude server leaves voice_code. It becomes a separate project behind the Agent Broker. Voice Code knows it only as an agent of the broker.

### Deployment

- The launcher loop is removed. The Docker Compose file of voice_code defines the voice client, with the restart policy `unless-stopped`.
- The image holds the code. `update.sh` on the host pulls, builds and runs `docker compose up -d`. A restart of the container does not update the code.
- The container keeps the host network.
- voice_code finds the Agent Broker through `dependencies.txt`. The image build takes the client library, the schema and the certificate from that folder.

### Secrets

| Entry in `vault-voice_code` | Change |
| --- | --- |
| `Claude Code voice_code 01` | Deleted. Voice Code does not use it. |
| `GitHub npstash/all 01` | Deleted. Voice Code does not use it. |
| `Voice Code server API 01` | Renamed to `Agent Broker API 01`. It is a copy of the login of the broker. Only the voice client uses it. |
| `Voice Code server TLS 01` | Deleted. |
| Other entries | No change. |

`certtool` and the certificate file leave the component `common`.

### New default values

| Name | Default | Unit | Part | Meaning |
| --- | --- | --- | --- | --- |
| SEGMENTER_PROVIDER | `silero` | — | Voice client | Segmenter provider |
| DENOISER_PROVIDER | `none` | — | Voice client | Denoiser provider |
| AUDIO_SERVICE_URL | `http://127.0.0.1:38445` | — | Voice client | Address of the audio service |
| OWNER_IDENTITY | empty | — | Voice client | Speaker identity of the owner in the results of the audio service; empty means no check |
| AGENT | `claude` | — | Voice client | Default agent |
| CLIENT_ID | `voice_code` | — | Voice client | Client ID at the broker |
| WORKSPACE | `voice_code_workspace` | — | Voice client | Workspace of a new session, for each agent |

## Consequences

### Earlier decisions that change

| ADL entry | Earlier decision | After this ADR |
| --- | --- | --- |
| `20261003-55` | The voice client does all audio work | The audio service does speech to text |
| `20261003-60` | Only the voice client checks the allowed users | No change; the owner check by voice is added in the voice client |
| `20261003-61` | Clients authenticate to the server with basic authentication over HTTPS | The voice client authenticates to the Agent Broker |
| `20261027-02`, `20261027-03` | The launcher loop on the host builds and runs the containers | Docker Compose with a restart policy; a host script for the update |
| `20261027-23` | The build context comes from git archive | The build context also holds files of the Agent Broker |
| `20261003-54` | Split the system into a Claude server and a voice client | Voice Code holds only the voice client |
| `20261115-23` | Docker Compose runs the voice client and the Claude server | The Compose file of voice_code runs only the voice client |

The proposed ADR [ADR-20261029-images_from_registry](ADR-20261029-images_from_registry.md) is rejected. This ADR removes the launcher in another way.

### Documents that change at acceptance

- DESIGN: sections 3 to 9 and 12. The API of section 6.1 and the schema of section 8.3 move to the Agent Broker.
- SRS: the requirements for the launcher (REQ-071 to REQ-075), the model download, the session control and the server restart. New requirements for the agent selection, the owner check, the denoiser.
- QAS: QAS-001 now includes the call to the audio service.
- The parts of DESIGN, SRS and QAS about the Claude server are removed.

### Gains

- A second agent needs no change in the voice client.
- voice_code holds only the voice client. Its tests cover only its direct dependencies.
- The voice client loads no speech recognition model.
- The update of one service does not restart the others.

### Costs and risks

- More parts: a voice command passes the audio service, the broker and an agent.
- QAS-001 has a small margin.
- The owner check does not work until the audio service gives speaker identities.
- Not tested: Discord voice with the new containers.

### Order of the implementation

The steps of voice_code. Other projects use the same step numbers for their own work.

1. No work in voice_code: the Agent Broker.
2. The agent API of the Claude server, before its move.
3. The removal of the Claude server from voice_code.
4. Voice client: the agent client. The system works again with one agent.
5. Voice client: the transcriber provider of the audio service.
6. Deployment with Compose; removal of the launcher.
7. Voice client: the agent selection.
8. Voice client: the denoiser provider.
9. Voice client: the owner check.
