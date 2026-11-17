# discord_voice_code

The voice client: the Discord bot, a component of the project [Voice Code](../../README.md). It does all audio work and sends the text to the Claude server. For the design, see [DESIGN.md](../../sdd/DESIGN.md), sections 4 and 5.2. For the installation, see [INSTRUCTIONS.md](../../INSTRUCTIONS.md).

## Run

- Bot: `run.sh`, on the host. The launcher gets the latest commit of the current branch, builds the Docker image and runs the container in a loop ([DESIGN.md](../../sdd/DESIGN.md), section 7.4). Exit code 0 stops the loop, 3 restarts at once, other codes restart after 10 seconds.
- Command-line mode: `run.sh cli`, in the container. Type one command on each line. The tool prints each server event as the event type and its JSON body.
- Tests on the target machine: `run.sh qas`, in the container (QAS-001, QAS-002, QAS-014, QAS-015).
- Tests: `run.sh test`, in a venv. CI runs only the server layer, the menus and the downloader.
- Tests of the voice logic: `run.sh test -m voice`. The bot flow tests also need the audio requirements in the venv.

## Configuration

The default values are in `config/config.yaml`. Put the values of the machine into `.local_assets/config/local.yaml` ([DESIGN.md](../../sdd/DESIGN.md), section 8.4). The bot reads the files only at start.

The bot needs these entries of `vaults/vault-voice_code`: `Discord bot voice_code 01`, `Voice Code server API 01` and `Hugging Face nespambox@gmail.com`.

In the Discord Developer Portal, turn on the Message Content intent of the bot.

## Pycord

`src/discord_voice_code/install_pycord.py` installs Pycord from the archive of pull request 3159. The archive at this commit does not install correctly without help:

- It has no git data. The script gives the version.
- Its package list does not include three voice packages. The script adds them.

## Files

| File | Contents |
| --- | --- |
| `src/discord_voice_code/server_client.py` | The server layer: commands, event stream, reconnect. |
| `src/discord_voice_code/cli.py` | The command-line mode. |
| `src/discord_voice_code/bot.py` | The bot: states, pipeline, channels, watchdog. |
| `src/discord_voice_code/segmenter.py` | The end of an utterance. |
| `src/discord_voice_code/guard.py` | The guard phrase. |
| `src/discord_voice_code/engines.py` | Whisper (OpenVINO), Piper and Silero VAD. |
| `src/discord_voice_code/feedback.py`, `sounds.py` | Spoken output, status cues and sounds. |
| `src/discord_voice_code/menus.py`, `logchannel.py` | The command channel and the log channel. |
| `src/discord_voice_code/downloader.py`, `plan.py` | The model downloader and the model files of each language. |
| `tests/fake_server.py` | A fake server that follows the message schemas. |
| `tests/test_target.py`, `tests/fixtures/audio/` | The tests on the target machine and their samples. |
| `Dockerfile` | The image of the voice client. |

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
