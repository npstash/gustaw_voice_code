# Voice Code — open decisions

This file holds the design decisions that are not made yet. [DESIGN.md](DESIGN.md) holds the decisions that are made.

How to use this file:

- Each item has an ID, the options and their consequences, and a recommendation.
- An item is decided only when the owner gives the answer. A recommendation is not a decision.
- When an item is decided, write the decision into DESIGN.md. Then remove the item from this file.
- DESIGN.md refers to an open item by its ID, for example "OPEN item O21".

## Voice client

### O22. VAD aggressiveness

`segmenter.vad_aggressiveness` sets how strictly webrtcvad accepts a frame as speech. webrtcvad accepts only the integers 0, 1, 2 and 3. A value of 1.5 is not possible.

- a) `1`: accepts more frames as speech. Soft speech is kept; more road noise counts as speech.
- b) `2`: filters more noise. Soft speech can be cut.

Recommendation: b, for a car. Change it after a test drive if speech is cut.

### O24. Short answers and the minimum utterance length

With `segmenter.min_utterance_ms` at 3000, the bot discards each utterance with less than 3 seconds of speech. The voice-mode rule asks for answers with short words, for example "yes" or "a". These answers have less than 1 second of speech, so the bot discards them without a message.

- a) Keep 3000. Give answers as full sentences of 3 seconds or more.
- b) Use 3000, and add a spoken cue when the bot discards an utterance, like the cue of the guard.
- c) Use a lower value, for example 500.

Recommendation: c.

## Deferred

### O13. Access from outside the home network

Not in the first release. Decide when the phone app starts. See DESIGN.md, section 22.1.

## Decided on 4 October 2026

These items are in DESIGN.md and ADL.md now: O1 (Task Scheduler and scripts; both parts start at boot), O3 (log level applies at once), O4 (git credential helper), O5 (SDK pinned to 0.2.159), O15 (English and Polish), O19 (mode of each command), O2 (the client speaks full replies), O6 (maximum utterance 90 s), O7 (no command time limit; silence check), O16 (Stop Claude interrupts), O17 (only the last recent reply is sent again), O18 (failed commands are notices). Later on the same day: O21 (`AskUserQuestion` is off), O20 (`lingua-language-detector`), G6 (repair context of 3 turns), G18 (Discord IDs committed), G19 (command-line mode, typed commands, CI only for the server layer), G21 (no earlier code is reused). O23 (you test the audio layer by hand in Discord; no test tool, no test setting).

## Closed on 4 October 2026

These items need no decision. DESIGN.md covers them:

- G1: load and unload of the models (DESIGN.md, sections 5, 8, 10).
- G10: configuration groups and dependencies (sections 15, 19).
- G16: format of the log lines (section 13).
- O9: if Pycord PR #3159 fails, stop and ask (section 6). This is a rule, not a decision.
- O10: replaced by the G items in this file.
