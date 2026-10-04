# Voice Code — open decisions

This file holds the design decisions that are not made yet. [DESIGN.md](DESIGN.md) holds the decisions that are made.

How to use this file:

- Each item has an ID, the options and their consequences, and a recommendation.
- An item is decided only when the owner gives the answer. A recommendation is not a decision.
- When an item is decided, write the decision into DESIGN.md. Then remove the item from this file.
- DESIGN.md refers to an open item by its ID, for example "OPEN item O21".

## Voice client

### O22. Values that have no source in the design

These values were removed from DESIGN.md, because no decision and no original design gave them:

- `segmenter.vad_aggressiveness` (0 to 3).
- A minimum length of an utterance, to discard short noise. Also: is a minimum necessary?
- `repair.max_tokens` and `repair.temperature` (the design gives the range 0.0 to 0.2).
- The 4-bit file of the repair model.
- The English Piper voice.

Options:

- a) Find the values in the tests on zotac1 (implementation step 2), then confirm them with the owner. The defaults stay empty until then.
- b) The owner gives the values now.

Recommendation: a.

### O23. Test of the audio layer by hand

You test the audio layer without the server layer (DESIGN.md, section 11.6). How?

- a) A test tool takes a WAV file and prints the raw text, the text after the guard and the repaired text. No Discord, no server. It does not test the Discord capture and the segmenter.
- b) A test setting of the bot. The bot captures your speech in Discord and writes the final text to the log channel. It sends nothing to the server. This tests the full audio path, also capture and segmentation.
- c) Both.

Recommendation: c. Use a for fast checks of the models, b for the real path.

## Deferred

### O13. Access from outside the home network

Not in the first release. Decide when the phone app starts. See DESIGN.md, section 22.1.

## Decided on 4 October 2026

These items are in DESIGN.md and ADL.md now: O1 (Task Scheduler and scripts; both parts start at boot), O3 (log level applies at once), O4 (git credential helper), O5 (SDK pinned to 0.2.159), O15 (English and Polish), O19 (mode of each command), O2 (the client speaks full replies), O6 (maximum utterance 90 s), O7 (no command time limit; silence check), O16 (Stop Claude interrupts), O17 (only the last recent reply is sent again), O18 (failed commands are notices). Later on the same day: O21 (`AskUserQuestion` is off), O20 (`lingua-language-detector`), G6 (repair context of 3 turns), G18 (Discord IDs committed), G19 (command-line mode, typed commands, CI only for the server layer), G21 (no earlier code is reused).

## Closed on 4 October 2026

These items need no decision. DESIGN.md covers them:

- G1: load and unload of the models (DESIGN.md, sections 5, 8, 10).
- G10: configuration groups and dependencies (sections 15, 19).
- G16: format of the log lines (section 13).
- O9: if Pycord PR #3159 fails, stop and ask (section 6). This is a rule, not a decision.
- O10: replaced by the G items in this file.
