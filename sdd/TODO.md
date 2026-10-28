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

- The first target tests on nuc15 passed (2026-10-28). The values are in the PRD, section 3.
- END_TOLERANCE of QAS-014 has no value. Measured worst end errors with VAD_THRESHOLD 0.5: 0.10 s at 20 dB, 0.23 s at 10 dB, 1.28 s at 5 dB (quiet last words lost). With 0.3: 0.06 s, 0.16 s, 0.45 s; car noise stays at 0% speech. The owner decides VAD_THRESHOLD and END_TOLERANCE.
- QAS-001 for 30 s of Polish speech has a small margin: 1.96 s of 2 s.
- QAS-003 has no test that measures the time. QAS-008 and QAS-010 have no test. QAS-011 needs a test that checks the logs for secret values.

## Bring-up on nuc15

- Done 2026-10-28: Docker, the enrolment of nuc15 in `vault-voice_code`, CLAUDE_REPO, both images, the models, the target tests, the first start of both parts and a command from the command-line mode.
- Both launchers run by hand (`nohup`). The start units are not installed. The owner installs them by hand ([INSTRUCTIONS.md](../INSTRUCTIONS.md), section 8).
- Test a spoken command in the car.

## Open question: `run.sh cli --voice`

- Question A1 of 2026-10-07: add a `--voice` option to the command-line mode, so that it sends commands with the mode `voice`. Not answered.
