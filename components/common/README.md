# common

Code that the Claude server and the voice client both use: a component of the project [Voice Code](../../README.md). For the design, see [DESIGN.md](../../sdd/DESIGN.md), section 5.1.

Each part installs this project in its venv and in its image.

## Contents

| Item | Use |
| --- | --- |
| `src/voice_code_common/config.py` | Read the default and the local configuration values; write changes to the local file. Keep the comments. |
| `src/voice_code_common/vault.py` | Get secrets from the vault with the vault tool (`maya/tools/auth`). `FakeSecrets` for tests. |
| `src/voice_code_common/logs.py` | Log lines with time, level, component and message. One level for each component. |
| `src/voice_code_common/tls.py` | The TLS context for public services (Discord, Hugging Face), with the certificate check of the OS. |
| `src/voice_code_common/messages.py` | Check each message against `messages.schema.json` of the Agent Broker. Find the broker through `dependencies.txt`. Keep no copy. Names of the agent-API events. |
| `src/voice_code_common/sse.py` | Encode and decode Server-Sent Events. |

## Run

- Tests: `run.sh test`. The tests need the Agent Broker. If it is missing, run `setup.sh` of the workspace repository.

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
