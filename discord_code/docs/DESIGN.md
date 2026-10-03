# Discord Code — design

Status: draft for review. Do not implement items marked **OPEN**.

Sources:

- The original design: `discord-code/DESIGN.md` on Google Drive, 2 October 2026.
- The prototype: `discord-code/prototype/` on Google Drive. It fills gaps only.
- The decisions of 2 and 3 October 2026, in text and in voice.

Where this file and the original design differ, this file applies.

## 1. Purpose

Speak to Claude Code while you drive. Hear the result.

- You speak into a Discord voice channel from the Discord app on your phone.
- A bot on the mini PC transcribes the speech, repairs the text and gives it to Claude Code.
- Claude Code works on a git repository on the mini PC.
- The bot speaks the result back into the voice channel.

The conversation with Claude is voice only. Text is only for maintenance, when you do not drive.

All parts are free and run on the mini PC. Claude Code and Discord are the only remote services.

## 2. Target machine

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

- Memory is tight. See section 18.
- The CPU has no AVX. Prebuilt model libraries can fail on it, and models run slower. See sections 17 and 18.
- Windows 10 21H2 gets no security updates. The vault key is on this disk (section 15). See OPEN item O8.

## 3. Discord layout

One Discord server. The bot uses four IDs from the configuration:

| Item | Use |
| --- | --- |
| Voice channel | The conversation with Claude. Voice only, in and out. |
| Log channel | Text. The bot writes all log lines here. |
| Command channel | Text. You control the bot with numbered commands. |
| Server (guild) | The server that holds the three channels. |

The bot writes no text outside the log channel and the command channel.

`discord.allowed_user_ids` is a list of user IDs. The bot accepts speech and commands only from these users. The value `"*"` accepts all users.

## 4. Pipeline

1. You speak in the voice channel. The Discord app uses voice activity mode. Push-to-talk is not used.
2. The bot receives your audio. It converts 48 kHz stereo to 16 kHz mono with soxr (section 5).
3. The segmenter finds the end of the utterance (section 6).
4. Whisper transcribes the utterance (section 7).
5. The guard checks the raw transcription, if the guard is enabled (section 8).
6. The repair model repairs the text, if repair is enabled (section 9).
7. The bot sends the text to the persistent Claude Code session (section 10).
8. While Claude works, the bot speaks short status cues (section 11).
9. The bot speaks the final reply of Claude (section 11).

The bot does nothing with the content of the conversation. It does not phrase questions or control the dialogue. Rules for the style of the conversation are in the repository that Claude works on.

Only one heavy model is in memory at a time. The order is: load Whisper, transcribe, unload Whisper; load the repair model, repair, unload it.

## 5. Voice capture

- Library: Pycord (`py-cord`). Pin it to the commit of pull request #3159. That commit adds DAVE voice receive.
- Install Pycord from a GitHub archive URL, not from a git URL. Then pip needs no git.
- Discord encrypts voice end to end (DAVE) since 2 March 2026. The bot is a member of the call, so it gets the keys.
- Released Pycord cannot decrypt received voice. If PR #3159 fails on Windows, stop and ask (OPEN item O9).
- Convert each audio chunk to mono: use the average of L and R.
- Then resample it from 48 kHz to 16 kHz with soxr.
- Keep one segmenter for each allowed speaker.

## 6. Segmentation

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

## 7. Transcription

- Engine: whisper.cpp through the Python binding `pywhispercpp`.
- Model: a whisper.cpp model file from the downloader (section 14). The default is `ggml-tiny.en-q5_1.bin`.
- Give Whisper a numpy float32 array, not a Python list.
- Load the model before use. Unload it after use.

## 8. Guard

The guard is optional. It detects input that the network cut short.

- Configuration: `guard.enabled` (true or false) and `guard.phrase` (for example `do it`).
- The bot checks the **raw** Whisper text, before repair.
- The text must end with the exact guard phrase. There is no tolerance.
- Guard phrase present: the bot removes the phrase. Then the text goes to repair, or to Claude if repair is off. Claude never gets the guard phrase.
- Guard phrase absent: the bot discards the input. It speaks a short phrase that tells you the input was incomplete. Then it listens again.
- Each discarded input makes a log line with the raw text (component `transcription`, level INFO).

## 9. Repair

Repair is optional: `repair.enabled`. To change it, edit the configuration and restart the bot.

- Engine: llama.cpp through the Python binding `llama-cpp-python`.
- Model: Qwen2.5-1.5B-Instruct, 4-bit GGUF, from the downloader. About 1–1.3 GB in memory.
- The prompt asks for one cleaned instruction on one line. It fixes misheard technical and git words. It must never add intent. Empty or unusable input gives empty output.
- Temperature: 0.0–0.2.
- Load the model only after Whisper is unloaded. Unload it after use.
- When repair changes the text, the bot logs the text before and after it (`repair`, INFO).
- When repair is off, the bot sends the raw text (after the guard) to Claude. The repair model is not loaded.
- Empty repair output: the bot speaks "I did not get a command" and listens again.

## 10. Claude Code session

### 10.1 Library

- Use the Claude Agent SDK for Python (`claude-agent-sdk`) and its `ClaudeSDKClient`.
- The SDK starts the Claude Code program as a child process. No Node.js is necessary: the program is a native binary.
- The Windows wheel bundles the Claude Code program. The latest SDK releases (0.2.160 and later) have no Windows wheel. See OPEN item O5.

### 10.2 One persistent session

- The bot keeps one `ClaudeSDKClient` open. All voice commands go to this session.
- The bot sends the next command only after Claude finishes the previous command (a `ResultMessage`).
- Each time Claude reports the session ID, the bot saves it in `.local_assets/state/claude_session.json`.
- At start, the bot reads the saved ID and resumes that session (`resume`).
- If resume fails, the bot starts a new session and saves the new ID. It speaks "New Claude session. Earlier context is lost." It writes a WARNING log line.
- There is no one-shot runner and no second runner.

### 10.3 Working repository

- `claude.repo_path` sets the repository that Claude works on (`cwd`). It can be any repository.
- The bot runs from its own clone. Claude does not work in the clone of the bot.
- Claude can change the code of the bot in a different clone and push it to `main`. The bot gets the change at the next restart (section 16).
- Claude loads the rules (CLAUDE.md and others) of the working repository. Do not use bare mode.

### 10.4 Permissions

- Permission mode: `auto`. A classifier reviews the actions of Claude.
- When an action needs a permission prompt, the SDK calls `can_use_tool`. The bot always answers "allow".
- The bot writes each approved action to the log (component `claude_runner`, level INFO). Example: `Approved: Bash git push --force`.
- There is no allowlist and no denylist. There is no confirmation word.

### 10.5 Authentication

- The token comes from the vault (section 15): a long-lived token from `claude setup-token`.
- The bot gives it to Claude only, as `CLAUDE_CODE_OAUTH_TOKEN` in the SDK `env` option.
- An authentication failure makes the bot speak "Claude login expired".

### 10.6 Progress source

- Set `include_partial_messages`. The bot reads the stream events and tool-use blocks.
- The current activity is the current tool use as a short phrase, for example "editing config.yaml".
- If no tool runs, the activity is a short cut of the current thinking text.

## 11. Spoken output

### 11.1 Speech engine

- Piper through the Python package `piper-tts`. A Piper voice (two files) comes from the downloader.
- Piper output goes through soxr to 48 kHz stereo PCM. The bot plays it as raw PCM. No ffmpeg is necessary.
- Spoken output is mandatory. It is the only live output of the conversation.

### 11.2 Listening states

The bot is always in one of these states:

| State | Meaning |
| --- | --- |
| Listening | The bot records your speech. |
| Working | The bot transcribes, repairs, or waits for Claude. |
| Speaking | The bot speaks the reply. |

The bot records speech only in the Listening state.

### 11.3 Sounds

- Sound 1: the bot starts to listen.
- Sound 2: the bot ends the utterance and starts to work on it.
- The two sounds are different. The bot makes them in code. No sound files are necessary.

### 11.4 Status cues while Claude works

- Every `feedback.narration_interval_s` seconds (default 15), the bot speaks a few words of the current activity.
- The bot speaks the activity at that moment. There is no queue. Older activities are not spoken.
- If you speak while Claude works, the bot speaks the status at once. It does not play sound 1.
- This on-demand cue comes at most once in `feedback.status_cooldown_s` seconds (default 10).
- Each status cue, automatic or on demand, resets the automatic timer. The next automatic cue comes a full interval later.
- The bot always speaks the final reply. A status cue is short, so the reply waits for it to end.
- Long replies: see OPEN item O2.

### 11.5 Other spoken messages

The bot speaks a short message for each failure that you must know about. Examples: incomplete input (guard), no usable command, command timeout, Claude stopped, new session, Claude login expired.

## 12. Logs and the log channel

### 12.1 Log lines

Each line has the time, the level, the component and the message.

Levels: `ERROR`, `WARNING`, `INFO`, `DEBUG`.

Components, each with its own level:

| Component | Examples of log lines |
| --- | --- |
| `watchdog` | Restarts, reconnects. At DEBUG: a periodic health line. |
| `voice_capture` | Voice connection, speakers, packets. |
| `segmenter` | Start and end of utterances, discarded noise. |
| `transcription` | Raw text (INFO). Inputs that the guard discarded (INFO). |
| `repair` | Text before and after a change (INFO). |
| `claude_runner` | Session start and resume, commands, replies (INFO), approved actions (INFO). |
| `feedback` | Spoken messages, status cues. |
| `downloader` | Download progress and checks. |

- At level INFO, the logs hold the full conversation: your transcribed text and the replies of Claude.
- The default level of all components is INFO.
- At DEBUG, the watchdog writes a health line every `watchdog.heartbeat_s` seconds.
- The health line shows the Claude state, the voice connection, the bot state and free memory.

### 12.2 Destinations

- The log channel. The bot groups lines into messages of up to 2000 characters. It sends a message at most every 2 seconds.
- A local log file in `.local_assets/logs/`. This file also holds lines from before the Discord connection, for example a failure at start.

## 13. Command channel

### 13.1 Rules

- Only allowed users can give commands.
- At the end of each output, the bot shows the list of available commands with numbers.
- You select a command with its number.
- The output shows no status at the top, because an old message gives wrong status. Use the Status command.
- The bot always runs. Start, Stop and Restart Claude act only on the Claude session.

### 13.2 Main menu

| No. | Command | Effect |
| --- | --- | --- |
| 1 | Status | Shows the current status now. See 13.3. |
| 2 | Start Claude | Opens the Claude session (resume). |
| 3 | Stop Claude | Closes the Claude session. Voice commands get the spoken message "Claude is stopped". |
| 4 | Restart Claude | Stop Claude, then Start Claude. |
| 5 | Restart bot | Full process restart. The launcher gets the latest `main` first (section 16). |
| 6 | Log levels | Opens the log level menu (13.4). |
| 7 | Edit configuration | Opens the configuration menu (13.5). |

### 13.3 Status

The Status command shows:

- bot uptime and git commit,
- Claude session state and ID,
- voice connection and bot state (Listening, Working, Speaking),
- free memory, model files and current log levels.

### 13.4 Log level menu

- The menu shows each component with a number, and one entry for all components.
- Send `<number> <level>`, for example `1 debug`.
- The bot writes the new level to the configuration file.
- When the change takes effect: see OPEN item O3.

### 13.5 Configuration menu

- The menu shows each configuration parameter with a number and its current value.
- Send `<number> <new value>`, for example `10 debug`.
- For a list, send the items separated by commas.
- The bot checks the type of the value. It writes the configuration file and keeps your comments.
- The change takes effect after Restart bot.
- `0` goes back to the main menu.
- The configuration holds no secrets, so the menu shows no secrets.

## 14. Configuration file and model downloader

### 14.1 Configuration file

- One file: `config/config.yaml` in the project. You can edit it by hand.
- The bot reads it only at start. It does not watch the file for changes.
- The bot writes it only from the menus (section 13). It keeps the comments (`ruamel.yaml`).
- The file holds no secrets. It holds the names of vault entries.

Example:

```yaml
discord:
  guild_id: 000000000000000000
  voice_channel_id: 000000000000000000
  log_channel_id: 000000000000000000
  command_channel_id: 000000000000000000
  allowed_user_ids: ["000000000000000000"]   # "*" accepts all users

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

claude:
  repo_path: "C:/Users/Ignacy/repos/target-repository"
  permission_mode: auto
  command_timeout_s: 180       # OPEN item O7
  interrupt_grace_s: 15

feedback:
  voice: piper_amy
  narration_interval_s: 15
  status_cooldown_s: 10

watchdog:
  heartbeat_s: 60
  claude_restart_backoff_s: [1, 5, 30]
  claude_max_restarts: 3       # in 10 minutes
  voice_rejoin_s: 10

logging:
  levels:
    watchdog: INFO
    voice_capture: INFO
    segmenter: INFO
    transcription: INFO
    repair: INFO
    claude_runner: INFO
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
  vault_home: ../../vault-home
  secrets:
    discord_bot_token: {entry: "Discord bot discord_code 01", key: token}
    claude_code_token: {entry: "Claude Code discord_code 01", key: token}
```

Check the model URLs before the first download.

### 14.2 Model downloader

The downloader is a component with its own log level (`downloader`).

- Each model has one or more files. Each file has a URL. An optional `sha256` checks the file.
- The downloader saves files in `.local_assets/models/` of the project. This folder is ignored by git. The deliverables-only rule applies, so model files are never committed.
- At start, the downloader checks each model that the configuration uses.
- A complete file is not downloaded again. The log shows that the file is present.
- A missing or incomplete file is downloaded. The download goes to a `.part` file. When it is complete, the downloader renames it.
- The log shows the progress of each download.
- A file is complete when its size is equal to the size from the server.
- If the configuration gives a `sha256`, the hash must also be correct.

## 15. Credentials

- The only source of secrets is the vault of this repository (`shared/tools/auth`, `vault-home/`).
- `VaultCredentialProvider` calls `credstore.get_credential(entry, vault_home=...)`. It maps each logical name to a vault entry and a secret name (section 14.1).
- There is no environment-variable fallback. Tests use an in-memory fake provider.
- The decrypted key `vault-home/master.key` is on the disk of zotac1. You put it there once. Only your account can read it.
- Risk: a person with the disk gets all secrets. Mitigation: disk encryption. See OPEN item O8.
- Vault entries:
  - `Discord bot discord_code 01`, secret `token`: the Discord bot token.
  - `Claude Code discord_code 01`, secret `token`: the token from `claude setup-token`.
- Push credentials for the working repository: see OPEN item O4.

## 16. Process control

### 16.1 Launcher

`run.bat` (zotac1) and `run.sh` (CI and Linux) do the same work, in a loop:

1. Get the latest `main` of the bot clone: `git pull --ff-only`, then update the submodules.
2. If the pull fails, write the error to the local log file. Continue with the current code.
3. Create or update the virtual environment of the project.
4. Start the bot.
5. When the bot stops, read its exit code:
   - `0`: stop. The launcher ends.
   - `3`: restart requested. Go to step 1 at once.
   - Other: crash. Wait 10 seconds. Go to step 1.

`main` is stable: each change goes through a pull request or CI. There is no protection against a bad commit on `main` that crashes the bot at start. The local log file shows the cause.

### 16.2 Restart bot

- Restart bot (command 5) is a full process restart. The bot ends with exit code 3.
- This loads the latest code, the configuration and the secrets again.
- A push to `main` does not restart the bot. You restart it by hand.

### 16.3 Watchdog

The watchdog is a component in the bot. It supervises three things:

| Item | Failure | Action |
| --- | --- | --- |
| Claude session | Process ends | Resume the session after 1, 5, then 30 seconds. After 3 failures in 10 minutes: stop the retries, log ERROR, speak a message. |
| Claude command | No result after `claude.command_timeout_s` | Interrupt (`interrupt()`). After `claude.interrupt_grace_s`: end the process tree and resume. Speak "That command timed out". |
| Voice connection | Bot disconnected | Join again every `watchdog.voice_rejoin_s` seconds. Log each try. |

Windows has no SIGINT or SIGTERM. Use the SDK interrupt, then end the process tree.

### 16.4 Start at boot

The launcher must start at boot, without a login. See OPEN item O1.

## 17. Dependencies

Install everything with pip. The only external program is Claude Code, and the SDK can bundle it (section 10.1).

| Package | Use | Windows x64 wheel |
| --- | --- | --- |
| `py-cord` (PR #3159 archive) | Discord, voice | Pure Python. Needs `davey` and `PyNaCl`. |
| `davey` | DAVE encryption | Yes |
| `webrtcvad-wheels` | Voice activity detection | Yes |
| `soxr`, `numpy` | Resampling | Yes. numpy needs Python 3.12 or later. |
| `pywhispercpp` | Whisper | Yes. It can fail on a CPU without AVX. |
| `llama-cpp-python` | Repair | Not on PyPI. A CPU wheel index has one. It can fail on a CPU without AVX. |
| `piper-tts` | Speech | Yes (with `onnxruntime`) |
| `claude-agent-sdk` | Claude Code | Versions 0.2.154–0.2.159 only. See O5. |
| `ruamel.yaml` | Configuration | Yes |
| `cryptography` | Vault (`credstore`) | Yes |
| `pytest` | Tests | Yes |

Not used: Node.js, npm, ffmpeg, Ollama, whisper-cli, Remote Control.

If a model library fails on the N4100, build it from source on zotac1. That needs the Microsoft C++ Build Tools. See `INSTALL.md`.

## 18. Memory and CPU

Estimates. Measure each on zotac1 in implementation step 2.

| Item | Memory |
| --- | --- |
| Windows, Defender, services | about 1.8–2.0 GB |
| Claude desktop app (if open) | about 0.6 GB |
| Bot (Python, Pycord) | about 0.15 GB |
| Claude Code process (always open) | about 0.3 GB |
| Whisper tiny (only during transcription) | about 0.3–0.5 GB |
| Repair model (only during repair) | about 1.0–1.3 GB |

- The peak is during repair. Without the desktop app, the headroom is small. With the desktop app open, Windows will page to disk.
- Do not keep the Claude desktop app open on zotac1 in normal use.
- If memory is too small, first set `repair.enabled: false`.
- A RAM upgrade solves this. zotac1 takes DDR4-2400 SO-DIMM, up to 8 GB. DDR5 modules (for example from a Razer Blade 18, 2024) do not fit.
- No AVX makes Whisper and the repair model slow. Measure the time for each stage.

## 19. Removed from the original design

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
| Replaceable end-of-utterance strategy | One fixed method (section 6). |
| systemd, Linux paths | The target is Windows. |

## 20. OPEN items

| ID | Item | Recommendation |
| --- | --- | --- |
| O1 | Start at boot: a Task Scheduler task at boot, or a Windows service with WinSW. | Task Scheduler. It is part of Windows and the launcher loop restarts the bot. |
| O2 | Long replies: speak all, or speak the first part only. | Speak all. A command in the voice channel to stop the reply can come later. |
| O3 | Log level menu: apply the change at once, or after Restart bot. | At once, and save it to the file. |
| O4 | Push credentials for the working repository of Claude. | A git credential helper in that repository that reads the vault. |
| O5 | Claude Agent SDK on Windows: pin 0.2.159 (bundled program), or install Claude Code with its installer. | Pin 0.2.159. Check for a newer Windows wheel at implementation time. |
| O6 | Default of `max_utterance_ms`. 8 seconds can cut a long command. | 30000 ms. |
| O7 | Default of `command_timeout_s`. 180 seconds can stop a long task. | 900 s. Status cues tell you that Claude works. |
| O8 | zotac1: Windows 10 21H2 has no security updates; no disk encryption. | Your decision. Upgrade Windows, and turn on BitLocker with a startup password. |
| O9 | If Pycord PR #3159 does not work on Windows. | Stop and decide again. |
| O10 | Smaller items from the prototype review: G1, G6, G10, G16, G18, G19, G21. | Decide later. |

## 21. Implementation order

1. Project folder: `README.md`, `run.bat`, `run.sh`, pytest files, requirements, `config/config.yaml`.
2. Tests on zotac1:
   - DAVE voice receive and playback, and the packet behaviour.
   - The model libraries on the N4100.
   - The memory and the time of each stage.
3. Configuration loader and writer, vault provider, logging (log channel and file).
4. Model downloader.
5. Claude session and the Claude part of the watchdog.
6. Transcription and guard, with a WAV test harness.
7. Repair and its prompt, with tests on noisy transcripts.
8. Segmenter (packet gap and speech pause).
9. Speech output, sounds and status cues.
10. Command channel and menus.
11. Pipeline and states.
12. Bring-up on zotac1, including start at boot (O1). Show the exact commands before you change Windows settings.
