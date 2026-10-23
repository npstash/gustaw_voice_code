# common

Code that the Claude server and the voice client both use: a component of the project [Voice Code](../../README.md). For the design, see [DESIGN.md](../../sdd/DESIGN.md), section 5.1.

Each part installs this project in its venv with `pip install -e ../common`.

## Contents

| Item | Use |
| --- | --- |
| `src/voice_code_common/config.py` | Read and write a YAML configuration file. Keep the comments. |
| `src/voice_code_common/vault.py` | Get secrets from the vault (`shared/tools/auth`). `FakeSecrets` for tests. |
| `src/voice_code_common/logs.py` | Log lines with time, level, component and message. One level for each component. |
| `src/voice_code_common/tls.py` | TLS contexts for the server and the client ([DESIGN.md](../../sdd/DESIGN.md), section 9.2). |
| `src/voice_code_common/certtool.py` | Make a new server key pair. |
| `src/voice_code_common/messages.py` | Check each message against `messages.schema.json`, a copy of the schema in [DESIGN.md](../../sdd/DESIGN.md), section 8.3. |
| `src/voice_code_common/sse.py` | Encode and decode Server-Sent Events. |
| `tls/server.crt` | The committed server certificate. The private key is in the vault. |
| `tasks/` | The scripts that register and remove the scheduled tasks ([DESIGN.md](../../sdd/DESIGN.md), section 9.2). |

## Run

- Tests: `run.sh test` or `run.bat test`.
- New server key pair: `run.sh cert` or `run.bat cert`. The tool writes the certificate to `tls/server.crt` and the private key to the vault entry `Voice Code server TLS 01`. Then commit both changes and restart both parts.
- Scheduled tasks: run `tasks\install_tasks.bat` by hand. It shows the tasks and asks before it registers them. `tasks\remove_tasks.bat` removes them.

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
