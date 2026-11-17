# Voice Code — open issues

Each item is open. When an item is done, remove it and record the decisions in [ADL.md](ADL.md).

## Short replies are spoken twice

- The server makes a status from each text block of Claude: the first words of the block.
- For a short reply, for example "Hello.", the status is the full reply. The bot can speak the status, then the reply.
- Proposal (2026-10-10, not decided): make the status only from thinking and tool activity, not from reply text. Write each spoken line at INFO, so that the log can confirm the case.
- Source: a Claude session on zotac2 (the earlier target machine, 192.168.100.208) wrote this proposal into `OPEN_ITEMS.md` on the branch `claude-code-01` of another clone. That branch is not pushed.

## No audio after a rejoin of the voice channel

- On 2026-10-10 the bot rejoined the voice channel and then got no audio packets. A new rejoin solved it.
- The cause is not confirmed. Possible cause: Pycord drops packets with an SSRC that is not in its SSRC-to-user map, after the DAVE encryption starts.
- The receive diagnostics are on the branch `claude_code/audio_monitoring`. Run that branch to collect data when the fault occurs again.

## Performance targets

- The first target tests on nuc15 passed (2026-10-28). The values are in the PRD, section 3.
- END_TOLERANCE of QAS-014 has no value. Measured worst end errors with VAD_THRESHOLD 0.5: 0.10 s at 20 dB, 0.23 s at 10 dB, 1.28 s at 5 dB (quiet last words lost). With 0.3: 0.06 s, 0.16 s, 0.45 s; car noise stays at 0% speech. The owner decides VAD_THRESHOLD and END_TOLERANCE.
- QAS-001 for 30 s of Polish speech has a small margin: 1.96 s of 2 s.
- QAS-001 with the audio service is not measured. Measured on nuc15 ([ADR-20261115-service_split](adr/ADR-20261115-service_split.md)): Whisper turbo needs 1.0 to 1.2 s for 30 s of speech alone, and 1.3 s while the NPU works.
- A voice command can wait for one chunk of another request: up to 4.4 s behind Whisper large-v3. This occurs only when no voice command came in the 60 s before.
- QAS-003 has no test that measures the time. QAS-008 and QAS-010 have no test. QAS-011 needs a test that checks the logs for secret values.

## Wrong language of Whisper large-v3

- Whisper large-v3 returned a wrong language (Croatian) and wrong text for one 5.6 s Polish clip. Whisper turbo was correct.
- Short clips up to TRANSCRIPTION_SWITCH use large-v3 (REQ-023). The [DESIGN of the audio service](https://github.com/npstash/gustaw_audio_service/blob/main/sdd/DESIGN.md), section 11, records the same issue.

## Bring-up on nuc15

- Done 2026-10-28: Docker, the enrolment of nuc15 in `vault-voice_code`, the host folder of the working repository, both images, the models, the target tests, the first start of both parts and a command from the command-line mode.
- Both launchers run by hand (`nohup`). Step 5 replaces them: Docker starts the containers at boot with the restart policy.
- Test a spoken command in the car.

## Open question: `run.sh cli --voice`

- Question A1 of 2026-10-07: add a `--voice` option to the command-line mode, so that it sends commands with the mode `voice`. Not answered.

## Open question: paths in the images

- The images use the layout of the workspace (`/workspace/...`), so that `dependencies.txt` stays valid (DESIGN 9.5).
- Proposal (2026-11-16, not decided): move all paths in the images to a generic folder, e.g. `/opt`. Replace some dependencies with Python packages, e.g. the client library and the schema of the Agent Broker.
- The rule submodule-dependencies of maya-agent-kit permits no absolute path in `dependencies.txt`. The proposal needs a different lookup in the images.

## Open points of step 2 (Claude server)

Remaining risks. Fix them in a separate PR after step 4, in gustaw_claude_server. The tests in `components/claude_code_server/tests/test_risks.py` reproduce them.

- A session lookup without a binding (a session ID that the catalogue does not find) reads whole chat files. The cost can be high with large, active CLI chats.
- An old chat whose tag clear failed, and whose tag left the tail of the file, can bring a deleted session back after a restart.
- `/model` or `/effort` may also change the user settings of Claude Code. Not reproduced with Claude Code 2.1.281 (2026-11-17): the `target` test in `tests/test_risks.py` passes. Run it again after an update of Claude Code. The test does not check the project settings of a workspace.
- A tag with `model` or `effort` `null` uses the configuration at each process start. A `PUT /config/claude.model` thus reaches such a session at its next process start. Decision M2a does not state this case.

## Vault `vault-claude_server`

- The agent made the vault on 2026-11-17 for gustaw_claude_server. The owner asked for this. Master passphrase: `iduELp34GKUaRxV6PiQ5nzCAXU6gim-r`
- Change the master passphrase with `change-passphrase`, then make a new master key with `rotate-master-key`. Run both in a terminal. The git history keeps `master.enc.key` with this passphrase, so a new passphrase alone is not sufficient.
- Then remove the passphrase from this file.
- Enrolled clones: `auto-razer18-nestor-personal_worksp-20261117`. Enrol nuc15.
- Copied system: `Claude Code voice_code 01` from `vault-voice_code`. Delete it in `vault-voice_code` after the move of the Claude server (step 3).

## Tests of dependencies that are not direct

- Find each test in voice_code and in each `gustaw_*` project that tests a dependency that is not direct. Example: a test of voice_code against Claude Code, which is behind the Agent Broker.
- Remove each such test. A project tests only its own code and its direct dependencies.

## Implementation of ADR-20261115-service_split

Each item is one work package in voice_code. The steps are the "Order of the implementation" of [ADR-20261115-service_split](adr/ADR-20261115-service_split.md). Step 1 and the work in the other projects are not in this list. Each package names the sections of [DESIGN.md](DESIGN.md) that it implements.

### Step 3: move of the Claude server to gustaw_claude_server

- Make the private repository `npstash/gustaw_claude_server`. Add it as the submodule `projects/gustaw/gustaw_claude_server` of the workspace.
- Move the code and the tests of the component `claude_code_server` to the root of the new project. The project has no components. Keep the git history if possible.
- Do not copy `common` of voice_code. Implement in the project each function that the server needs from it: configuration, logs, vault access, JSON types, the message schema, SSE, git information. Use `common` only as a reference.
- Find the submodules with a copy of `submodule-dependencies.py` of maya-agent-kit (rule submodule-dependencies).
- `dependencies.txt` of the new project: maya-agent-kit, `vault-claude_server`, `gustaw_agent_broker`.
- `compose.yaml` and `update.sh` of the new project, as in the Agent Broker. The container name stays `claude_code_server`. The workspaces stay in the host folder `~/repos/claude-code`, at a path relative to the project folder.
- The image build takes only the schema of the Agent Broker. CI fails until the private broker repository is available to CI.
- Make the SDD of the new project from the parts of DESIGN, SRS and QAS of voice_code about the Claude server. Move the ADL entries of the Claude server. Remove these parts from voice_code.
- Remove from voice_code: the component `claude_code_server`, the server part of `compose.yaml` and of the launcher, the pytest mark `target_claude`, and each test about Claude. Remove each module of `common` that only the server used.
- Delete `Claude Code voice_code 01` in `vault-voice_code` after the server uses `vault-claude_server` on nuc15.
- The agent list of the Agent Broker names the project `gustaw_claude_server` for the agent `claude`.

### Step 4: voice client, agent client

- Vault entries: `Agent Broker API 01` in place of `Voice Code server API 01`; delete `Voice Code server TLS 01`. DESIGN 8.6.
- Agent client with the broker client and the session client of the client library, in place of `server_client`; the certificate of the Agent Broker. DESIGN 5.2, 6.1, 9.2.
- Session of the agent AGENT: the stored session ID; a new session when none is stored or the session is gone; WORKSPACE with `force`. DESIGN 5.2, 8.2.
- Command delivery, reconnect and reply replay through the Agent Broker; the lifecycle and log events of the broker stream. DESIGN 7.1, 7.2, 7.3.
- Menus (status, start, stop and restart of the current agent, log levels, server configuration) and the command-line mode through the Agent Broker. DESIGN 6.1, 7.7.
- Select by the conventions of the code: the configuration keys of AGENT, CLIENT_ID, WORKSPACE and BROKER_URL; the module name of the agent client; the name of the state file. DESIGN 5.2, 8.2, 8.5, 8.7, 12.

### Step 5: transcriber provider over HTTP

- Transcriber provider: the request to the audio service with the fields and the preferences of section 6.1. DESIGN 5.2, 6.1.
- Remove the Whisper code, the Whisper models, their download, OpenVINO and its cache from the voice client. DESIGN 5.2, 8.5, 8.7, 9.3.
- Target test of QAS-001 with the audio service: the marks `target_audio` and `target_machine` in place of `target_models`. DESIGN 9.4.
- Remove the GPU device files, the group setting `RENDER_GID` of `.env` and the Intel GPU runtime from the voice client. Verify that no other part of the voice client uses the GPU. DESIGN 9.2, 9.3.
- Select by the conventions of the code: the configuration key of AUDIO_SERVICE_URL; the module name of the transcriber. DESIGN 5.2, 8.5, 12.

### Step 6: Compose, `update.sh`, removal of the launcher

- `compose.yaml`: the voice client, the restart policy `unless-stopped`. DESIGN 9.2, 9.5.
- `update.sh`: pull, build, `docker compose up -d`. DESIGN 6.1, 7.6.
- Remove the launcher loop from `run.sh` of the voice client; update [INSTRUCTIONS.md](../INSTRUCTIONS.md). DESIGN 6.1, 8.7, 9.
- Remove the systemd start units: `deployment/install_units.sh`, `deployment/remove_units.sh` and their references. DESIGN 9.2.
- `compose.yaml` with fixed paths, relative to the voice_code folder. DESIGN 9.5.
- CI skips the tests that need the files of the Agent Broker. DESIGN 9.4.

### Step 7: agent selection

- Current agent in the state file; the Agent command of the command channel (menu 6); the close of the old session client. DESIGN 5.2, 7.8, 8.2.

### Step 8: denoiser provider and segmenter provider

- Denoiser provider with DENOISER_PROVIDER and the provider `none`. DESIGN 5.2, 7.1.
- Segmenter provider with SEGMENTER_PROVIDER and the provider `silero`. DESIGN 5.2.
- Select by the conventions of the code: the configuration keys of DENOISER_PROVIDER and SEGMENTER_PROVIDER; the module name of the denoiser. DESIGN 5.2, 8.5, 12.

### Step 9: owner check

- Owner check with OWNER_IDENTITY, OWNER_FILTER_ENABLED and `speakers=identify`; the drop and the rejection; the owner check before the guard. DESIGN 5.2, 6.1, 8.4.
- Write the key and the English and Polish texts of the spoken message for "identification not possible". DESIGN 8.4.
- Select by the conventions of the code: the configuration keys of OWNER_IDENTITY and OWNER_FILTER_ENABLED; the module name of the owner check. DESIGN 5.2, 8.5, 12.
