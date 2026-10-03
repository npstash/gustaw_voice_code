# Voice Code — design

Status: draft for review. Do not implement items marked **OPEN**.

Sources:

- The original design: `discord-code/DESIGN.md` on Google Drive, 2 October 2026.
- The prototype: `discord-code/prototype/` on Google Drive. It fills gaps only.
- The decisions of 2 and 3 October 2026, in text and in voice.

Where this file and the original design differ, this file applies.

## 1. Purpose

Speak to Claude Code while you drive. Hear the result.

- You speak into a Discord voice channel from the Discord app on your phone.
- A bot transcribes the speech, repairs the text and sends it to Claude Code.
- Claude Code works on a git repository.
- The bot speaks the result back into the voice channel.

The conversation with Claude is voice only. Text is only for maintenance, when you do not drive.

All parts are free and run on the mini PC. Claude Code and Discord are the only remote services.

## 2. Two parts

The system has two parts. Each part is a separate process with its own launcher, configuration, vault location and log file.

| Part | Job |
| --- | --- |
| **Claude server** | Starts and supervises the headless Claude Code session. Gives an HTTPS API. Knows nothing about audio or Discord. |
| **Voice client** | Does all audio work: capture, segmentation, transcription, guard, repair, speech. Sends finished text to the Claude server. The first voice client is the Discord bot. |

Reason for the split: a phone app can replace the Discord bot later. The app does the same audio work on the phone and sends text to the Claude server over the network. If the connection fails, the app sends the text again, so no speech is lost.

Consequences of this reason:

- The Claude server contains nothing specific to Discord.
- A command sent two times runs only one time (section 11.3).
- A client that connects again gets the events that it missed (section 11.4).
- The HTTPS API is the boundary between the parts. Keep it stable.

The two parts can run on the same machine or on different machines. In the first release, both run on zotac1.

Repository layout: the group `projects/voice_code/` holds four projects.

| Project | Contents |
| --- | --- |
| `projects/voice_code/design/` | This design and the installation guide. |
| `projects/voice_code/claude_code_server/` | The Claude server. Its own `run.bat`, `run.sh`, venv, requirements, configuration and tests. |
| `projects/voice_code/discord_voice_code/` | The voice client for Discord. Its own `run.bat`, `run.sh`, venv, requirements, configuration and tests. |
| `projects/voice_code/common/` | Code that both parts need: configuration, vault provider, logging. Each part installs it in its venv with `pip install -e`. |

## 3. Target machine

Facts read on `zotac1` on 3 October 2026:

| Item | Value |
| --- | --- |
| Model | ZOTAC ZBOX CI329 nano |
| CPU | Intel Celeron N4100, 4 cores, 1.1–2.4 GHz. No AVX instructions. |
| Memory | 4 GB installed, 3.83 GB usable, 1.43 GB free with the Claude desktop app open |
| Memory slots | 2 × DDR4-2400 SO-DIMM, 8 GB maximum (ZOTAC specification) |
| OS | Windows 10 Pro, version 21H2, build 19044. Not activated. |
| Security | Secure Boot off. TPM not usable, so device encryption is not available. |

Consequences:

- Memory is tight. See section 20.
- The CPU has no AVX. Prebuilt model libraries can fail on it, and models run slower. See sections 19 and 20.
- Windows 10 21H2 gets no security updates. The vault key is on this disk (section 16). See OPEN item O8.

# Part A — Voice client (Discord bot)

## 4. Discord layout

One Discord server (guild) with three channels. The bot gets their IDs from its configuration:

| Channel | Use |
| --- | --- |
| Voice channel | The conversation with Claude. Voice only, in and out. |
| Log channel | Text. The bot writes all its log lines here. |
| Command channel | Text. You control the system with numbered commands. |

The bot writes no text outside the log channel and the command channel.

`discord.allowed_user_ids` is a list of user IDs. The bot accepts speech and commands only from these users. The value `"*"` accepts all users. The Claude server does not check users. It accepts each client that authenticates (section 11.2).

## 5. Pipeline in the voice client

1. You speak in the voice channel. The Discord app uses voice activity mode. Push-to-talk is not used.
2. The bot receives your audio. It converts 48 kHz stereo to 16 kHz mono (section 6).
3. The segmenter finds the end of the utterance (section 7).
4. Whisper transcribes the utterance (section 8).
5. The guard checks the raw transcription, if the guard is enabled (section 9).
6. The repair model repairs the text, if repair is enabled (section 10).
7. The bot sends the text to the Claude server (section 11.3).
8. While Claude works, the bot speaks short status cues from the event stream (section 12.4).
9. The bot speaks the final reply from the event stream (section 12).

The bot does nothing with the content of the conversation. Rules for the style of the conversation are in the repository that Claude works on.

Only one heavy model is in memory at a time. The order is: load Whisper, transcribe, unload Whisper; load the repair model, repair, unload it.

## 6. Voice capture

- Library: Pycord (`py-cord`). Pin it to the commit of pull request #3159. That commit adds DAVE voice receive.
- Install Pycord from a GitHub archive URL, not from a git URL. Then pip needs no git.
- Discord encrypts voice end to end (DAVE) since 2 March 2026. The bot is a member of the call, so it gets the keys.
- Released Pycord cannot decrypt received voice. If PR #3159 fails on Windows, stop and ask (OPEN item O9).
- Convert each audio chunk to mono: use the average of L and R.
- Then resample it from 48 kHz to 16 kHz with soxr.
- Keep one segmenter for each allowed speaker.

## 7. Segmentation

The end of an utterance is the first of these two events:

- **Packet gap**: no audio packet comes from the speaker for `segmenter.packet_gap_ms`.
- **Speech pause**: webrtcvad finds non-speech frames for `segmenter.silence_timeout_ms`.

Two signals are necessary. Usually Discord stops the packets when you stop to speak. Sometimes it sends noise after you stop.

Other rules:

- Trailing non-speech frames do not count toward `segmenter.min_utterance_ms`. A shorter utterance is noise. The bot discards it.
- At `segmenter.max_utterance_ms` the bot ends the utterance. See OPEN item O6 for the default.
- The end-of-utterance logic is fixed. It is not a replaceable strategy.
- Use `webrtcvad-wheels`, not `webrtcvad`. It has the same API and has prebuilt Windows wheels.
- Test the real packet behaviour on zotac1 in implementation step 2.

## 8. Transcription

- Engine: whisper.cpp through the Python binding `pywhispercpp`.
- Model: a whisper.cpp model file from the downloader (section 15). The default is `ggml-tiny.en-q5_1.bin`.
- Give Whisper a numpy float32 array, not a Python list.
- Load the model before use. Unload it after use.

## 9. Guard

The guard is optional and is part of the voice client. It detects input that the network cut short.

- Configuration: `guard.enabled` (true or false) and `guard.phrase` (for example `do it`).
- The bot checks the **raw** Whisper text, before repair.
- The text must end with the exact guard phrase. There is no tolerance.
- Guard phrase present: the bot removes the phrase. Then the text goes to repair, or to the Claude server if repair is off. Claude never gets the guard phrase.
- Guard phrase absent: the bot discards the input. It speaks a short phrase that tells you the input was incomplete. Then it listens again.
- Each discarded input makes a log line with the raw text (component `transcription`, level INFO).

## 10. Repair

Repair is optional: `repair.enabled`. To change it, edit the configuration and restart the bot. Repair stays in the voice client, together with transcription.

- Engine: llama.cpp through the Python binding `llama-cpp-python`.
- Model: Qwen2.5-1.5B-Instruct, 4-bit GGUF, from the downloader. About 1–1.3 GB in memory.
- The prompt asks for one cleaned instruction on one line. It fixes misheard technical and git words. It must never add intent. Empty or unusable input gives empty output.
- Temperature: 0.0–0.2.
- Load the model only after Whisper is unloaded. Unload it after use.
- When repair changes the text, the bot logs the text before and after it (`repair`, INFO).
- When repair is off, the bot sends the raw text (after the guard) to the Claude server. The repair model is not loaded.
- Empty repair output: the bot speaks "I did not get a command" and listens again.

## 11. Connection to the Claude server

### 11.1 Transport

- HTTPS only. The bot uses `aiohttp`, which Pycord already needs.
- The server uses a self-signed certificate. Make it one time, before the first start.
- The certificate is committed in the repository: `projects/voice_code/common/tls/server.crt`. Both parts get it from the clone.
- The certificate holds only the public key. It is not secret.
- The private key is the only secret of TLS. It is in the vault (section 16), never in the repository.
- The client trusts only that certificate. It refuses all other certificates.
- The client does not check the host name. It checks only that the server shows this exact certificate.
- So the address of the server (IP or DNS name, for example a Tailscale address) can change without a new certificate.
- This stays secure: only the holder of the private key can show this certificate.
- The server listens on `0.0.0.0`: all network interfaces, also the home network and a future tailnet.
- So each device on these networks can reach the port. TLS and basic authentication protect each request.
- Windows Firewall can block or ask about the port. A firewall rule changes Windows settings: show the exact command before you add it.
- In Python: load `server.crt` as the only trusted certificate, set `check_hostname = False` and keep `verify_mode = CERT_REQUIRED`.
- Python `ssl` reads a key only from a file. At start, the server writes the key to `.local_assets/tls/` with access for its own account only. It loads the key and deletes the file at once.

Make or replace the certificate:

1. Run the tool of the `common` project (implementation step 3). It makes a new key pair.
2. The tool writes the certificate to `projects/voice_code/common/tls/server.crt`.
3. The tool writes the private key directly to the vault. The key is never shown and never written to the repository.
4. Commit the certificate and the vault change. Restart both parts.
- `server.url` in the bot configuration sets the address, for example `https://127.0.0.1:8443`.

### 11.2 Authentication

- HTTP basic authentication on each request, over HTTPS.
- The user name and password are in the vault (section 16). The bot and the server read the same vault entry, each from its own vault location.

### 11.3 Commands

- The bot sends each command with a new ID that it makes (a UUID).
- If the bot gets no answer, it sends the same command with the same ID again. The server runs it only one time.
- The bot sends a command only when the server reports the state `idle`.

### 11.4 Event stream

- The bot keeps one open Server-Sent Events (SSE) connection to the server.
- When the connection breaks, the bot connects again with the ID of the last event that it got. The server sends the events that the bot missed.
- The bot keeps the latest status event in memory. It speaks it on demand and on the timer (section 12.4).
- The bot speaks each `reply` event and each `notice` event (section 13.4).

# Part B — Spoken output and maintenance (voice client)

## 12. Spoken output

### 12.1 Speech engine

- Piper through the Python package `piper-tts`. A Piper voice (two files) comes from the downloader.
- Piper output goes through soxr to 48 kHz stereo PCM. The bot plays it as raw PCM. No ffmpeg is necessary.
- Spoken output is mandatory. It is the only live output of the conversation.

### 12.2 States of the bot

| State | Meaning |
| --- | --- |
| Listening | The bot records your speech. |
| Working | The bot transcribes or repairs, or the server reports `working`. |
| Speaking | The bot speaks the reply. |

The bot records speech only in the Listening state.

### 12.3 Sounds

- Sound 1: the bot starts to listen.
- Sound 2: the bot ends the utterance and starts to work on it.
- The two sounds are different. The bot makes them in code. No sound files are necessary.

### 12.4 Status cues while Claude works

- Every `feedback.narration_interval_s` seconds (default 15), the bot speaks the latest status.
- The bot speaks the status at that moment. There is no queue. Older statuses are not spoken.
- If you speak while Claude works, the bot speaks the latest status at once. It does not play sound 1.
- This on-demand cue comes at most once in `feedback.status_cooldown_s` seconds (default 10).
- Each status cue, automatic or on demand, resets the automatic timer. The next automatic cue comes a full interval later.
- The bot always speaks the final reply. A status cue is short, so the reply waits for it to end.
- Long replies: see OPEN item O2.

### 12.5 Other spoken messages

The bot speaks a short message for each failure that you must know about. Examples: incomplete input (guard), no usable command, server not reachable, and each `notice` event from the server.

## 13. Logs

### 13.1 Log lines

Each line has the time, the level, the component and the message. Levels: `ERROR`, `WARNING`, `INFO`, `DEBUG`. Each component has its own level.

### 13.2 Voice client log

Destinations: the log channel and a local log file in `.local_assets/logs/`. Both get the same lines.

- The bot groups lines into Discord messages of up to 2000 characters. It sends a message at most every 2 seconds.
- The file also holds lines from before the Discord connection, for example a failure at start.

Components:

| Component | Examples of log lines |
| --- | --- |
| `watchdog` | Voice reconnects, server reconnects. At DEBUG: a periodic health line. |
| `voice_capture` | Voice connection, speakers, packets. |
| `segmenter` | Start and end of utterances, discarded noise. |
| `transcription` | Raw text (INFO). Inputs that the guard discarded (INFO). |
| `repair` | Text before and after a change (INFO). |
| `server_client` | Commands sent, replies and notices received (INFO), connection state. |
| `feedback` | Spoken messages, status cues. |
| `downloader` | Download progress and checks. |

- At INFO, the bot log holds the full conversation: your text and the replies of Claude.
- The default level of all components is INFO.
- At DEBUG, the watchdog writes a health line every `watchdog.heartbeat_s` seconds.
- The health line shows the voice connection, the server connection, the bot state and free memory.

### 13.3 Claude server log

Destination: a local log file only, in `.local_assets/logs/` of the server. The server never writes to Discord.

| Component | Examples of log lines |
| --- | --- |
| `api` | Requests, authentication failures, client connections. |
| `claude_session` | Session start and resume, commands, replies (INFO), approved actions (INFO). |
| `watchdog` | Claude restarts, timeouts. At DEBUG: a periodic health line. |

### 13.4 Server events that the bot speaks

The server sends `notice` events for facts that you must hear. Examples: "New Claude session. Earlier context is lost.", "That command timed out", "Claude login expired", "Claude is stopped". The bot speaks each notice and logs it.

## 14. Command channel

### 14.1 Rules

- Only allowed users can give commands.
- At the end of each output, the bot shows the list of available commands with numbers.
- You select a command with its number.
- The output shows no status at the top, because an old message gives wrong status. Use the Status command.
- The bot always runs. Start, Stop and Restart Claude act only on the Claude session in the server.

### 14.2 Main menu

| No. | Command | Effect |
| --- | --- | --- |
| 1 | Status | Shows the status of the bot and of the server now. See 14.3. |
| 2 | Start Claude | The server opens the Claude session (resume). |
| 3 | Stop Claude | The server closes the Claude session. |
| 4 | Restart Claude | Stop Claude, then Start Claude. |
| 5 | Restart bot | Full restart of the bot. Its launcher gets the latest `main` first (section 17). |
| 6 | Restart server | Full restart of the server. Its launcher gets the latest `main` first. |
| 7 | Log levels | Opens the log level menu of the bot (14.4). |
| 8 | Edit configuration | Opens the configuration menu of the bot (14.5). |

### 14.3 Status

The Status command shows:

- bot: uptime, git commit, voice connection, state (Listening, Working, Speaking), free memory, model files, log levels;
- server: uptime, git commit, Claude session state and ID, current command, connection state.

### 14.4 Log level menu

- The menu shows each bot component with a number, and one entry for all components.
- Send `<number> <level>`, for example `1 debug`.
- The bot writes the new level to its configuration file.
- When the change takes effect: see OPEN item O3.
- Edit the log levels of the server by hand in the server configuration.

### 14.5 Configuration menu

- The menu shows each parameter of the bot configuration with a number and its current value.
- Send `<number> <new value>`, for example `10 debug`.
- For a list, send the items separated by commas.
- The bot checks the type of the value. It writes the configuration file and keeps your comments.
- The change takes effect after Restart bot.
- `0` goes back to the main menu.
- The configuration holds no secrets, so the menu shows no secrets.
- The server configuration is not in this menu. Edit it by hand.

## 15. Bot configuration and model downloader

### 15.1 Configuration file

- One file: `config/config.yaml` in the voice client. You can edit it by hand.
- The bot reads it only at start. It does not watch the file for changes.
- The bot writes it only from the menus (section 14). It keeps the comments (`ruamel.yaml`).
- The file holds no secrets. It holds the names of vault entries.

Example:

```yaml
discord:
  guild_id: 000000000000000000
  voice_channel_id: 000000000000000000
  log_channel_id: 000000000000000000
  command_channel_id: 000000000000000000
  allowed_user_ids: ["000000000000000000"]   # "*" accepts all users

server:
  url: https://127.0.0.1:8443
  ca_file: ../common/tls/server.crt   # the committed server certificate
  reconnect_s: 5

segmenter:
  frame_ms: 20                 # 10, 20 or 30
  vad_aggressiveness: 3        # 0-3
  packet_gap_ms: 2000
  silence_timeout_ms: 2000
  min_utterance_ms: 1000
  max_utterance_ms: 8000       # OPEN item O6

guard:
  enabled: false
  phrase: "do it"

transcription:
  model: whisper_tiny_en       # a name in "models"
  threads: 4
  language: en

repair:
  enabled: true
  model: qwen25_1_5b
  max_tokens: 256
  temperature: 0.1

feedback:
  voice: piper_amy
  narration_interval_s: 15
  status_cooldown_s: 10

watchdog:
  heartbeat_s: 60
  voice_rejoin_s: 10

logging:
  levels:
    watchdog: INFO
    voice_capture: INFO
    segmenter: INFO
    transcription: INFO
    repair: INFO
    server_client: INFO
    feedback: INFO
    downloader: INFO

models:
  whisper_tiny_en:
    files:
      - url: https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.en-q5_1.bin
  qwen25_1_5b:
    files:
      - url: https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf
  piper_amy:
    files:
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx.json

credentials:
  vault_home: ../../../vault-home
  secrets:
    discord_bot_token: {entry: "Discord bot voice_code 01", key: token}
    server_user: {entry: "Voice Code server API 01", key: username}
    server_password: {entry: "Voice Code server API 01", key: password}
```

Check the model URLs before the first download.

### 15.2 Model downloader

The downloader is a component of the voice client (`downloader`). The server needs no models.

- Each model has one or more files. Each file has a URL. An optional `sha256` checks the file.
- The downloader saves files in `.local_assets/models/` of the voice client. This folder is ignored by git, so model files are never committed.
- At start, the downloader checks each model that the configuration uses.
- A complete file is not downloaded again. The log shows that the file is present.
- A missing or incomplete file is downloaded. The download goes to a `.part` file. When it is complete, the downloader renames it.
- The log shows the progress of each download.
- A file is complete when its size is equal to the size from the server.
- If the configuration gives a `sha256`, the hash must also be correct.

# Part C — Claude server

## 16. Credentials (both parts)

- The only source of secrets is the vault of this repository (`shared/tools/auth`).
- Each part reads the vault through `credstore.get_credential(entry, vault_home=...)`.
- Each part sets `credentials.vault_home` in its own configuration. The two locations can differ. Each part opens its vault at start, before it needs a secret.
- There is no environment-variable fallback. Tests use an in-memory fake provider.
- The decrypted key `master.key` is on the disk of each machine that runs a part. Only the account that runs the part can read it.
- Risk: a person with the disk gets all secrets. Mitigation: disk encryption. See OPEN item O8.

Vault entries:

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Voice Code server API 01` | `username`, `password` | Voice client and Claude server |
| `Claude Code voice_code 01` | `token` (from `claude setup-token`) | Claude server |
| `Voice Code server TLS 01` | `private_key` (PEM text) | Claude server |

Push credentials for the working repository: see OPEN item O4.

## 17. Process control (both parts)

### 17.1 Launchers

Each part has `run.bat` (zotac1) and `run.sh` (CI and Linux). Each launcher does this in a loop:

1. Get the latest `main` of its clone: `git pull --ff-only`, then update the submodules.
2. If the pull fails, write the error to the local log file. Continue with the current code.
3. Create or update the virtual environment of the part.
4. Start the part.
5. When the part stops, read its exit code:
   - `0`: stop. The launcher ends.
   - `3`: restart requested. Go to step 1 at once.
   - Other: crash. Wait 10 seconds. Go to step 1.

`main` is stable: each change goes through a pull request or CI. There is no protection against a bad commit on `main` that crashes a part at start. The local log file shows the cause.

### 17.2 Restarts

- Restart bot (command 5) and Restart server (command 6) are full process restarts with exit code 3.
- A restart loads the latest code, the configuration and the secrets again.
- A push to `main` does not restart a part. You restart it by hand.
- The bot connects to the server again after a server restart (section 11.4).

### 17.3 Start at boot

Both launchers must start at boot, without a login. See OPEN item O1.

## 18. Claude server

### 18.1 Library

- Use the Claude Agent SDK for Python (`claude-agent-sdk`) and its `ClaudeSDKClient`.
- The SDK starts the Claude Code program as a child process. No Node.js is necessary: the program is a native binary.
- The Windows wheel bundles the Claude Code program. The latest SDK releases (0.2.160 and later) have no Windows wheel. See OPEN item O5.
- The web server uses `aiohttp`.

### 18.2 One persistent session

- The server keeps one `ClaudeSDKClient` open. All commands go to this session.
- The server runs one command at a time. It accepts a new command only in the state `idle`.
- Each time Claude reports the session ID, the server saves it in `.local_assets/state/claude_session.json`.
- At start, the server reads the saved ID and resumes that session (`resume`).
- If resume fails, the server starts a new session and saves the new ID. It sends a `notice` event and logs a WARNING.

### 18.3 Working repository

- `claude.repo_path` sets the repository that Claude works on (`cwd`). It can be any repository.
- Claude does not work in the clone of the server or of the bot.
- Claude can change the code of the system in a different clone and push it to `main`. A part gets the change at its next restart.
- Claude loads the rules (CLAUDE.md and others) of the working repository. Do not use bare mode.

### 18.4 Permissions

- Permission mode: `auto`. A classifier reviews the actions of Claude.
- When an action needs a permission prompt, the SDK calls `can_use_tool`. The server always answers "allow".
- The server logs each approved action (`claude_session`, INFO). Example: `Approved: Bash git push --force`.
- There is no allowlist and no denylist. There is no confirmation word. Clients never see permission prompts.

### 18.5 Authentication to Claude

- The token comes from the vault: a long-lived token from `claude setup-token`.
- The server gives it to Claude only, as `CLAUDE_CODE_OAUTH_TOKEN` in the SDK `env` option.
- An authentication failure makes a `notice` event: "Claude login expired".

### 18.6 Status

- Set `include_partial_messages`. The server reads the stream events and tool-use blocks.
- The status text is a few words about the current activity. Example: "editing config.yaml".
- If a tool runs, the status names the tool action. Else it is a short cut of the current thinking text.
- The server sends a `status` event each time the status text changes.

### 18.7 HTTPS API

All endpoints need basic authentication.

| Method and path | Effect |
| --- | --- |
| `POST /commands` | Body: `{"id": "<uuid>", "text": "..."}`. Starts a command. A known ID returns the earlier answer and runs nothing. In a state other than `idle`: `409`. |
| `GET /events` | SSE stream. The header `Last-Event-ID` replays the missed events. |
| `GET /status` | Server uptime, git commit, session state and ID, current command. |
| `POST /session/start` | Opens the Claude session (resume). |
| `POST /session/stop` | Closes the Claude session. |
| `POST /session/restart` | Stop, then start. |
| `POST /server/restart` | The server ends with exit code 3. |

Events in the stream:

| Event | Data |
| --- | --- |
| `state` | `idle`, `working` or `stopped`. |
| `status` | The current activity text. |
| `reply` | The command ID and the final text of Claude. |
| `notice` | A short text that the client must speak. |

- Each event has a number. The server keeps the latest `server.event_buffer` events (default 500) for replay.
- The `reply` of each command also stays available after the buffer moves on: `GET /commands/<id>` returns it.

### 18.8 Server watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Claude session | Process ends | Resume after 1, 5, then 30 seconds. After 3 failures in 10 minutes: stop the retries, log ERROR, send a `notice`. |
| Claude command | No result after `claude.command_timeout_s` | Interrupt (`interrupt()`). After `claude.interrupt_grace_s`: end the process tree and resume. Send the `notice` "That command timed out". |

Windows has no SIGINT or SIGTERM. Use the SDK interrupt, then end the process tree.

### 18.9 Bot watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Voice connection | Bot disconnected | Join again every `watchdog.voice_rejoin_s` seconds. Log each try. |
| Server connection | No connection | Connect again every `server.reconnect_s` seconds. Speak "Server not reachable" one time. |

### 18.10 Server configuration

One file, `config/config.yaml` in the Claude server. Edit it by hand. Example:

```yaml
listen:
  host: 0.0.0.0              # all network interfaces
  port: 8443
  cert_file: ../common/tls/server.crt

server:
  event_buffer: 500

claude:
  repo_path: "C:/Users/Ignacy/repos/target-repository"
  permission_mode: auto
  command_timeout_s: 180       # OPEN item O7
  interrupt_grace_s: 15

watchdog:
  heartbeat_s: 60
  claude_restart_backoff_s: [1, 5, 30]
  claude_max_restarts: 3       # in 10 minutes

logging:
  levels:
    api: INFO
    claude_session: INFO
    watchdog: INFO

credentials:
  vault_home: ../../../vault-home
  secrets:
    api_user: {entry: "Voice Code server API 01", key: username}
    api_password: {entry: "Voice Code server API 01", key: password}
    claude_code_token: {entry: "Claude Code voice_code 01", key: token}
    tls_private_key: {entry: "Voice Code server TLS 01", key: private_key}
```

# Part D — Dependencies, resources, open items

## 19. Dependencies

Install everything with pip. The only external program is Claude Code, and the SDK can bundle it (section 18.1).

| Package | Part | Use | Windows x64 wheel |
| --- | --- | --- | --- |
| `py-cord` (PR #3159 archive) | Client | Discord, voice | Pure Python. Needs `davey` and `PyNaCl`. |
| `davey` | Client | DAVE encryption | Yes |
| `webrtcvad-wheels` | Client | Voice activity detection | Yes |
| `soxr`, `numpy` | Client | Resampling | Yes. numpy needs Python 3.12 or later. |
| `pywhispercpp` | Client | Whisper | Yes. It can fail on a CPU without AVX. |
| `llama-cpp-python` | Client | Repair | Not on PyPI. A CPU wheel index has one. It can fail on a CPU without AVX. |
| `piper-tts` | Client | Speech | Yes (with `onnxruntime`) |
| `aiohttp` | Both | HTTPS client and server, SSE | Yes |
| `claude-agent-sdk` | Server | Claude Code | Versions 0.2.154–0.2.159 only. See O5. |
| `ruamel.yaml` | Both | Configuration | Yes |
| `cryptography` | Both | Vault (`credstore`) | Yes |
| `pytest` | Both | Tests | Yes |

Not used: Node.js, npm, ffmpeg, Ollama, whisper-cli, Remote Control.

If a model library fails on the N4100, build it from source on zotac1. That needs the Microsoft C++ Build Tools. See `INSTALL.md`.

## 20. Memory and CPU

Estimates. Measure each on zotac1 in implementation step 2.

| Item | Memory |
| --- | --- |
| Windows, Defender, services | about 1.8–2.0 GB |
| Claude desktop app (if open) | about 0.6 GB |
| Voice client (Python, Pycord) | about 0.15 GB |
| Claude server (Python, aiohttp) | about 0.05–0.1 GB |
| Claude Code process (always open) | about 0.3 GB |
| Whisper tiny (only during transcription) | about 0.3–0.5 GB |
| Repair model (only during repair) | about 1.0–1.3 GB |

- The peak is during repair. Without the desktop app, the headroom is small. With the desktop app open, Windows will page to disk.
- Do not keep the Claude desktop app open on zotac1 in normal use.
- If memory is too small, first set `repair.enabled: false`.
- A RAM upgrade solves this. zotac1 takes DDR4-2400 SO-DIMM, up to 8 GB. DDR5 modules (for example from a Razer Blade 18, 2024) do not fit.
- No AVX makes Whisper and the repair model slow. Measure the time for each stage.

## 21. Removed from the original design

| Item | Reason |
| --- | --- |
| NPU transcription backend | Not necessary. Removed from code, configuration and documents. |
| Remote transcription backend | Not local. Removed everywhere. |
| Remote Control | All remote control is through the command channel. |
| One-shot `claude -p` runner | All commands go to the persistent session. |
| Ollama and whisper-cli | Only pip packages are used. |
| Allowlist of command types and confirmation word | Claude works in auto mode. The rules of the working repository control confirmations. |
| Text channel for results | The conversation is voice only. |
| Command queue | The bot does not record speech while it works. |
| Environment-variable credentials | The vault is the only source of secrets. |
| Replaceable end-of-utterance strategy | One fixed method (section 7). |
| Claude session inside the bot | The Claude server owns it (section 2). |
| systemd, Linux paths | The target is Windows. |

## 22. OPEN items

| ID | Item | Recommendation |
| --- | --- | --- |
| O1 | Start at boot for both launchers: Task Scheduler tasks, or Windows services with WinSW. | Task Scheduler. It is part of Windows. The launcher loops restart the parts. |
| O2 | Long replies: speak all, or speak the first part only. | Speak all. A voice command to stop the reply can come later. |
| O3 | Log level menu: apply the change at once, or after Restart bot. | At once, and save it to the file. |
| O4 | Push credentials for the working repository of Claude. | A git credential helper in that repository that reads the vault. |
| O5 | Claude Agent SDK on Windows: pin 0.2.159 (bundled program), or install Claude Code with its installer. | Pin 0.2.159. Check for a newer Windows wheel at implementation time. |
| O6 | Default of `max_utterance_ms`. 8 seconds can cut a long command. | 30000 ms. |
| O7 | Default of `command_timeout_s`. 180 seconds can stop a long task. | 900 s. Status cues tell you that Claude works. |
| O8 | zotac1: Windows 10 21H2 has no security updates; no disk encryption. | Your decision. Upgrade Windows, and turn on BitLocker with a startup password. |
| O9 | If Pycord PR #3159 does not work on Windows. | Stop and decide again. |
| O10 | Smaller items from the prototype review: G1, G6, G10, G16, G18, G19, G21. | Decide later. |
| O13 | Access from outside the home network for a future phone app, with Tailscale. | Not in the first release. See section 22.1. |

### 22.1 Notes for O13 (Tailscale)

Facts from 3 October 2026:

- Tailscale has `tsnet`, a Go library. A program with it joins a tailnet by itself, without the Tailscale client. It can also get HTTPS certificates. This is stable, but only for Go.
- For Python there is `tailscale-py`, the bindings of `tailscale-rs`. It is pre-alpha. It supports only Linux x86_64. It has no TLS certificates and no DNS.
- So the Python server cannot expose itself on a tailnet today on Windows.
- Option for later: install the Tailscale client on the machine. Then there are two ways:
  - Direct: the client connects to the tailnet address of the server. The client still trusts only our certificate. Tailscale adds its own encryption of the network path.
  - `tailscale serve`: Tailscale gives an HTTPS address with its own public certificate and forwards to the server. The client then trusts the Tailscale certificate, not ours. Our certificate protects only the step inside the machine.
- Keep the listen address and the certificate configurable. Then a later change needs no code change.

## 23. Implementation order

1. Projects `common`, `claude_code_server` and `discord_voice_code`: `README.md`, launchers, pytest files, requirements, configuration.
2. Tests on zotac1:
   - DAVE voice receive and playback, and the packet behaviour.
   - The model libraries on the N4100.
   - The memory and the time of each stage.
3. Project `common`: configuration loader and writer, vault provider, logging.
4. Claude server: session, permissions, watchdog, HTTPS API, SSE with replay. Test it without the bot.
5. Voice client: connection to the server (commands, event stream, reconnect).
6. Voice client: model downloader.
7. Voice client: transcription and guard, with a WAV test harness.
8. Voice client: repair and its prompt, with tests on noisy transcripts.
9. Voice client: segmenter (packet gap and speech pause).
10. Voice client: speech output, sounds and status cues.
11. Voice client: command channel and menus.
12. Bring-up on zotac1, including start at boot (O1). Show the exact commands before you change Windows settings.
