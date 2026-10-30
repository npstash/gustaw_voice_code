# common

Code that the Claude server and the voice client both use: a component of the project [Voice Code](../../README.md). For the design, see [DESIGN.md](../../sdd/DESIGN.md), section 5.1.

Each part installs this project in its venv and in its image.

## Contents

| Item | Use |
| --- | --- |
| `src/voice_code_common/config.py` | Read the default and the local configuration values; write changes to the local file. Keep the comments. |
| `src/voice_code_common/vault.py` | Get secrets from the vault with the vault tool (`shared/tools/auth`). `FakeSecrets` for tests. |
| `src/voice_code_common/logs.py` | Log lines with time, level, component and message. One level for each component. |
| `src/voice_code_common/tls.py` | TLS contexts for the server and the client ([DESIGN.md](../../sdd/DESIGN.md), section 9.2). |
| `src/voice_code_common/certtool.py` | Make a new server key pair. |
| `src/voice_code_common/messages.py` | Check each message against `messages.schema.json`, a copy of the schema in [DESIGN.md](../../sdd/DESIGN.md), section 8.3. |
| `src/voice_code_common/sse.py` | Encode and decode Server-Sent Events. |
| `config/config.yaml` | The configuration of certtool: the certificate file, the vault and the vault entry of the private key. |
| `tls/server.crt` | The committed server certificate. The private key is in the vault. |

## Run

- Tests: `run.sh test`.
- New server key pair: `run.sh cert`. The tool writes the certificate and the private key as `config/config.yaml` says. Then commit both changes and restart both parts.

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
