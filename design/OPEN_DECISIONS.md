# Voice Code — open decisions

This file holds the design decisions that are not made yet. [DESIGN.md](DESIGN.md) holds the decisions that are made.

How to use this file:

- Each item has an ID, the options and their consequences, and a recommendation.
- An item is decided only when the owner gives the answer. A recommendation is not a decision.
- When an item is decided, write the decision into DESIGN.md. Then remove the item from this file.
- DESIGN.md refers to an open item by its ID, for example "OPEN item O21".

## Voice client

### O22. Starting defaults of the voice client

Each value needs a starting default. Tests on zotac1 can change it later.

| Value | What it does | Proposed default |
| --- | --- | --- |
| `segmenter.vad_aggressiveness` | How strictly webrtcvad accepts a frame as speech, 0 to 3. Higher ignores more road noise, but can cut soft speech. | `3` |
| `segmenter.min_utterance_ms` | Minimum speech in an utterance, without trailing silence. A shorter sound (cough, bump, door) is discarded. | `500` |
| `repair.max_tokens` | Maximum length of the repaired text. It must hold the longest command: 90 seconds of Polish speech is about 500 tokens. A higher value costs time only if the model runs away. | `768` |
| `repair.temperature` | Randomness of the repair model. Repair must not be creative. | `0.0` |
| `repair.context_tokens` (new) | Context window of the repair model. It holds the prompt, 3 turns of context and the input. About 0.12 GB of memory at 4096. | `4096` |
| Repair model file | The 4-bit file of Qwen2.5-1.5B-Instruct. `q4_k_m` is the usual balance of quality and size. `q4_0` is a little smaller and faster, with lower quality. | `qwen2.5-1.5b-instruct-q4_k_m.gguf` |
| English Piper voice | The voice of English replies. Medium quality is clear and fast enough for the N4100. | `en_US-lessac-medium` |

- a) Use the proposed defaults.
- b) Change some values.

Recommendation: a.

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
