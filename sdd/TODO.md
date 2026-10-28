# Voice Code — open issues

Each item is open. When an item is done, remove it and record the decisions in [ADL.md](ADL.md).

## Short replies are spoken twice

- The server makes a status from each text block of Claude: the first words of the block.
- For a short reply, for example "Hello.", the status is the full reply. The bot can speak the status, then the reply.
- Proposal (2026-10-10, not decided): make the status only from thinking and tool activity, not from reply text. Write each spoken line at INFO, so that the log can confirm the case.
- Source: a Claude session on zotac2 (the earlier target machine, 192.168.100.208) wrote this proposal into `OPEN_ITEMS.md` on the branch `claude-code-01` of another clone. That branch is not pushed.

## No audio after a rejoin of the voice channel

- On 2026-10-10 the bot rejoined the voice channel and then got no audio packets. A new rejoin solved it.
- The cause is not confirmed. Possible cause: Pycord drops packets with an SSRC that is not in its SSRC-to-user map, after the DAVE encryption starts.
- The receive diagnostics are on the branch `claude_code/audio_monitoring`. Run that branch to collect data when the fault occurs again.

## Performance targets

- END_TOLERANCE of QAS-014 has no value. Set it after the first run of `test_qas_014_silence_detection` on nuc15.
- QAS-003 has no test that measures the time. QAS-008 and QAS-010 have no test. QAS-011 needs a test that checks the logs for secret values.

## Bring-up on nuc15

- Docker Engine is installed by the owner. Record it in [deployment/nuc15_changes.md](../deployment/nuc15_changes.md).
- Enrol the clone of nuc15 in `vault-voice_code`, and approve it in a trusted clone.
- Write the file `.env` of the host: CLAUDE_REPO. Clone the working repository there.
- First build and start of both containers. Then the tests on the target machine (`run.sh qas`) and the values of QAS-001, QAS-002, QAS-014 and QAS-015.
- The start units are not installed. The owner installs them by hand ([INSTRUCTIONS.md](../INSTRUCTIONS.md)).

## Open question: `run.sh cli --voice`

- Question A1 of 2026-10-07: add a `--voice` option to the command-line mode, so that it sends commands with the mode `voice`. Not answered.
