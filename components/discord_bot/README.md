# discord_bot

The Discord bot: a component of the project [gustaw_voice_code](../../README.md). It uses the component [voice_client](../voice_client/README.md). For the design, see [DESIGN.md](../../sdd/DESIGN.md), sections 4 and 5.2. For the installation, see [INSTRUCTIONS.md](../../INSTRUCTIONS.md).

## Run

- Bot: the container of the deploy folder. `deploy.sh` of the deployment project of the host builds and starts it ([INSTRUCTIONS.md](../../INSTRUCTIONS.md), section 5). Docker starts it again after each end; Restart bot ends it with the exit code 3.
- Command-line mode: `run.sh cli`, in the container. Type one command on each line. The tool prints each server event as the event type and its JSON body.
- Tests on the target machine: `run.sh qas`, in the container (QAS-001, QAS-002, QAS-014, QAS-015). They are the tests of voice_client with the mark `target`, then the bot flow tests.
- Tests: `run.sh test`, in a venv. CI runs only the menus and the downloader.
- Tests of the bot flow: `run.sh qas` runs them in the image. `run.sh test -m voice` runs them only in a venv with Pycord and the audio requirements.

## Configuration

The default values of the sections `discord` and `watchdog` are in `config/config.yaml`. The process merges them with the default file of voice_client ([README](../voice_client/README.md)). One local file holds the local values of both. The bot needs these entries of `vaults/vault-gustaw_voice_code`: `Discord bot voice_code 01`, `Agent Broker API 01` and `Hugging Face nespambox@gmail.com`.

In the Discord Developer Portal, turn on the Message Content intent of the bot.

## Pycord

`src/gustaw_voice_code_discord_bot/install_pycord.py` installs Pycord from the archive of pull request 3159. The archive at this commit does not install correctly without help:

- It has no git data. The script gives the version.
- Its package list does not include three voice packages. The script adds them.

## Files

| File | Contents |
| --- | --- |
| `src/gustaw_voice_code_discord_bot/bot.py` | The bot: the front end of voice_client in Discord; the channels, the reactions, the voice presence, the end of an utterance, the watchdog. |
| `src/gustaw_voice_code_discord_bot/audio.py` | The Discord audio: 48 kHz stereo to 16 kHz mono, and mono PCM to 48 kHz stereo. |
| `src/gustaw_voice_code_discord_bot/settings.py`, `config/config.yaml` | The configuration keys of discord_bot and their default values. |
| `src/gustaw_voice_code_discord_bot/capture.py` | The audio sink and the audio source of Pycord. |
| `src/gustaw_voice_code_discord_bot/menus.py`, `logchannel.py` | The command channel and the log channel. |
| `src/gustaw_voice_code_discord_bot/__main__.py` | The start of the process. |
| `Dockerfile` | The image of gustaw_voice_code. |

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
