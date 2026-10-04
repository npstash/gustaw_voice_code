# Voice Code — design

Status: draft for review. There are no open decisions. One item is deferred (section 22).

Sources:

- The original design: `discord-code/DESIGN.md` on Google Drive, 2 October 2026.
- The decisions of 2 to 4 October 2026, in text and in voice.

Where this file and the original design differ, this file applies.

## 1. Purpose

Speak to Claude Code while you drive. Hear the result.

- You speak into a Discord voice channel from the Discord app on your phone.
- A bot transcribes the speech, repairs the text and sends it to Claude Code.
- Claude Code works on a git repository.
- The bot speaks the result back into the voice channel.

The conversation with Claude is voice only. Text is only for maintenance, when you do not drive. The exception is a typed command in the voice channel (section 11.5). Its main use is tests.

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
- A client that connects again gets the last reply, if the reply is recent (section 11.4).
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
| OS | Windows 10 Pro, version 21H2, build 19044 |

Consequences:

- Memory is tight. See section 20.
- The CPU has no AVX. Prebuilt model libraries can fail on it, and models run slower. See sections 19 and 20.

# Part A — Voice client (Discord bot)

## 4. Discord layout

One Discord server (guild) with three channels. The bot gets their IDs from its configuration:

| Channel | Use |
| --- | --- |
| Voice channel | The conversation with Claude, in voice. Its text chat accepts typed commands (section 11.5). |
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

A typed command skips steps 2 to 6 (section 11.5).

The bot does nothing with the content of the conversation. Rules for the style of the conversation are in the repository that Claude works on.

Only one heavy model is in memory at a time. The order is: load Whisper, transcribe, unload Whisper; load the repair model, repair, unload it.

## 6. Voice capture

- Library: Pycord (`py-cord`). Pin it to the commit of pull request #3159. That commit adds DAVE voice receive.
- Install Pycord from a GitHub archive URL, not from a git URL. Then pip needs no git.
- Discord encrypts voice end to end (DAVE) since 2 March 2026. The bot is a member of the call, so it gets the keys.
- Released Pycord cannot decrypt received voice. If PR #3159 fails on Windows, stop and ask the owner.
- Convert each audio chunk to mono: use the average of L and R.
- Then resample it from 48 kHz to 16 kHz with soxr.
- Keep one segmenter for each allowed speaker.

## 7. Segmentation

The end of an utterance is the first of these two events:

- **Packet gap**: no audio packet comes from the speaker for `segmenter.packet_gap_ms`.
- **Speech pause**: webrtcvad finds non-speech frames for `segmenter.silence_timeout_ms`.

Two signals are necessary. Usually Discord stops the packets when you stop to speak. Sometimes it sends noise after you stop.

Other rules:

- An utterance with less than `segmenter.min_utterance_ms` of speech (default 500) is noise. Trailing non-speech frames do not count. The bot discards it.
- At `segmenter.max_utterance_ms` (default 90000) the bot ends the utterance. This is only a safety limit, for example for a microphone that does not stop.
- The timer of the maximum length starts at the first speech after a pause.
- Each end of an utterance resets the segmenter: a speech pause, a packet gap, the maximum length, or input that the guard discards. The next speech starts a new utterance with a new timer.
- The end-of-utterance logic is fixed. It is not a replaceable strategy.
- Use `webrtcvad-wheels`, not `webrtcvad`. It has the same API and has prebuilt Windows wheels.
- Test the real packet behaviour on zotac1 in implementation step 2.

## 8. Transcription

- Engine: whisper.cpp through the Python binding `pywhispercpp`.
- Model: a whisper.cpp model file from the downloader (section 15). The default is `ggml-tiny.en-q5_1.bin`.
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
- Model: Qwen2.5-0.5B-Instruct, 4-bit GGUF (Q4_K_M), from the downloader. About 0.5–0.6 GB in memory.
- The prompt asks for one cleaned instruction on one line. It fixes misheard technical and git words. It must never add intent. Empty or unusable input gives empty output.
- Temperature: 0.0–0.2.
- Context: the prompt also gets the last `repair.context_turns` turns of the conversation (default 3). A turn is one command that the client sent and the reply to it. The client keeps the turns in memory.
- The context window of the model is `repair.context_tokens` (default 2048). If the prompt does not fit, the client drops the oldest turns first.
- Load the model only after Whisper is unloaded. Unload it after use.
- When repair changes the text, the bot logs the text before and after it (`repair`, INFO).
- When repair is off, the bot sends the raw text (after the guard) to the Claude server. The repair model is not loaded.
- Empty repair output: the bot speaks "I did not get a command" and listens again.

## 10a. Languages

- The system supports English and Polish.
- The voice client does not detect the language and does not interpret language commands. Claude changes the language of its replies by itself.
- `language.mode` selects the models:
  - `single`: the models of one language are in memory at a time. English: Whisper `tiny.en` and an English Piper voice. Polish: the multilingual Whisper `tiny` with the language set to Polish, and a Polish Piper voice. Whisper has no Polish-only model.
  - `multilingual`: the multilingual Whisper `tiny` with automatic language detection, and a Piper voice for each language.
- Each `reply` event carries the language of the reply (section 18.7).
- If the loaded models do not cover that language, the client unloads them and loads the correct models. Then it speaks the reply.
- The client does not listen during the reload. The next utterance uses the new language.
- In `multilingual` mode, a change of language needs no reload.
- In `single` mode, to change the language, ask Claude in the current language. Claude then replies in the new language.
- At start, the client loads the models of `language.default`.
- The repair prompt is in the active language.
- A change of `language.mode` needs no change in the server or in the API.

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

- The bot sends each command as a JSON request: `{"id": "...", "text": "...", "mode": "voice"}`.
- The bot sends each command with a new ID that it makes (a UUID).
- The voice client always sets `mode` to `voice`. It does not know how the server gives the mode to the agent (section 18.6b).
- If the bot gets no answer, it sends the same command with the same ID again. The server runs it only one time.
- The bot sends a command only when the server reports the state `idle`.

### 11.4 Event stream

- The bot keeps one open Server-Sent Events (SSE) connection to the server.
- Each event has a type and a JSON body (section 18.7).
- When the connection breaks, the bot connects again. Status and notices from the time without a connection are lost. They are never sent again.
- At each new connection, the server first sends its current `state`. If the last reply is not older than `server.reply_replay_s` and was not sent yet, the server then sends it one time (section 18.7).
- The bot keeps the latest status event in memory. It speaks it on demand and on the timer (section 12.4).
- The bot speaks each `reply` event. It decides which other events it speaks (section 13.4).

### 11.5 Typed commands in the voice channel

- The Discord voice channel also has a text chat. The bot reads the messages of allowed users in this chat.
- Each message is a command. It skips all audio work: segmentation, transcription, guard and repair.
- The message goes directly to the server layer (11.3), with the mode `voice`. The bot speaks the reply.
- The bot accepts a typed command only in the Listening state. It logs other typed text and discards it.
- The bot writes no text into this chat.
- This feature is always on. Its main use is to test the server layer without speech.
- The bot needs the Discord intent for message content.

### 11.6 Layers of the voice client

The voice client has two layers:

| Layer | Contents |
| --- | --- |
| Audio layer | Voice capture, segmentation, transcription, guard, repair, speech output. |
| Server layer | Commands, event stream, reconnect, calls to the server API. |

- The layers are separate. You can test each layer by hand without the other.
- You test the audio layer by hand, with the bot in Discord. There is no test tool and no test setting for it.
- The server layer has three inputs: speech (through the audio layer), typed commands (11.5) and the command-line mode.

Command-line mode:

- It is the same client with a different entry point: `run.bat cli` or `run.sh cli`.
- It loads no Discord library, no audio library and no model.
- It reads one command from each line of standard input. It sends the command to the server with the mode `text`.
- It prints the events of the server: `state`, `status`, `reply` and `notice`.
- It has no maintenance channels and no configuration menus. It prints no log lines.
- It reads the server address, the certificate and the vault entries from the configuration of the voice client.
- It can talk to a live server. It uses the vault credentials and the committed certificate, like the bot.

### 11.7 Tests and CI of the voice client

- CI tests only the server layer, through the command-line mode. CI does not test the audio layer. The owner tests it by hand.
- In CI, the command-line mode talks to a fake server that follows the message schemas (18.7a). CI has no vault and uses no secrets.
- A CI test can run a scripted conversation: a sequence of commands and the expected events.
- The requirements are in two files. `requirements.txt` holds the server layer and the command-line mode. `requirements-audio.txt` holds Discord and the model libraries.
- `run.sh test` installs only `requirements.txt` and `requirements-dev.txt`. So CI never installs or compiles a model library.
- The bot entry point installs both files.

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
- Error events from the server are status events (kind `error`). All rules of this section apply to them.
- Each status cue, automatic or on demand, resets the automatic timer. The next automatic cue comes a full interval later.
- The bot always speaks the final reply. A status cue is short, so the reply waits for it to end.
- The bot speaks the full reply. It never shortens a reply. The voice-mode rule of the working repository keeps spoken replies short.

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
| `server_client` | Commands sent, replies, status and notices received (INFO), server errors (ERROR), connection state. |
| `feedback` | Spoken messages, status cues. |
| `downloader` | Download progress and checks. |

- At INFO, the bot log holds the full conversation: your text and the replies of Claude.
- The default level of all components is INFO.
- At DEBUG, the watchdog writes a health line every `watchdog.heartbeat_s` seconds.
- The health line shows the voice connection, the server connection, the bot state and free memory.

### 13.3 Claude server log

Destination: a local log file, in `.local_assets/logs/` of the server. The server never writes to Discord.

Each ERROR line of the server also goes to the clients as a `status` event of kind `error`. The `server_client` component of the voice client logs it in the voice client log.

| Component | Examples of log lines |
| --- | --- |
| `api` | Requests, authentication failures, client connections. |
| `claude_session` | Session start and resume, commands, replies (INFO), approved actions (INFO). |
| `watchdog` | Claude restarts, timeouts. At DEBUG: a periodic health line. |

### 13.4 Server events that the bot speaks

The server sends `notice` events for facts about the Claude session, for example the Claude Code lifecycle: crash, start, stop, restart, and commands that failed. Examples: "New Claude session. Earlier context is lost.", "Claude login expired", "Claude is stopped", "You've hit your session limit · resets 3:45pm".

- The server only reports facts. The voice client decides which events it speaks. A later version can make this configurable.
- The first voice client speaks each `notice` and logs it.
- A `reply` is a separate event type. The client never has to read the text to know if an event is a reply.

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
| 3 | Stop Claude | If a command runs, the server interrupts it with the SDK `interrupt()`. Then it closes the Claude session. |
| 4 | Restart Claude | Stop Claude, then Start Claude. |
| 5 | Restart bot | Full restart of the bot. Its launcher gets the latest `main` first (section 17). |
| 6 | Restart server | Full restart of the server. Its launcher gets the latest `main` first. |
| 7 | Log levels | Opens the log level menu of the bot (14.4). |
| 8 | Edit configuration | Opens the configuration menu of the bot (14.5). |
| 9 | Server configuration | Opens the configuration menu of the server (14.6). |

### 14.3 Status

The Status command shows:

- bot: uptime, git commit, voice connection, state (Listening, Working, Speaking), free memory, model files, log levels;
- server: uptime, git commit, Claude session state and ID, current command, connection state.

### 14.4 Log level menu

- The menu shows each bot component with a number, and one entry for all components.
- Send `<number> <level>`, for example `1 debug`.
- The new level applies at once. The bot also writes it to its configuration file.
- The log levels of the server are in the server configuration (14.6).

### 14.5 Configuration menu

- The menu shows each parameter of the bot configuration with a number and its current value.
- Send `<number> <new value>`, for example `10 debug`.
- For a list, send the items separated by commas.
- The bot checks the type of the value. It writes the configuration file and keeps your comments.
- The change takes effect after Restart bot.
- `0` goes back to the main menu.
- The configuration holds no secrets, so the menu shows no secrets.
- The server configuration is in its own menu (14.6).

### 14.6 Server configuration menu

- The bot gets the server parameters from `GET /config` and shows each with a number and its current value.
- Send `<number> <new value>`. The bot sends `PUT /config/<key>`.
- The server applies the value at once and saves it to its configuration file.
- A value that needs a restart (for example the port or TLS) gets the answer "applies at restart".
- The bot never writes the server configuration file.

## 15. Bot configuration and model downloader

### 15.1 Configuration file

- One file: `config/config.yaml` in the voice client. You can edit it by hand.
- The bot reads it only at start. It does not watch the file for changes.
- The bot writes it only from the menus (section 14). It keeps the comments (`ruamel.yaml`).
- The file holds no secrets. It holds the names of vault entries.
- The file holds the real Discord IDs. They are not secrets, so they are committed.

Example:

```yaml
discord:                       # the real IDs are committed; they are not secrets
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
  vad_aggressiveness: 2        # 0-3, integers only
  packet_gap_ms: 2000
  silence_timeout_ms: 2000
  min_utterance_ms: 500        # speech only, without trailing silence
  max_utterance_ms: 90000      # safety limit

guard:
  enabled: false
  phrase: "do it"

language:
  mode: single                 # single or multilingual
  default: en                  # en or pl

transcription:
  models:                      # names in "models"
    en: whisper_tiny_en
    pl: whisper_tiny
    multilingual: whisper_tiny
  threads: 4

repair:
  enabled: true
  model: qwen25_0_5b           # a name in "models"
  max_tokens: 640
  temperature: 0.0             # 0.0-0.2
  context_tokens: 2048         # context window of the model
  context_turns: 3             # recent turns in the repair prompt

feedback:
  voices:
    en: piper_en               # a name in "models"
    pl: piper_gosia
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
  whisper_tiny:
    files:
      - url: https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny-q5_1.bin
  qwen25_0_5b:
    files:
      - url: https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/qwen2.5-0.5b-instruct-q4_k_m.gguf
  piper_en:
    files:
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx.json
  piper_gosia:
    files:
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/pl/pl_PL/gosia/medium/pl_PL-gosia-medium.onnx
      - url: https://huggingface.co/rhasspy/piper-voices/resolve/main/pl/pl_PL/gosia/medium/pl_PL-gosia-medium.onnx.json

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
- At start, the downloader checks each model that the configuration uses. In `single` mode it gets the models of both languages, so a change of language needs no download.
- A complete file is not downloaded again. The log shows that the file is present.
- A missing or incomplete file is downloaded. The download goes to a `.part` file. When it is complete, the downloader renames it.
- The log shows the progress of each download.
- A file is complete when its size is equal to the size from the server.
- If the configuration gives a `sha256`, the hash must also be correct.

# Part C — Claude server

## 16. Credentials (both parts)

- The only source of secrets is the vault of this repository (`shared/tools/auth`).
- The vault holds only secrets. IDs and other values that are not secret are in the configuration files.
- Each part reads the vault through `credstore.get_credential(entry, vault_home=...)`.
- Each part sets `credentials.vault_home` in its own configuration. The two locations can differ. Each part opens its vault at start, before it needs a secret.
- There is no environment-variable fallback. Tests use an in-memory fake provider.
- The decrypted key `master.key` is on the disk of each machine that runs a part. Only the account that runs the part can read it.
- Risk: a person with the disk gets all secrets.

Vault entries:

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Voice Code server API 01` | `username`, `password` | Voice client and Claude server |
| `Claude Code voice_code 01` | `token` (from `claude setup-token`) | Claude server |
| `Voice Code server TLS 01` | `private_key` (PEM text) | Claude server |

| Entry that `claude.git_credentials` names | `token` (GitHub) | Claude server |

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

- Windows Task Scheduler starts both launchers at boot, also when nobody logs in.
- The launchers do not register tasks.
- One script installs the two tasks. Another script removes them. You run them by hand, when you decide.
- The install script shows the tasks before it registers them.
- The scripts are in the project `common`.

## 18. Claude server

### 18.1 Library

- Use the Claude Agent SDK for Python (`claude-agent-sdk`) and its `ClaudeSDKClient`.
- The SDK starts the Claude Code program as a child process. No Node.js is necessary: the program is a native binary.
- Pin the SDK to version 0.2.159. It is the newest version with a Windows wheel (`win_amd64`). This wheel bundles the Claude Code program.
- Versions 0.2.160 to 0.2.163 have no Windows wheel on PyPI (facts from 4 October 2026). pip selects a version first, then the wheel for the platform. So an unpinned install gets no Windows wheel.
- No script changes a dependency version automatically. The owner changes a pin by hand.
- When to look again: the owner needs a newer SDK, or GitHub issue anthropics/claude-agent-sdk-python#1349 is closed.
- The web server uses `aiohttp`.

### 18.2 One persistent session

- The server keeps one `ClaudeSDKClient` open. All commands go to this session.
- The server runs one command at a time. It accepts a new command only in the state `idle`.
- Each time Claude reports the session ID, the server saves it in a state file in `.local_assets/state/`.
- At start, the server reads the saved ID and resumes that session (`resume`).
- If resume fails, the server starts a new session and saves the new ID. It sends a `notice` event and logs a WARNING.

### 18.3 Working repository

- `claude.repo_path` sets the repository that Claude works on (`cwd`). It can be any repository.
- Claude does not work in the clone of the server or of the bot.
- Claude can change the code of the system in a different clone and push it to `main`. A part gets the change at its next restart.
- Claude loads the rules (CLAUDE.md and others) of the working repository. Do not use bare mode.
- To push, git uses a credential helper in the working repository. The helper reads a GitHub token from the vault.
- `claude.git_credentials` names the vault entry. The helper logs the entry name, never the value.
- The system does not check that a token is valid.

### 18.4 Permissions

- Permission mode: `auto`. A classifier reviews the actions of Claude.
- When an action needs a permission prompt, the SDK calls `can_use_tool`. The server always answers "allow".
- The server logs each approved action (`claude_session`, INFO). Example: `Approved: Bash git push --force`.
- There is no allowlist and no denylist. There is no confirmation word. Clients never see permission prompts.
- The tool `AskUserQuestion` is off for the session (SDK option `disallowed_tools`). Claude asks its questions in the reply text. You answer with the next command.

### 18.5 Authentication to Claude

- The token comes from the vault: a long-lived token from `claude setup-token`.
- The server gives it to Claude only, as `CLAUDE_CODE_OAUTH_TOKEN` in the SDK `env` option.
- An authentication failure makes a `notice` event: "Claude login expired".

### 18.6 Status

- Set `include_partial_messages`. The server reads the stream events and tool-use blocks.
- The status text is a few words about the current activity. Example: "editing config.yaml".
- If a tool runs, the status names the tool action. Else it is a short cut of the current thinking text.
- The server sends a `status` event each time the status text changes.

### 18.6a Language of replies

- When a reply is complete, the server detects the language of the reply text. The detector knows only the languages in `language.supported`.
- If the confidence is equal to or more than `language.threshold` (default 0.70), the server uses the detected language.
- Else the server keeps the current language.
- The current language is session state. At session start it is `language.default`.
- Claude gets no instruction to tag its language.
- The detector library is `lingua-language-detector`, limited to the languages in `language.supported`.

### 18.6b Mode of a command

- Each command carries its mode: `voice` or `text`. The client that sends the command sets it.
- A command without a mode is a `text` command.
- Only the server decides how the agent gets the mode. Clients do not know the mechanism. A change of the mechanism or of the agent changes only the server.
- For Claude Code, the server puts the line `claude.voice_mode_prefix` before the text of each voice command.
- The server does this for each voice command. It does not rely on the agent to remember the mode, for example after a compaction or a resume.
- The rules of the working repository say how the agent replies in voice mode.

### 18.7 HTTPS API

All endpoints need basic authentication.

| Method and path | Effect |
| --- | --- |
| `POST /commands` | Body: `{"id": "<uuid>", "text": "...", "mode": "voice"}`. `mode` is `voice` or `text`; without it, `text`. Starts a command. A known ID returns the earlier answer and runs nothing. In a state other than `idle`: `409`. |
| `GET /events` | SSE stream. Only live events, and at the start of each connection the current state and the last recent reply (11.4). |
| `GET /status` | Server uptime, git commit, session state and ID, current command, current reply language. |
| `POST /session/start` | Opens the Claude session (resume). |
| `POST /session/stop` | Closes the Claude session. |
| `POST /session/restart` | Stop, then start. |
| `POST /server/restart` | The server ends with exit code 3. |
| `GET /config` | All server configuration values. Secrets are not in the configuration. |
| `GET /config/<key>` | One value. |
| `PUT /config/<key>` | Body: `{"value": ...}`. Applies the value at once and saves it to the configuration file. A value that needs a restart: the answer says "applies at restart". |

All operations except `GET /events` are stateless REST requests. The Claude session and its event stream are the only state of the server.

Events in the stream. Each event has a type and a JSON body. Section 18.7a gives the schema of each message.

| Event | Body |
| --- | --- |
| `state` | `{"state": "idle"}`: `idle`, `working` or `stopped`. |
| `status` | `{"kind": "activity", "text": "..."}`. The kind is `activity` or `error`. |
| `reply` | `{"command_id": "...", "message": "...", "language": "pl"}`. |
| `notice` | `{"kind": "command_failed", "command_id": "...", "text": "..."}`. The kind is `lifecycle`, `command_failed` or `command_dropped`. |

- The server keeps no history of events. It keeps only the last `reply`, the time when it was ready, and a flag that tells if it was sent.
- `server.reply_replay_s` (default 600) sets how long the last reply stays available for a client that connects again.
- The server remembers the ID of the last command. A command sent again with that ID runs nothing and gets the earlier answer.

### 18.7a Message schemas

The schemas below define each message between a client and the server (JSON Schema, draft 2020-12). They are the contract of the API. A message that does not agree with its schema is an error.

How the messages are carried:

| Message | Direction | Carrier |
| --- | --- | --- |
| `CommandRequest` | client → server | Body of `POST /commands` |
| `CommandAccepted` | server → client | Answer to `POST /commands` (`202`) |
| `ConfigSetRequest` | client → server | Body of `PUT /config/<key>` |
| `ConfigValue` | server → client | Answer to `GET /config/<key>` |
| `ConfigValues` | server → client | Answer to `GET /config` |
| `ConfigSetResult` | server → client | Answer to `PUT /config/<key>` |
| `ServerStatus` | server → client | Answer to `GET /status` |
| `SessionResult` | server → client | Answer to `POST /session/start`, `/stop`, `/restart` |
| `RestartResult` | server → client | Answer to `POST /server/restart` |
| `ErrorResponse` | server → client | Answer with status `400`, `401`, `404` or `409` |
| `StateEvent`, `StatusEvent`, `ReplyEvent`, `NoticeEvent` | server → client | SSE `GET /events`: the SSE field `event` holds the type (`state`, `status`, `reply`, `notice`), the field `data` holds the JSON body. SSE events have no `id`. |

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
        "kind": { "enum": ["activity", "error"] },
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
    }
  }
}
```

Notice kinds:

| Kind | Meaning |
| --- | --- |
| `lifecycle` | The Claude session started, was resumed, is new, stopped, crashed, or was interrupted. |
| `command_failed` | A command ended with an error result (section 18.8a). `text` holds the error text of Claude Code. |
| `command_dropped` | The silence check restarts the server. The open command is dropped (section 18.8). |

### 18.8 Server watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Claude session | Process ends | Resume after 1, 5, then 30 seconds. After 3 failures in 10 minutes: stop the retries, log ERROR, send a `notice`. |
| Claude command | A command is open (sent, and no result yet), and no SDK event comes for `claude.silence_restart_s` (default 3600) | 1. Send a `notice`, kind `command_dropped`, to the client. 2. Write an ERROR line to the log. 3. End the server with exit code 3. The launcher starts it again, and the server resumes the saved session. The dropped command is not sent again. |

There is no time limit for a command. A long command that sends events (tool use, text, retries) runs until it ends. When a result comes, the command is closed and the silence check stops until the next command.

### 18.8a How a command ends

Facts from the Claude Code and Agent SDK documentation, 4 October 2026:

| Condition | How the server sees it | Server action |
| --- | --- | --- |
| Normal end | `ResultMessage`, subtype `success` | `reply` event |
| Usage limit (session, weekly, model) or spend limit | The run ends with an error result, for example "You've hit your session limit · resets 3:45pm". No wait, no retry. | `notice`, kind `command_failed`, with the text |
| Authentication failure, low credit, context too long, failed compaction | Error result | `notice`, kind `command_failed` |
| API errors (5xx, 529, timeouts) | Retries with back-off, up to 10. Each retry sends a `system` event `api_retry`. Then an error result. | Status while retrying; then `notice`, kind `command_failed` |
| Connection lost during a response | Up to 3 automatic continuations, then an incomplete result | `reply` or `notice`, kind `command_failed` |
| Interrupt (Stop Claude) | Result with `terminal_reason` `aborted_streaming` or `aborted_tools` | `notice`, kind `lifecycle` |
| Claude Code process ends | `ProcessError` or `ResultError`, the message stream ends | Watchdog: resume the session |
| Long tool run | No events while the tool runs. Bash stops a command after at most 10 minutes. Subagents have a stall limit of 10 minutes. | Nothing. Below the silence limit. |
| Clarifying question of Claude | The tool `AskUserQuestion` is off (18.4). Claude asks in the reply text. | `reply` event |

Only a real hang remains silent for `claude.silence_restart_s`.

### 18.9 Bot watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Voice connection | Bot disconnected | Join again every `watchdog.voice_rejoin_s` seconds. Log each try. |
| Server connection | No connection | Connect again every `server.reconnect_s` seconds. Speak "Server not reachable" one time. |

### 18.10 Server configuration

One file, `config/config.yaml` in the Claude server. Edit it by hand, or use the server configuration menu (14.6). Changes by hand take effect after Restart server. Example:

```yaml
listen:
  host: 0.0.0.0              # all network interfaces
  port: 8443
  cert_file: ../common/tls/server.crt

server:
  reply_replay_s: 600

claude:
  repo_path: "C:/Users/Ignacy/repos/target-repository"
  git_credentials: {entry: "GitHub npstash/all 01", key: token}   # an example
  permission_mode: auto
  voice_mode_prefix: "[Voice mode] This command was spoken. The reply will be spoken."
  silence_restart_s: 3600

language:
  supported: [en, pl]
  default: en
  threshold: 0.70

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
| `lingua-language-detector` | Server | Language of replies | Yes |
| `claude-agent-sdk` | Server | Claude Code | Pinned to 0.2.159, the newest version with a Windows wheel (section 18.1). |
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
| Repair model (only during repair) | about 0.5–0.6 GB |

- The peak is during repair. Without the desktop app, the headroom is small. With the desktop app open, Windows will page to disk.
- Do not keep the Claude desktop app open on zotac1 in normal use.
- If memory is too small, first set `repair.enabled: false`.
- A RAM upgrade solves this. zotac1 takes DDR4-2400 SO-DIMM, up to 8 GB. DDR5 modules (for example from a Razer Blade 18, 2024) do not fit.
- No AVX makes Whisper and the repair model slow. Measure the time for each stage.

## 21. Removed from the original design

| Item | Reason |
| --- | --- |
| NPU transcription backend | Not necessary. |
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
| Language detection in the voice client | The server detects the language of each reply (section 18.6a). |
| A Claude Code mod for language detection | It gives no advantage over detection in the server. |

## 22. Deferred

### 22.1 Access from outside the home network

Not in the first release. Decide when the phone app starts. The notes below help that decision.

Notes (Tailscale)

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
5. Voice client: server layer (commands, event stream, reconnect) and the command-line mode, with CI tests against a fake server (11.7).
6. Voice client: model downloader.
7. Voice client: transcription and guard.
8. Voice client: repair and its prompt.
9. Voice client: segmenter (packet gap and speech pause).
10. Voice client: speech output, sounds and status cues.
11. Voice client: command channel, menus and typed commands (11.5).
12. Bring-up on zotac1, including the scripts for the scheduled tasks (section 17.3). Show the exact commands before you change Windows settings.
