# Voice Code — open decisions

This file holds the design decisions that are not made yet. [DESIGN.md](DESIGN.md) holds the decisions that are made.

How to use this file:

- Each item has an ID, the options and their consequences, and a recommendation.
- An item is decided only when the owner gives the answer. A recommendation is not a decision.
- When an item is decided, write the decision into DESIGN.md. Then remove the item from this file.
- DESIGN.md refers to an open item by its ID, for example "OPEN item O21".

## Conversation

### O21. Clarifying questions of Claude (`AskUserQuestion`)

Claude can ask clarifying questions with the tool `AskUserQuestion`. The SDK gives the questions to `can_use_tool`, and the callback must return the answers. The server answers each prompt with "allow" and has no answers. The result of that is not documented.

- a) Remove the tool for the session (`disallowed_tools`). Claude then asks its questions in the reply text. The client speaks them, and you answer with the next command. No protocol change.
- b) Send the questions to the client as a new event, and add a request for the answers. The client speaks the questions and sends your spoken answer back. This adds messages, and the command stays open while it waits.

Recommendation: a.

### G6. Context for the repair model

The repair model runs in the voice client. The client does not know the git branch of the working repository.

- a) Give it the last instruction and the last reply.
- b) Give it no context.

Recommendation: a.

### O20. Language detector of the server

The server detects the language of each reply (DESIGN.md, section 18.6a). It needs a library that pip installs on Windows.

- a) `lingua-language-detector`. It has a Windows wheel and no dependencies. It can know only English and Polish, and it gives a confidence value. It is good on short text.
- b) `fast-langdetect` (fastText). It is fast. It downloads a model file at first use.
- c) `py3langid`. Pure Python with numpy. It is less accurate on short text.

Recommendation: a.

## Repository and build

### G18. Discord IDs in the repository

- a) Commit the real IDs in the bot configuration. They are not secrets, and the repository is private.
- b) Keep them out of the repository.

Recommendation: a.

### G19. CI for the voice client

The tests of `discord_voice_code` install its requirements. Then CI compiles `llama-cpp-python` at each run.

- a) Split the requirements. Tests use fakes and do not install the model libraries.
- b) Accept the slow CI.

Recommendation: a.

### G21. Prototype code

- a) Reuse the prototype modules that agree with the design: configuration, segmenter, pipeline skeleton.
- b) Write all code new.

Recommendation: a.

## Deferred

### O13. Access from outside the home network

Not in the first release. Decide when the phone app starts. See DESIGN.md, section 22.1.

## Decided on 4 October 2026

These items are in DESIGN.md and ADL.md now: O1 (Task Scheduler and scripts; both parts start at boot), O3 (log level applies at once), O4 (git credential helper), O5 (SDK pinned to 0.2.159), O15 (English and Polish), O19 (mode of each command), O2 (the client speaks full replies), O6 (maximum utterance 90 s), O7 (no command time limit; silence check), O16 (Stop Claude interrupts), O17 (only the last recent reply is sent again), O18 (failed commands are notices).

## Closed on 4 October 2026

These items need no decision. DESIGN.md covers them:

- G1: load and unload of the models (DESIGN.md, sections 5, 8, 10).
- G10: configuration groups and dependencies (sections 15, 19).
- G16: format of the log lines (section 13).
- O9: if Pycord PR #3159 fails, stop and ask (section 6). This is a rule, not a decision.
- O10: replaced by the G items in this file.
