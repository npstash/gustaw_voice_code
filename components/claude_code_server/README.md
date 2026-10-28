# claude_code_server

The Claude server: a component of the project [Voice Code](../../README.md). It keeps one Claude Code session open through the Claude Agent SDK and gives an HTTPS API. For the design, see [DESIGN.md](../../sdd/DESIGN.md), sections 4 and 5.1. For the installation, see [INSTRUCTIONS.md](../../INSTRUCTIONS.md).

## Run

- Server: `run.sh`, on the host. The launcher gets the latest commit of the current branch, builds the Docker image and runs the container in a loop ([DESIGN.md](../../sdd/DESIGN.md), section 7.6). Exit code 0 stops the loop, 3 restarts at once, other codes restart after 10 seconds.
- Tests: `run.sh test`. It runs the tests in a venv. The tests use a fake SDK client and fake secrets.

## Configuration

The default values are in `config/config.yaml`. Put the values of the machine into `.local_assets/config/local.yaml` ([DESIGN.md](../../sdd/DESIGN.md), section 8.5). A change by hand applies after Restart server. The repository that Claude works on is the host folder CLAUDE_REPO in the file `.env` of the voice_code folder; the container mounts it at `/repo`.

The server needs these entries of `vaults/vault-voice_code`: `Voice Code server API 01`, `Claude Code voice_code 01`, `Voice Code server TLS 01` and the entry that `claude.git_credentials` names.

## Files

| File | Contents |
| --- | --- |
| `src/claude_code_server/session.py` | The Claude session, the command flow and the watchdog. |
| `src/claude_code_server/api.py` | The HTTPS API and the event stream. |
| `src/claude_code_server/hub.py` | The events to the clients and the last reply. |
| `src/claude_code_server/status.py` | The short status texts and the approval log lines. |
| `src/claude_code_server/language.py` | The language of each reply. |
| `src/claude_code_server/git_credential.py` | The git credential helper of the working repository. |
| `Dockerfile` | The image of the server. |
| `.local_assets/logs/server.log` | The log file. |
| `.local_assets/state/session.json` | The saved session ID. |
| `.local_assets/home/` | The home folder of Claude Code in the container. |

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
