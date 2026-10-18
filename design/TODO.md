# Voice Code — open issues

Each item is open. When an item is done, remove it and record the decisions in [ADL.md](ADL.md).

## Short replies are spoken twice

- The server makes a status from each text block of Claude: the first words of the block.
- For a short reply, for example "Hello.", the status is the full reply. The bot can speak the status, then the reply.
- Proposal (2026-10-10, not decided): make the status only from thinking and tool activity, not from reply text. Write each spoken line at INFO, so that the log can confirm the case.
- Source: a Claude session on zotac1 wrote this proposal into `OPEN_ITEMS.md` on the branch `claude-code-01` of another clone. That branch is not pushed.

## No audio after a rejoin of the voice channel

- On 2026-10-10 the bot rejoined the voice channel and then got no audio packets. A new rejoin solved it.
- The cause is not confirmed. Possible cause: Pycord drops packets with an SSRC that is not in its SSRC-to-user map, after the DAVE encryption starts.
- The receive diagnostics are on the branch `claude_code/audio_monitoring`. Run that branch to collect data when the fault occurs again.

## Planned changes to the OS of zotac1

These items have the status Planned in [deployment/os_changes.md](../deployment/os_changes.md). That file is the source.

- S1, S2: [reduce_memory.ps1](../deployment/reduce_memory.ps1).
- S3: disable startup apps.
- P1, P2, P3: power and Windows Update settings.
- T1: scheduled tasks that start the server and the voice client at boot.

## Open question: `run.bat cli --voice`

- Question A1 of 2026-10-07: add a `--voice` option to the command-line mode, so that it sends commands with the mode `voice`. Not answered.
