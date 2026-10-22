# Voice Code — design

## 1. Purpose

Speak to Claude Code while you drive. Hear the result.

- You speak into a Discord voice channel from the Discord app on your phone.
- A bot transcribes the speech, repairs the text and sends it to Claude Code.
- Claude Code works on a git repository.
- The bot speaks the result back into the voice channel.

The conversation with Claude is in voice. You can also type a command in the text channel (section 12.5). Maintenance uses Discord text channels (sections 14 and 16).

All parts are free and run on one mini PC, zotac1. Claude Code and Discord are the only remote services.

## 2. Parts

The system has two parts. Each part is a separate process with its own launcher, configuration, vault location and log file.

| Part | Job |
| --- | --- |
| **Claude server** | Starts and supervises the headless Claude Code session. Gives an HTTPS API. Contains nothing about audio or Discord. |
| **Voice client** | Does all audio work: capture, segmentation, transcription, guard, repair, speech. Sends finished text to the Claude server. The voice client is the Discord bot. |

- The HTTPS API (section 20.9) is the only interface between the parts.
- The parts can run on the same machine or on different machines. Both run on zotac1.

Repository layout: the group `projects/voice_code/` holds five projects.

| Project | Contents |
| --- | --- |
| `projects/voice_code/design/` | This design, the installation guide and the decision log. |
| `projects/voice_code/claude_code_server/` | The Claude server. Its own `run.bat`, `run.sh`, venv, requirements, configuration and tests. |
| `projects/voice_code/discord_voice_code/` | The voice client for Discord. Its own `run.bat`, `run.sh`, venv, requirements, configuration and tests. |
| `projects/voice_code/common/` | Code that both parts need: configuration, vault provider, logging. The TLS certificate and its tool. The scheduled-task scripts. Each part installs it in its venv with `pip install -e`. |
| `projects/voice_code/deployment/` | The changes to the OS of zotac1, the scripts that make them and the recovery steps. |

## 3. Target machine

| Item | Value |
| --- | --- |
| Name | `zotac1` |
| Model | ZOTAC ZBOX CI329 nano |
| CPU | Intel Celeron N4100, 4 cores, 1.1–2.4 GHz. No AVX instructions. |
| Memory | 4 GB installed, 3.83 GB usable |
| OS | Windows 10 Pro, version 21H2, build 19044 |
| Python | 3.14, in `C:\Program Files\Python314`. No `py` launcher. |

Constraints:

- Memory is tight. See section 23.
- The CPU has no AVX. The prebuilt wheels of `pywhispercpp` and `llama-cpp-python` stop with an illegal instruction on it (seen on 2026-10-07). The launcher installs wheels built without AVX. See section 22.
- The OS changes for Voice Code are in `projects/voice_code/deployment/os_changes.md`.

# Part A — Voice client

## 4. Discord layout

One Discord server (guild) with four channels. The bot gets their IDs from its configuration:

| Channel | Use |
| --- | --- |
| Voice channel | The conversation with Claude, in voice. The bot ignores the text chat of this channel. |
| Text channel | Text. Typed commands and the replies of Claude (section 12.5). |
| Log channel | Text. The bot writes all its log lines here. |
| Command channel | Text. You control the system with numbered commands (section 16). |

The bot writes text only in the text channel, the log channel and the command channel.

The bot joins the voice channel when an allowed user is in it. It leaves the voice channel when no user is in it. Other bots do not count as users.

`discord.allowed_user_ids` is a list of user IDs. The bot accepts speech and commands only from these users. The value `"*"` accepts all users. The Claude server does not check users. It accepts each client that authenticates (section 12.2).

## 5. Pipeline

1. You speak in the voice channel. The Discord app uses voice activity mode, not push-to-talk.
2. The bot receives your audio. It converts 48 kHz stereo to 16 kHz mono (section 6).
3. The segmenter finds the end of the utterance (section 7).
4. Whisper transcribes the utterance (section 8).
5. The guard checks the raw transcription, if the guard is enabled (section 9).
6. The repair model repairs the text, if repair is enabled (section 10).
7. The bot sends the text to the Claude server (section 12.3).
8. While Claude works, the bot speaks short status cues from the event stream (section 13.4).
9. The bot speaks the final reply from the event stream (section 13).

A typed command skips steps 2 to 6 (section 12.5).

Only one heavy model is in memory at a time. The order is: load Whisper, transcribe, unload Whisper; load the repair model, repair, unload it.

## 6. Voice capture

- Library: Pycord (`py-cord`), pinned to the commit of pull request #3159. That commit adds DAVE voice receive.
- Install Pycord from a GitHub archive URL, not from a git URL.
- The archive at this commit does not install as it is. It has no version, and its package list does not include three voice packages. `install_pycord.py` gives the version and adds the packages.
- Convert each audio chunk to mono: use the average of L and R.
- Then resample it from 48 kHz to 16 kHz with soxr.
- Keep one segmenter for each allowed speaker.

## 7. Segmentation

The end of an utterance is the first of these two events:

- **Packet gap**: no audio packet comes from the speaker for `segmenter.packet_gap_ms`.
- **Speech pause**: webrtcvad finds non-speech frames for `segmenter.silence_timeout_ms`.

Other rules:

- Library: `webrtcvad-wheels`.
- An utterance with less than `segmenter.min_utterance_ms` of speech (default 500) is noise. Trailing non-speech frames do not count. The bot discards it.
- At `segmenter.max_utterance_ms` (default 90000) the bot ends the utterance. This is a safety limit, for example for a microphone that does not stop.
- The timer of the maximum length starts at the first speech after a pause.
- Each end of an utterance resets the segmenter: a speech pause, a packet gap, the maximum length, or input that the guard discards. The next speech starts a new utterance with a new timer.

## 8. Transcription

- Engine: whisper.cpp through the Python binding `pywhispercpp`.
- Model: a whisper.cpp model file from the downloader (section 17.2). Section 11 gives the model of each language.
- Load the model before use. Unload it after use.

## 9. Guard

The guard is optional. It detects input that the network cut short.

- Configuration: `guard.enabled` (true or false) and `guard.phrase` (for example `do it`).
- The bot checks the **raw** Whisper text, before repair.
- The text must end with the exact guard phrase. There is no tolerance.
- Guard phrase present: the bot removes the phrase. Then the text goes to repair, or to the Claude server if repair is off. Claude never gets the guard phrase.
- Guard phrase absent: the bot discards the input. It speaks a short phrase that tells you the input was incomplete. Then it listens again.
- Each discarded input makes a log line with the raw text (component `transcription`, level INFO).

## 10. Repair

Repair is optional: `repair.enabled`.

On zotac1, repair is off. One repair took 64 seconds and changed the meaning of the command (2026-10-07).

- Engine: llama.cpp through the Python binding `llama-cpp-python`.
- Model: Qwen2.5-0.5B-Instruct, 4-bit GGUF (Q4_K_M), from the downloader. About 0.5–0.6 GB in memory.
- The prompt asks for one cleaned instruction on one line. It fixes misheard technical and git words. It must never add intent. Empty or unusable input gives empty output.
- The prompt is in the active language (section 11).
- Temperature: `repair.temperature`, 0.0–0.2.
- Context: the prompt also gets the last `repair.context_turns` turns of the conversation (default 3). A turn is one command that the client sent and the reply to it. The client keeps the turns in memory.
- The context window of the model is `repair.context_tokens` (default 2048). If the prompt does not fit, the client drops the oldest turns first.
- Load the model only after Whisper is unloaded. Unload it after use.
- When repair changes the text, the bot logs the text before and after it (`repair`, INFO).
- When repair is off, the bot sends the raw text (after the guard) to the Claude server. The repair model is not loaded.
- Empty repair output: the bot speaks "I did not get a command" and listens again.

## 11. Languages

- The system supports English and Polish.
- Claude selects the language of each reply. Each `reply` event carries that language (section 20.7).
- `language.mode` selects the models:
  - `single`: the models of one language are in memory at a time. English: Whisper `tiny.en` and an English Piper voice. Polish: the multilingual Whisper `tiny` with the language set to Polish, and a Polish Piper voice.
  - `multilingual`: the multilingual Whisper `tiny` with automatic language detection, and a Piper voice for each language.
- At start, the client loads the models of `language.default`.
- If the loaded models do not cover the language of a reply, the client unloads them and loads the correct models. Then it speaks the reply.
- The client does not listen during the reload. The next utterance uses the new language.
- In `single` mode, to change the language, ask Claude in the current language. Claude then replies in the new language.

## 12. Connection to the Claude server

### 12.1 Transport

- HTTPS only. Both parts use `aiohttp`.
- The server uses a self-signed certificate: `projects/voice_code/common/tls/server.crt`. It is committed. Both parts get it from the clone.
- The private key of the certificate is in the vault (section 18), never in the repository.
- The client trusts only this certificate and does not check the host name. In Python: load `server.crt` as the only trusted certificate, set `check_hostname = False` and keep `verify_mode = CERT_REQUIRED`.
- Python `ssl` reads a key only from a file. At start, the server writes the key to `.local_assets/tls/` with access for its own account only. It loads the key and deletes the file at once.
- The server listens on `0.0.0.0` (all network interfaces), port `listen.port`.
- `server.url` in the bot configuration sets the address of the server, for example `https://127.0.0.1:38443`.
- A client on another machine needs a Windows Firewall rule for the port.
- Connections to public services (Discord, Hugging Face) use the certificate check of the OS, through `truststore`. On Windows, Python alone cannot get a root certificate that the OS did not load yet.

Make or replace the certificate:

1. Run the certificate tool of the `common` project. It makes a new key pair.
2. The tool writes the certificate to `projects/voice_code/common/tls/server.crt`.
3. The tool writes the private key directly to the vault. The key is never shown and never written to the repository.
4. Commit the certificate and the vault change. Restart both parts.

### 12.2 Authentication

- HTTP basic authentication on each request, over HTTPS.
- The user name and password are in the vault (section 18). The bot and the server read the same vault entry, each from its own vault location.

### 12.3 Commands

- The bot sends each command as a JSON request: `{"id": "...", "text": "...", "mode": "voice"}` (section 20.10).
- The bot makes a new ID (a UUID) for each command.
- The bot sets `mode` to `voice` for a spoken command. For a typed command, `discord.typed_mode` sets it (12.5).
- If the bot gets no answer, it sends the same command with the same ID again. The server runs it only one time.
- The bot sends a command only when the server reports the state `idle`.

### 12.4 Event stream

- The bot keeps one open Server-Sent Events (SSE) connection to the server.
- Each event has a type and a JSON body (section 20.9).
- When the connection breaks, the bot connects again. Status and notices from the time without a connection are lost.
- At each new connection, the server first sends its current `state`. If the last reply is not older than `server.reply_replay_s` and was not sent yet, the server then sends it one time.
- The bot keeps the latest status event in memory. It speaks it on demand and on the timer (section 13.4).
- The bot speaks each `reply` and each `notice` event, and logs them (section 14.4).
- The bot also writes each `reply` as text into the text channel (`discord.text_channel_id`). It does this also when it is not in the voice channel. A long reply goes into more than one message.
- When the bot is not in the voice channel, it does not speak. The reply is then only in the text channel and in the log.

### 12.5 Typed commands in the text channel

- The text channel (`discord.text_channel_id`) is a Discord text channel. The bot reads the messages of allowed users in this channel.
- The bot ignores the text chat of the voice channel. It reads nothing there and writes nothing there.
- Each message is a command. It skips all audio work: segmentation, transcription, guard and repair.
- The message goes directly to the server layer (12.3), with the mode of `discord.typed_mode`: `text` (default) or `voice`. A change of this value applies to the next command. The bot speaks the reply and writes it into this channel (12.4).
- The bot accepts a typed command only in the Listening state. It logs other typed text and discards it.
- When the server accepts a typed command, the bot adds the reaction 👍 to the message. When the server does not accept it, the bot adds no reaction and speaks the reason (13.5).
- The bot writes only the replies into this channel.
- The bot does not read the text of a command. A slash command, for example `/model opus` or `/claude model opus`, is a typed command like each other. The server interprets it (20.13).
- This feature is always on.
- The bot needs the Discord intent for message content.

### 12.6 Layers and command-line mode

The voice client has two layers:

| Layer | Contents |
| --- | --- |
| Audio layer | Voice capture, segmentation, transcription, guard, repair, speech output. |
| Server layer | Commands, event stream, reconnect, calls to the server API. |

- The layers are separate. Each layer can be tested by hand without the other.
- The audio layer is tested only by hand, with the bot in Discord.
- The server layer has three inputs: speech (through the audio layer), typed commands (12.5) and the command-line mode.

Command-line mode:

- It is the same client with a different entry point: `run.bat cli` or `run.sh cli`.
- It loads no Discord library, no audio library and no model.
- It reads one command from each line of standard input. It sends the command to the server with the mode `text`.
- It prints the events of the server: `state`, `status`, `reply` and `notice`.
- It has no maintenance channels and no configuration menus. It prints no log lines.
- It reads the server address, the certificate and the vault entries from the configuration of the voice client.
- It can talk to a live server. It uses the vault credentials and the committed certificate, like the bot.

### 12.7 Tests and CI of the voice client

- CI tests only the server layer, through the command-line mode.
- In CI, the command-line mode talks to a fake server that follows the message schemas (20.10). CI uses no secrets.
- A CI test can run a scripted conversation: a sequence of commands and the expected events.
- The requirements are in two files. `requirements.txt` holds the server layer and the command-line mode. `requirements-audio.txt` holds Discord and the model libraries.
- `run.sh test` installs only `requirements.txt` and `requirements-dev.txt`.
- The bot entry point installs both files.

# Part B — Spoken output and maintenance (voice client)

## 13. Spoken output

### 13.1 Speech engine

- Piper through the Python package `piper-tts`. A Piper voice (two files) comes from the downloader.
- Piper output goes through soxr to 48 kHz stereo PCM. The bot plays it as raw PCM.

### 13.2 States of the bot

| State | Meaning |
| --- | --- |
| Listening | The bot records your speech. |
| Working | The bot transcribes or repairs, or the server reports `working`. |
| Speaking | The bot speaks the reply. |

The bot records speech only in the Listening state.

### 13.3 Sounds

- Sound 1: the bot starts to listen.
- Sound 2: the bot ends the utterance and starts to work on it.
- Sound 3: the bot sent the spoken command to the server, and the server accepted it. A typed command gets a reaction instead (12.5).
- The three sounds are different. The bot makes them in code.

### 13.4 Status cues while Claude works

- Every `feedback.narration_interval_s` seconds (default 15), the bot speaks the latest status.
- The bot speaks the status at that moment. Older statuses are not spoken.
- If you speak while Claude works, the bot speaks the latest status at once. It does not play sound 1.
- This on-demand cue comes at most once in `feedback.status_cooldown_s` seconds (default 10).
- Each `log` event of level `ERROR` from the server is also a status for the cues (14.3). All rules of this section apply to it. The bot never speaks `log` events of other levels.
- Each status cue, automatic or on demand, resets the automatic timer. The next automatic cue comes a full interval later.
- The bot always speaks the final reply. If a status cue plays, the reply waits until it ends.
- The bot speaks the full reply. It never shortens a reply.

### 13.5 Other spoken messages

The bot speaks a short message for each failure that you must know about. Examples: incomplete input (guard), no usable command, server not reachable, and each `notice` event from the server.

## 14. Logs

### 14.1 Log lines

Each line has the time, the level, the component and the message. Levels: `ERROR`, `WARNING`, `INFO`, `DEBUG`. Each component has its own level.

- The log files get all lines, at all levels, also `DEBUG`. The level settings do not change the files.
- The level of a component selects the lines that go out of the part: the bot levels select the lines for the Discord log channel (14.2), the server levels select the lines for the clients (14.3).

Use these levels:

- `INFO`: the results that you see as a user: commands that the bot sends, replies, notices, status texts of Claude. Also lifecycle changes: start, stop, connections, joins and leaves of the voice channel.
- `ERROR`: also each unexpected error. Each part writes it with its traceback to its log file before it stops.
- `DEBUG`: frequent lines that only show that the system is active: utterances, discarded noise, transcriptions, inputs that the guard discards, spoken messages, status cues, model files that are present, health lines.

### 14.2 Voice client log

Destinations: the log channel and a local log file in `.local_assets/logs/`. The file gets all lines. The log channel gets the lines at or above the level of each component.

- The bot groups lines into Discord messages of up to 2000 characters. It sends a message at most every 2 seconds.
- The file also holds lines from before the Discord connection, for example a failure at start.

Components:

| Component | Examples of log lines |
| --- | --- |
| `watchdog` | Voice reconnects, server reconnects. At DEBUG: a periodic health line. |
| `voice_capture` | Voice connection, users that join and leave the voice channel (INFO). New speakers (DEBUG). No line for each packet. |
| `segmenter` | Start and end of utterances, discarded noise (DEBUG). |
| `transcription` | Raw text and inputs that the guard discarded (DEBUG). |
| `repair` | Text before and after a change (INFO). |
| `server_client` | Commands sent, replies, status and notices received (INFO), server errors (ERROR), connection state. |
| `feedback` | Changes of the language models (INFO). Spoken messages and status cues (DEBUG). |
| `downloader` | Download progress (INFO). Files that are present (DEBUG). |

- At INFO, the bot log holds the full conversation: the commands that the bot sends and the replies of Claude.
- The default level of all bot components is INFO. The default level of all server components is ERROR (14.3).
- The watchdog writes a health line every `watchdog.heartbeat_s` seconds, at DEBUG.
- The health line shows the voice connection, the server connection, the bot state and free memory.

### 14.3 Claude server log

Destinations: a local log file, in `.local_assets/logs/` of the server, and the clients.

- The file gets all lines.
- The server sends each line at or above the level of its component to the clients, as a `log` event (20.10). The default level of all server components is `ERROR`.
- The server sends at most 20 log events in each second. The next event that goes out reports the number of dropped lines.
- The bot writes each `log` event only into the log channel, as the component `server`: `<server component>: <message>`. It does not write them into its log file, because the server log file has them. The bot levels do not filter these lines.
- An `ERROR` line can always go out, because `ERROR` is the highest level of a component.
- The command-line mode prints the `log` events like the other events.

The server sends its ERROR lines only as `log` events. A `status` event has only the kind `activity`.

| Component | Examples of log lines |
| --- | --- |
| `api` | Requests, authentication failures, client connections. |
| `claude_session` | Session start and resume, commands, replies (INFO), approved actions (INFO). |
| `watchdog` | Claude restarts, timeouts. At DEBUG: a periodic health line. |

### 14.4 Notices

The server sends `notice` events for facts about the Claude session: the Claude Code lifecycle (crash, start, stop, restart) and commands that failed. Examples: "New Claude session. Earlier context is lost.", "Claude login expired", "Claude is stopped", "You've hit your session limit · resets 3:45pm".

- The server only reports facts. The voice client decides which events it speaks.
- The bot speaks each `notice` and logs it.

## 15. Bot watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Voice connection | Bot disconnected while an allowed user is in the voice channel | Join again every `watchdog.voice_rejoin_s` seconds. Log each try. |
| Server connection | No connection | Connect again every `server.reconnect_s` seconds. Speak "Server not reachable" one time. |

## 16. Command channel

### 16.1 Rules

- Only allowed users can give commands.
- At the end of each output, the bot shows the list of available commands with numbers.
- You select a command with its number.
- The output shows no status at the top. Use the Status command.
- The bot always runs. Start, Stop and Restart Claude act only on the Claude session in the server.

### 16.2 Main menu

| No. | Command | Effect |
| --- | --- | --- |
| 1 | Status | Shows the status of the bot and of the server now. See 16.3. |
| 2 | Start Claude | The server opens the Claude session (resume). |
| 3 | Stop Claude | If a command runs, the server interrupts it with the SDK `interrupt()`. Then it closes the Claude session. |
| 4 | Restart Claude | Stop Claude, then Start Claude. |
| 5 | Restart bot | Full restart of the bot. The bot sends its answer first, then ends with exit code 3. Its launcher gets the latest `main` first (section 19). |
| 6 | Restart server | Full restart of the server. Its launcher gets the latest `main` first. |
| 7 | Log levels | Opens the log level menu of the bot (16.4). |
| 8 | Edit configuration | Opens the configuration menu of the bot (16.5). |
| 9 | Server configuration | Opens the configuration menu of the server (16.6). |

### 16.3 Status

The Status command shows:

- bot: uptime, git commit, voice connection, state (Listening, Working, Speaking), free memory, model files, log levels;
- server: uptime, git commit, Claude session state and ID, current command, connection state.

### 16.4 Log level menu

- `0` (Back) is the first entry of each submenu.
- The menu shows each bot component with a number, one entry for all bot components, and one entry for all server components.
- Send `<number> <level>`, for example `1 debug`.
- A bot level applies at once. The bot also writes it to its configuration file.
- The entry for all server components sets `logging.levels.<component>` of each server component through the server configuration API (16.6). These levels select the server lines in the log channel (14.3).

### 16.5 Configuration menu

- The menu shows each parameter of the bot configuration with a number and its current value.
- Send `<number> <new value>`, for example `10 debug`.
- For a list, send the items separated by commas.
- The bot checks the type of the value. It writes the configuration file and keeps your comments.
- The change takes effect after Restart bot.
- `0` goes back to the main menu.

### 16.6 Server configuration menu

- The bot gets the server parameters from `GET /config` and shows each with a number and its current value.
- Send `<number> <new value>`. The bot sends `PUT /config/<key>`.
- The server applies the value at once and saves it to its configuration file.
- A value that needs a restart (for example the port or TLS) gets the answer "applies at restart".
- The bot never writes the server configuration file.

## 17. Bot configuration and model downloader

### 17.1 Configuration file

- One file: `config/config.yaml` in the voice client. You can edit it by hand.
- The bot reads it only at start. It does not watch the file for changes.
- The bot writes it only from the menus (section 16). It keeps the comments (`ruamel.yaml`).
- The file holds no secrets. It holds the names of vault entries.
- The committed file holds the real Discord IDs.

Example:

```yaml
discord:
  guild_id: 000000000000000000
  voice_channel_id: 000000000000000000
  text_channel_id: 000000000000000000    # typed commands and replies (12.5)
  log_channel_id: 000000000000000000
  command_channel_id: 000000000000000000
  allowed_user_ids: ["000000000000000000"]   # "*" accepts all users
  typed_mode: text             # the mode of typed commands: text or voice (12.5)

server:
  url: https://127.0.0.1:38443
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
  enabled: false               # off on zotac1 (section 10)
  model: qwen25_0_5b           # a name in "models"
  max_tokens: 640
  temperature: 0.0             # 0.0-0.2
  context_tokens: 2048         # context window of the model
  context_turns: 3             # recent turns in the repair prompt

feedback:
  voices:                      # names in "models"
    en: piper_en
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

### 17.2 Model downloader

The downloader is a component of the voice client (`downloader`).

- Each model has one or more files. Each file has a URL. An optional `sha256` checks the file.
- The downloader saves files in `.local_assets/models/` of the voice client (gitignored).
- At start, the downloader checks each model that the configuration uses. In `single` mode it gets the models of both languages.
- A complete file is not downloaded again. The log shows that the file is present.
- A missing or incomplete file is downloaded. The download goes to a `.part` file. When it is complete, the downloader renames it.
- The log shows the progress of each download.
- A file is complete when its size is equal to the size from the server.
- If the configuration gives a `sha256`, the hash must also be correct.

# Part C — Credentials, process control and Claude server

## 18. Credentials (both parts)

- The only source of secrets is the vault of this repository (`shared/tools/auth`).
- The vault holds only secrets. IDs and other values that are not secret are in the configuration files.
- Each part reads the vault through `credstore.get_credential(entry, vault_home=...)`.
- Each part sets `credentials.vault_home` in its own configuration. The two locations can differ. Each part opens its vault at start, before it needs a secret.
- Tests use an in-memory fake provider.
- Each machine that runs a part has its own clone key, from `enrol` (`vault-home/clone.<name>.key`). Its key passphrase is in the OS keyring, or the key file is plain. Only the account that runs the part can read it. See [clone-keys.md](../../../shared/tools/auth/docs/clone-keys.md).

Vault entries:

| Entry | Secrets | Used by |
| --- | --- | --- |
| `Discord bot voice_code 01` | `token` | Voice client |
| `Voice Code server API 01` | `username`, `password` | Voice client and Claude server |
| `Claude Code voice_code 01` | `token` (from `claude setup-token`) | Claude server |
| `Voice Code server TLS 01` | `private_key` (PEM text) | Claude server |
| The entry that `claude.git_credentials` names | `token` (GitHub) | Claude server |

## 19. Process control (both parts)

### 19.1 Launchers

Each part has `run.bat` (zotac1) and `run.sh` (CI and Linux). Each launcher does this in a loop:

1. Get the latest `main` of its clone: `git pull --ff-only`, then update the submodules.
2. If the pull fails, write the error to the local log file. Continue with the current code.
3. Create or update the virtual environment of the part with the pinned requirements.
4. Start the part.
5. When the part stops, read its exit code:
   - `0`: stop. The launcher ends.
   - `3`: restart requested. Go to step 1 at once.
   - Other: crash. Wait 10 seconds. Go to step 1.

- The launcher uses Python 3.12 or later: the `py` launcher, else `python` on the `PATH`.
- The launcher shows its steps and the commit of the code on the console and in the launcher log. The output of git and pip goes only to the launcher log.
- On Windows, the loop runs from a copy of `run.bat` in `.local_assets\launcher\`. Thus a pull can change `run.bat` while the loop runs. A change of `run.bat` applies at the next manual start.
- The launcher of the voice client also installs Pycord (section 6) and the Celeron wheels (section 22).
- Other verbs of the voice client launcher: `cli` (section 12.6), `test` (section 12.7) and `native` (section 22).

No script changes a dependency version. The owner changes a pin by hand.

### 19.2 Restarts

- Restart bot (command 5) and Restart server (command 6) are full process restarts with exit code 3.
- A restart loads the latest code, the configuration and the secrets again.
- A push to `main` does not restart a part. You restart it by hand.
- The bot connects to the server again after a server restart (section 12.4).

### 19.3 Start at boot

- Windows Task Scheduler starts both launchers at boot, also when nobody logs in.
- One script installs the two tasks. Another script removes them. You run them by hand.
- The install script shows the tasks before it registers them.
- The scripts are in the project `common`.

## 20. Claude server

### 20.1 Library

- Use the Claude Agent SDK for Python (`claude-agent-sdk`) and its `ClaudeSDKClient`.
- Pin the SDK to version 0.2.159. Its Windows wheel (`win_amd64`) bundles the Claude Code program as a native binary.
- The SDK starts the Claude Code program as a child process.

### 20.2 One persistent session

- The server keeps one `ClaudeSDKClient` open. All commands go to this session.
- The server runs one command at a time. It accepts a new command only in the state `idle`.
- Each time Claude reports the session ID, the server saves it in a state file in `.local_assets/state/`.
- At start, the server reads the saved ID and resumes that session (`resume`).
- If resume fails, the server starts a new session and saves the new ID. It sends a `notice` event and logs a WARNING.

### 20.3 Working repository

- `claude.repo_path` sets the repository that Claude works on (`cwd`). It can be any repository, but not the clone of the server or of the bot.
- The SDK loads the settings and rules (CLAUDE.md and others) of the working repository.
- The working repository needs a rule for replies in voice mode, for example the shared rule `voice-mode`.
- To push, git uses a credential helper in the working repository. The helper reads a GitHub token from the vault.
- `claude.git_credentials` names the vault entry. The helper logs the entry name, never the value.

### 20.4 Permissions

- Permission mode: `auto`. A classifier reviews the actions of Claude.
- When an action needs a permission prompt, the SDK calls `can_use_tool`. The server always answers "allow".
- The server logs each approved action (`claude_session`, INFO). Example: `Approved: Bash git push --force`.
- Clients never see permission prompts.
- The tool `AskUserQuestion` is off for the session (SDK option `disallowed_tools`). Claude asks its questions in the reply text. You answer with the next command.

### 20.5 Authentication to Claude

- The token comes from the vault: a long-lived token from `claude setup-token`.
- The server gives it to Claude only, as `CLAUDE_CODE_OAUTH_TOKEN` in the SDK `env` option.
- An authentication failure makes a `notice` event: "Claude login expired".

### 20.6 Status

- Set `include_partial_messages`. The server reads the stream events and tool-use blocks.
- The status text is a few words about the current activity. Example: "editing config.yaml".
- If a tool runs, the status names the tool action. Else it is a short cut of the current thinking text.
- The server sends a `status` event each time the status text changes.

### 20.7 Language of replies

- When a reply is complete, the server detects the language of the reply text with `lingua-language-detector`. The detector knows only the languages in `language.supported`.
- If the confidence is equal to or more than `language.threshold` (default 0.70), the server uses the detected language.
- Else the server keeps the current language.
- The current language is session state. At session start it is `language.default`.

### 20.8 Mode of a command

- Each command carries its mode: `voice` or `text`. The client that sends the command sets it.
- A command without a mode is a `text` command.
- For Claude Code, the server puts the line `claude.voice_mode_prefix` before the text of each voice command. A slash command gets no prefix (20.13).

### 20.9 HTTPS API

All endpoints need basic authentication.

| Method and path | Effect |
| --- | --- |
| `POST /commands` | Body: `{"id": "<uuid>", "text": "...", "mode": "voice"}`. `mode` is `voice` or `text`; without it, `text`. Starts a command. The ID of the last command returns the earlier answer and runs nothing. In a state other than `idle`: `409`. |
| `GET /events` | SSE stream. Only live events, and at the start of each connection the current state and the last recent reply (12.4). |
| `GET /status` | Server uptime, git commit, session state and ID, current command, current reply language. |
| `POST /session/start` | Opens the Claude session (resume). |
| `POST /session/stop` | Closes the Claude session. |
| `POST /session/restart` | Stop, then start. |
| `POST /server/restart` | The server ends with exit code 3. |
| `GET /config` | All server configuration values. Secrets are not in the configuration. |
| `GET /config/<key>` | One value. |
| `PUT /config/<key>` | Body: `{"value": ...}`. Applies the value at once and saves it to the configuration file. A value that needs a restart: the answer says "applies at restart". |

All operations except `GET /events` are stateless REST requests.

State of the server:

- the Claude session and the current reply language;
- the last `reply`, the time when it was ready, and a flag that tells if it was sent;
- the ID of the last command.

`server.reply_replay_s` (default 600) sets how long the last reply stays available for a client that connects again. The server keeps no other events.

Events in the stream. Each event has a type and a JSON body. Section 20.10 gives the schema of each message.

| Event | Body |
| --- | --- |
| `state` | `{"state": "idle"}`: `idle`, `working` or `stopped`. |
| `status` | `{"kind": "activity", "text": "..."}`. The kind is `activity` or `error`. |
| `reply` | `{"command_id": "...", "message": "...", "language": "pl"}`. |
| `notice` | `{"kind": "command_failed", "command_id": "...", "text": "..."}`. The kind is `lifecycle`, `command_failed` or `command_dropped`. |

### 20.10 Message schemas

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
| `StateEvent`, `StatusEvent`, `ReplyEvent`, `NoticeEvent`, `LogEvent` | server → client | SSE `GET /events`: the SSE field `event` holds the type (`state`, `status`, `reply`, `notice`, `log`), the field `data` holds the JSON body. SSE events have no `id`. |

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
| `command_failed` | A command ended with an error result (section 20.12). `text` holds the error text of Claude Code. |
| `command_dropped` | The silence check restarts the server. The open command is dropped (section 20.11). |

### 20.11 Server watchdog

| Item | Failure | Action |
| --- | --- | --- |
| Claude session | Process ends | Resume after 1, 5, then 30 seconds. After 3 failures in 10 minutes: stop the retries, log ERROR, send a `notice`. |
| Claude command | A command is open (sent, and no result yet), and no SDK event comes for `claude.silence_restart_s` (default 3600) | 1. Send a `notice`, kind `command_dropped`, to the client. 2. Write an ERROR line to the log. 3. End the server with exit code 3. The launcher starts it again, and the server resumes the saved session. The dropped command is not sent again. |

There is no time limit for a command. A long command that sends events (tool use, text, retries) runs until it ends. When a result comes, the command is closed and the silence check stops until the next command.

### 20.12 How a command ends

| Condition | How the server sees it | Server action |
| --- | --- | --- |
| Normal end | `ResultMessage`, subtype `success` | `reply` event |
| Usage limit (session, weekly, model) or spend limit | The run ends with an error result, for example "You've hit your session limit · resets 3:45pm". No wait, no retry. | `notice`, kind `command_failed`, with the text |
| Authentication failure, low credit, context too long, failed compaction | Error result | `notice`, kind `command_failed` |
| API errors (5xx, 529, timeouts) | Retries with back-off, up to 10. Each retry sends a `system` event `api_retry`. Then an error result. | Status while retrying; then `notice`, kind `command_failed` |
| Connection lost during a response | Up to 3 automatic continuations, then an incomplete result | `reply` or `notice`, kind `command_failed` |
| Interrupt (Stop Claude) | Result with `terminal_reason` `aborted_streaming` or `aborted_tools` | `notice`, kind `lifecycle` |
| Claude Code process ends | `ProcessError` or `ResultError`, the message stream ends | Watchdog: resume the session |
| Clarifying question of Claude | The tool `AskUserQuestion` is off (20.4). Claude asks in the reply text. | `reply` event |

### 20.13 Slash commands

- A slash command is `/name args` or `/claude name args` at the start of the text. The name has letters, digits, `_`, `-`, `:` or `.`, and no second `/`. Example: `/home/x is broken` is a normal prompt.
- The prefix `/claude` prevents a collision with the Discord command picker. The server removes it: `/claude model opus` is `/model opus`.
- The server sends the slash command to Claude Code without the voice-mode prefix, in each mode. Claude Code reads a slash command only at the start of the prompt.
- The server keeps the names and aliases of the slash commands of the session. It reads them from the SDK (`get_server_info`) at each session start. The `init` and `commands_changed` system events update them.
- If the name is not in this list, the server does not send the command. The reply is "Unknown command /name". Commands such as `/status`, `/resume`, `/permissions`, `/memory`, `/rewind`, `/login` and `/help` are not available in the SDK.
- If the list is not available, the server sends each slash command to Claude Code.
- The reply is the output of the command, in English. If the command gives no output, the reply is "Done.".
- `/model <name>` and `/effort <level>`: when Claude Code confirms the change ("Set model to ...", "Set effort level to ..."), the server writes the value into `claude.model` or `claude.effort`. The next session uses it.
- After `/clear`, the server saves the new session ID as for each session (20.2).
- The server logs each slash command at INFO.

## 21. Server configuration

One file, `config/config.yaml` in the Claude server. Edit it by hand, or use the server configuration menu (16.6). Changes by hand take effect after Restart server. Example:

```yaml
listen:
  host: 0.0.0.0              # all network interfaces
  port: 38443
  cert_file: ../common/tls/server.crt

server:
  reply_replay_s: 600

claude:
  repo_path: "C:/Users/Ignacy/repos/target-repository"
  git_credentials: {entry: "GitHub npstash/all 01", key: token}   # an example
  permission_mode: auto
  model: opus                # an alias or a full model ID; /model <name> changes it (20.13)
  effort: medium             # low, medium, high, xhigh or max; /effort <level> changes it (20.13)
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
  levels:                      # the lines sent to the clients (14.3); the log file gets all levels
    api: ERROR
    claude_session: ERROR
    watchdog: ERROR

credentials:
  vault_home: ../../../vault-home
  secrets:
    api_user: {entry: "Voice Code server API 01", key: username}
    api_password: {entry: "Voice Code server API 01", key: password}
    claude_code_token: {entry: "Claude Code voice_code 01", key: token}
    tls_private_key: {entry: "Voice Code server TLS 01", key: private_key}
```

# Part D — Dependencies, resources, implementation

## 22. Dependencies

Install everything with pip. The SDK wheel bundles Claude Code (section 20.1).

| Package | Part | Use | Windows x64 wheel |
| --- | --- | --- | --- |
| `py-cord` (PR #3159 archive) | Client | Discord, voice | Pure Python. Needs `davey` and `PyNaCl`. |
| `davey` | Client | DAVE encryption | Yes |
| `webrtcvad-wheels` | Client | Voice activity detection | Yes |
| `soxr`, `numpy` | Client | Resampling | Yes. numpy needs Python 3.12 or later. |
| `pywhispercpp` | Client | Whisper | Yes, but it stops on the N4100 (no AVX). Use the Celeron wheel. |
| `llama-cpp-python` | Client | Repair | Not on PyPI. A CPU wheel index has one. It can stop on the N4100 (no AVX). Use the Celeron wheel. |
| `piper-tts` | Client | Speech | Yes (with `onnxruntime`) |
| `aiohttp` | Both | HTTPS client and server, SSE | Yes |
| `lingua-language-detector` | Server | Language of replies | Yes |
| `claude-agent-sdk` | Server | Claude Code | Yes, pinned to 0.2.159 (section 20.1) |
| `ruamel.yaml` | Both | Configuration | Yes |
| `cryptography` | Both | Vault (`credstore`), certificate tool | Yes |
| `jsonschema` | Both | Check of the messages (section 20.10) | Yes |
| `truststore` | Both | Certificate check of the OS for public services (section 12.1) | Yes |
| `pytest` | Both | Tests | Yes |

On the N4100, the prebuilt wheels of `pywhispercpp` and `llama-cpp-python` stop with an illegal instruction.

- `run.bat native` of the voice client builds both for SSE 4.2 only. This needs the Microsoft C++ Build Tools.
- The wheels are committed in `projects/voice_code/deployment/celeron/`.
- At each start, the launcher of the voice client installs the wheels of that folder that agree with its Python version and with the pins.
- After a change of a pin or of the Python version, build the wheels again. See `INSTALL.md`, section 4.

## 23. Memory

Estimates:

| Item | Memory |
| --- | --- |
| Windows, Defender, services | about 1.8–2.0 GB |
| Voice client (Python, Pycord) | about 0.15 GB |
| Claude server (Python, aiohttp) | about 0.05–0.1 GB |
| Claude Code process (always open) | about 0.3 GB |
| Whisper tiny (only during transcription) | about 0.3–0.5 GB |
| Repair model (only during repair) | about 0.5–0.6 GB |

- The peak is during repair.
- If memory is too small, first set `repair.enabled: false`.

Measured on zotac1 on 2026-10-07:

| Item | Value |
| --- | --- |
| Free memory, with the Claude desktop app open and the bot stopped | 725 MB of 3.9 GB |
| Claude desktop app | about 0.6 GB |
| TeamViewer | about 0.2 GB |
| Defender (`MsMpEng.exe`), real-time protection off | 114 MB |
| Claude Code process | 65 MB in RAM, 290 MB private |
| Transcription of an utterance with 1 s of speech | 15 s, from the end of the utterance to the text |
| Repair of that text | 64 s |

- Repair is off on zotac1 (section 10).
- `projects/voice_code/deployment/` holds the OS changes that free memory, and how to undo them.

## 24. Implementation order

1. Projects `common`, `claude_code_server` and `discord_voice_code`: `README.md`, launchers, pytest files, requirements, configuration.
2. Tests on zotac1:
   - DAVE voice receive and playback, and the packet behaviour.
   - The model libraries on the N4100.
   - The memory and the time of each stage.
3. Project `common`: configuration loader and writer, vault provider, logging, certificate tool.
4. Claude server: session, permissions, watchdog, HTTPS API, SSE with replay. Test it without the bot.
5. Voice client: server layer (commands, event stream, reconnect) and the command-line mode, with CI tests against a fake server (12.7).
6. Voice client: model downloader.
7. Voice client: transcription and guard.
8. Voice client: repair and its prompt.
9. Voice client: segmenter (packet gap and speech pause).
10. Voice client: speech output, sounds and status cues.
11. Voice client: command channel, menus and typed commands (12.5).
12. Bring-up on zotac1, including the scripts for the scheduled tasks (section 19.3).

Status on 2026-10-07:

- Steps 1 and 3 to 11 are done. The tests of all projects pass.
- Step 2: DAVE voice receive and playback work. The model libraries work with the Celeron wheels. Section 23 gives the times.
- Step 12 is in progress. Both parts run on zotac1 from their launchers. The scheduled tasks are not installed yet.
