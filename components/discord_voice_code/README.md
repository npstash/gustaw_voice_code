# discord_voice_code

The voice client: the Discord bot, a component of the project [Voice Code](../../README.md). It does all audio work and sends the text to the Claude server. For the design, see [DESIGN.md](../../sdd/DESIGN.md), sections 4 and 5.2. For the installation, see [INSTRUCTIONS.md](../../INSTRUCTIONS.md).

## Run

- Bot: `run.bat` (Windows) or `run.sh`. The launcher gets the latest `main`, installs both requirement files and Pycord, and starts the bot in a loop. Exit code 0 stops the loop, 3 restarts at once, other codes restart after 10 seconds.
- Command-line mode: `run.bat cli` or `run.sh cli`. Type one command on each line. The tool prints each server event as the event type and its JSON body.
- Tests: `run.sh test` or `run.bat test`. CI runs only the server layer, the menus and the downloader.
- Tests of the voice logic: `run.sh test -m voice`. The bot flow tests also need the audio requirements in the venv.

## Configuration

Edit `config/config.yaml` ([DESIGN.md](../../sdd/DESIGN.md), section 8.5). Put the real Discord IDs into the section `discord`. The bot reads the file only at start.

The bot needs these vault entries: `Discord bot voice_code 01` and `Voice Code server API 01`.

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
| `src/discord_voice_code/guard.py`, `repair.py` | The guard phrase and the repair prompt. |
| `src/discord_voice_code/engines.py` | Whisper, the repair model and Piper. |
| `src/discord_voice_code/feedback.py`, `sounds.py` | Spoken output, status cues and sounds. |
| `src/discord_voice_code/menus.py`, `logchannel.py` | The command channel and the log channel. |
| `src/discord_voice_code/downloader.py`, `plan.py` | The model downloader and the model files of each language. |
| `tests/fake_server.py` | A fake server that follows the message schemas. |

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
