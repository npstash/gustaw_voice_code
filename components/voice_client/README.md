# voice_client

The voice client: a component of the project [gustaw_voice_code](../../README.md). It has no Discord dependency. For the design, see [DESIGN.md](../../sdd/DESIGN.md), section 5.1.

The component discord_bot installs this component in its venv and in its image.

## Contents

| Item | Use |
| --- | --- |
| `src/gustaw_voice_code_voice_client/server_client.py` | The server layer: commands, event stream, reconnect. |
| `src/gustaw_voice_code_voice_client/cli.py` | The command-line mode. |
| `src/gustaw_voice_code_voice_client/segmenter.py` | The end of an utterance. |
| `src/gustaw_voice_code_voice_client/guard.py` | The guard phrase. |
| `src/gustaw_voice_code_voice_client/engines.py` | Whisper (OpenVINO), Piper and Silero VAD. |
| `src/gustaw_voice_code_voice_client/audio.py` | Downmix and resampling. |
| `src/gustaw_voice_code_voice_client/feedback.py`, `sounds.py` | Spoken output, status cues and sounds. |
| `src/gustaw_voice_code_voice_client/downloader.py`, `plan.py` | The model downloader and the model files of each language. |
| `src/gustaw_voice_code_voice_client/settings.py`, `config/config.yaml` | The configuration keys and their default values. |
| `src/gustaw_voice_code_voice_client/config.py` | Read the default and the local configuration values; write changes to the local file. Keep the comments. |
| `src/gustaw_voice_code_voice_client/vault.py` | Get secrets from the vault with the vault tool (`maya/tools/auth`). `FakeSecrets` for tests. |
| `src/gustaw_voice_code_voice_client/logs.py` | Log lines with time, level, component and message. One level for each component. |
| `src/gustaw_voice_code_voice_client/tls.py` | The TLS context for public services (Discord, Hugging Face), with the certificate check of the OS. |
| `src/gustaw_voice_code_voice_client/messages.py` | Check each message against `messages.schema.json` of the Agent Broker. Find the broker through `dependencies.txt`. Keep no copy. Names of the agent-API events. |
| `src/gustaw_voice_code_voice_client/sse.py` | Encode and decode Server-Sent Events. |
| `src/gustaw_voice_code_voice_client/gitinfo.py`, `dependencies.py` | The version and the uptime; the lookup of the shareable submodules. |
| `tests/fake_server.py` | A fake server that follows the message schemas. |
| `tests/test_target.py`, `tests/fixtures/audio/` | The tests on the target machine and their samples. |

## Configuration

The default values are in `config/config.yaml`. Put the values of the machine into `.local_assets/config/local.yaml` of this component ([DESIGN.md](../../sdd/DESIGN.md), section 8.4). The process reads the files only at start.

## Run

- Tests: `run.sh test`, in a venv. The tests need the Agent Broker. If it is missing, run `setup.sh` of the workspace repository.
- Tests of the voice logic: `run.sh test -m voice`.

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
