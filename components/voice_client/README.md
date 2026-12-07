# voice_client

The voice client: a component of the project [gustaw_voice_code](../../README.md). It has no Discord dependency. For the design, see [DESIGN.md](../../sdd/DESIGN.md), section 5.1.

The component discord_bot installs this component in its venv and in its image.

## Contents

| Item | Use |
| --- | --- |
| `src/gustaw_voice_code_voice_client/agent_client.py` | The agent client: the current agent, the session of each agent, the commands and their delivery, the events, through the client library of the Agent Broker. |
| `src/gustaw_voice_code_voice_client/cli.py` | The command-line mode. |
| `src/gustaw_voice_code_voice_client/segmenter.py` | The end of an utterance. |
| `src/gustaw_voice_code_voice_client/guard.py` | The guard phrase. |
| `src/gustaw_voice_code_voice_client/engines.py` | Piper and Silero VAD. |
| `src/gustaw_voice_code_voice_client/transcriber.py` | The speech to text by the audio service, over HTTP. |
| `src/gustaw_voice_code_voice_client/client.py` | The API: `VoiceClient` and the protocol `FrontEnd` of a front end; the pipeline; the start of a process. |
| `src/gustaw_voice_code_voice_client/pcm.py` | The audio type of the API: mono 16-bit PCM with its sample rate. |
| `src/gustaw_voice_code_voice_client/outputs.py` | The output channels: each output goes to each channel that accepts it, with the gap of the channel. |
| `src/gustaw_voice_code_voice_client/feedback.py`, `sounds.py` | The output channel voice, status cues and sounds. |
| `src/gustaw_voice_code_voice_client/downloader.py`, `plan.py` | The model downloader and the model files of each language. |
| `src/gustaw_voice_code_voice_client/settings.py`, `config/config.yaml` | The configuration keys and their default values. |
| `src/gustaw_voice_code_voice_client/config.py` | Read the default and the local configuration values; write changes to the local file. Keep the comments. |
| `src/gustaw_voice_code_voice_client/vault.py` | Get secrets from the vault with the vault tool (`maya/tools/auth`). `FakeSecrets` for tests. |
| `src/gustaw_voice_code_voice_client/logs.py` | Log lines with time, level, component and message. One level for each component. |
| `src/gustaw_voice_code_voice_client/tls.py` | The TLS context for public services (Discord, Hugging Face), with the certificate check of the OS. |
| `src/gustaw_voice_code_voice_client/gitinfo.py`, `dependencies.py` | The version and the uptime; the lookup of the shareable submodules. |
| `tests/broker_fake.py` | The verified fake of the Agent Broker from the folder of the Agent Broker, and an agent that answers each command. |
| `tests/test_client_flow.py` | The flow of the voice client through its API, with a fake front end. |
| `tests/test_target.py`, `tests/fixtures/audio/` | The tests on the target machine and their samples. |

## Configuration

The default values of voice_client are in `config/config.yaml`. A front end adds its own default file, e.g. discord_bot. Put the values of the machine into `.local_assets/config/local.yaml` of this component ([DESIGN.md](../../sdd/DESIGN.md), section 8.4). The process reads the files only at start.

## Run

- Tests: `run.sh test`, in a venv. The venv installs the client library of the Agent Broker from its folder. If the folder is missing, run `setup.sh` of the workspace repository.
- Tests of the voice logic: `run.sh test -m voice`.

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
