# Voice Code

Speak to Claude Code while you drive, and hear the result.

Status: implemented. Bring-up on zotac1 is in progress ([sdd/TODO.md](sdd/TODO.md)).

## SDD

The project follows the [SDD workflow](../sdd_templates/workflow.md).

- Product: [sdd/PRD.md](sdd/PRD.md)
- Requirements and user interface: [sdd/SRS.md](sdd/SRS.md)
- Quality attributes: [sdd/QAS.md](sdd/QAS.md)
- Design: [sdd/DESIGN.md](sdd/DESIGN.md)
- Decision log: [sdd/ADL.md](sdd/ADL.md), records in [sdd/adr/](sdd/adr/)
- Open issues: [sdd/TODO.md](sdd/TODO.md)

## Components

| Component | Contents |
| --- | --- |
| [components/claude_code_server](components/claude_code_server/README.md) | The Claude server. |
| [components/discord_voice_code](components/discord_voice_code/README.md) | The voice client: the Discord bot and the command-line mode. |
| [components/common](components/common/README.md) | The library that both use. The TLS certificate. The scheduled-task scripts. |

## Run and deploy

- Installation and configuration: [INSTRUCTIONS.md](INSTRUCTIONS.md)
- Changes to the OS of the target machine: [deployment/](deployment/README.md)
- Each component has `run.bat` and `run.sh`. See the README of the component.
