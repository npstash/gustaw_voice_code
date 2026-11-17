# claude_code_server

The Claude server: a component of the project [Voice Code](../../README.md). It runs one Claude Code process for each open session through the Claude Agent SDK. It gives the agent API of the Agent Broker over HTTP, with no TLS and no authentication. It listens on `127.0.0.1`, port 38444 (`listen.host`, `listen.port`). Only the Agent Broker on the same machine calls it.

For the design, see [DESIGN.md](../../sdd/DESIGN.md), sections 5.1 and 6.1. For the installation, see [INSTRUCTIONS.md](../../INSTRUCTIONS.md).

## Run

- Server: `run.sh`, on the host. It starts the launcher ([launcher.sh](../../deployment/launcher.sh)). The launcher gets the latest commit of the current branch and builds the Docker image. Then it runs the container in a loop.
- Exit code 0 stops the loop. SIGTERM and SIGINT give exit code 0. Another exit code starts the container again after 10 seconds.
- The server has no route that restarts it. The Agent Broker restarts the container.
- Image: `run.sh build` builds the image one time.
- Tests: `run.sh test`. It runs the tests in a venv. The tests use a fake SDK client, a fake session store and fake secrets. They need the clone of the Agent Broker for the message schema. If it is missing, run `setup.sh`.

## Configuration

The default values are in `config/config.yaml`. Put the values of the machine into `.local_assets/config/local.yaml` ([DESIGN.md](../../sdd/DESIGN.md), section 8.5). A change by hand applies after a restart of the container.

The workspace of a session is the folder `server.workspace_root` or a folder directly below it. The default is `/workspaces`. The container mounts the host folder `claude-code` there ([compose.yaml](../../compose.yaml)). This folder is next to the workspace repository (`../../../claude-code` from the project folder). The launcher makes it before the server starts. If the root is not usable at the start, the server writes an ERROR. Then each `POST /sessions` gives `404` `workspace_not_found`.

The server needs these entries of `vaults/vault-voice_code`: `Claude Code voice_code 01` and the entry that `claude.git_credentials` names.

## Files

| File | Contents |
| --- | --- |
| `src/claude_code_server/app.py` | The start of the server and the log forwarding. |
| `src/claude_code_server/api.py` | The agent API and the streams. |
| `src/claude_code_server/session.py`, `process.py` | The Claude Code process of each session, the command flow and the watchdog. |
| `src/claude_code_server/catalogue.py`, `workspace.py` | The sessions, their tags in the session store of Claude Code, and the workspace folders. |
| `src/claude_code_server/hub.py` | The events of each session, the agent stream and the last reply. |
| `src/claude_code_server/status.py` | The short status texts and the approval log lines. |
| `src/claude_code_server/language.py` | The language of each reply. |
| `src/claude_code_server/slash.py` | The parser of the slash commands. |
| `src/claude_code_server/settings.py` | The configuration: the validators and the keys that apply at restart. |
| `src/claude_code_server/git_credential.py` | The git credential helper of the workspaces. |
| `Dockerfile` | The image of the server. |
| `.local_assets/logs/server.log` | The log file. |
| `.local_assets/home/` | The home folder of Claude Code in the container (`HOME`). It holds the session store. |

Decisions: [ADL.md](../../sdd/ADL.md) of the project.
