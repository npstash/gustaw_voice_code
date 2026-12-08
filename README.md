# gustaw_voice_code

Voice Code, a project of the group gustaw.

Speak to a coding agent while you drive, and hear the result.

Status: implemented. The deployment follows the rule docker-deployment of the workspace: `deploy.sh` of the deployment project of the host ([INSTRUCTIONS.md](INSTRUCTIONS.md)).

## SDD

The project follows the [SDD workflow](../../maya/tools/sdd-templates/workflow.md).

- Product: [sdd/PRD.md](sdd/PRD.md)
- Requirements and user interface: [sdd/SRS.md](sdd/SRS.md)
- Quality attributes: [sdd/QAS.md](sdd/QAS.md)
- Design: [sdd/DESIGN.md](sdd/DESIGN.md)
- Decision log: [sdd/ADL.md](sdd/ADL.md), records in [sdd/adr/](sdd/adr/)
- Open issues: [GitHub issues](https://github.com/npstash/gustaw_voice_code/issues)

## Components

| Component | Contents |
| --- | --- |
| [components/voice_client](components/voice_client/README.md) | The voice client, with no Discord dependency, and the command-line mode. |
| [components/discord_bot](components/discord_bot/README.md) | The Discord bot. It uses voice_client. |

## Run and deploy

- Installation and configuration: [INSTRUCTIONS.md](INSTRUCTIONS.md)
- Host scripts and the changes to the OS of the target machine: [deployment/](deployment/README.md)
- Docker: [compose.yaml](compose.yaml). Each process component has a `Dockerfile`.
- Each component has `run.sh`. See the README of the component.

gustaw_voice_code is a submodule of the repository `personal_workspace`. It needs the repositories `maya-agent-kit` and `vault-gustaw_voice_code` in the layout of [INSTRUCTIONS.md](INSTRUCTIONS.md), section 3.

## Tests

- CI (GitHub Actions of the repository gustaw_voice_code) tests voice_client and the menus and the downloader of discord_bot. It checks out the public repository `maya-agent-kit` in the layout of section 9.4. It uses a fake server and fake secrets (QAS-013).
- The repository of the Agent Broker is private. CI skips the tests that need the files of the Agent Broker: the client library and the schema.
- Tests of the voice logic have the pytest mark `voice`. CI does not run them.
- A test that needs an element of the target environment has the pytest mark `target`. `run.sh test` and CI do not run these tests.
- Each such test also has a mark `target_<element>` for each element that it needs. A test can need more than one element.

| Mark | Element | Tests |
| --- | --- | --- |
| `target_machine` | The hardware of the target machine (section 9.1). The time limits of QAS.md apply only there. | QAS-001, QAS-002, QAS-015 |
| `target_models` | The model files of the voice client. | QAS-002, QAS-014, QAS-015 |
| `target_audio` | The audio service. | QAS-001 |
| `target_broker` | The real Agent Broker. A test with it needs an agent behind it, but the mark names only the direct dependency. | The tests of the agent client with the real Agent Broker |

- `run.sh qas` runs the tests with the mark `target` of the voice client, then the bot flow tests (mark `voice`) of discord_bot, in the container.
- `-m target_<element>` selects the tests of one element.
- The samples of the QAS tests are in `components/discord_bot/tests/fixtures/audio/`.
- The audio of Discord is tested by hand, with the bot in Discord.
