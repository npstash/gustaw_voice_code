# Voice Code — open decisions

This file holds the design decisions that are not made yet. [DESIGN.md](DESIGN.md) holds the decisions that are made.

How to use this file:

- Each item has an ID, the options and their consequences, and a recommendation.
- An item is decided only when the owner gives the answer. A recommendation is not a decision.
- When an item is decided, write the decision into DESIGN.md. Then remove the item from this file.
- DESIGN.md refers to an open item by its ID, for example "OPEN item O6".

## Operation

### O1. Start at boot

Both launchers (Claude server and voice client) must start at boot, without a login.

- a) A Task Scheduler task for each launcher. It is part of Windows. The launcher loops restart the parts after a crash.
- b) A Windows service for each launcher, with WinSW. This is an extra program. It needs the Windows password of the account.

Recommendation: a.

### O3. When a new log level takes effect

The log level menu writes the new level to the bot configuration.

- a) The level applies at once and is saved to the file.
- b) The level applies only after Restart bot, as for the other settings.

Recommendation: a.

### O4. Push credentials for the working repository

Claude works on a repository that `claude.repo_path` sets. To push, git needs credentials.

- a) A git credential helper in that repository. It reads the token from the vault.
- b) Another method that you choose.

Recommendation: a.

### O5. Claude Agent SDK version on Windows

Only SDK versions 0.2.154 to 0.2.159 have a Windows wheel that bundles Claude Code. Later versions have no Windows wheel.

- a) Pin 0.2.159. pip installs everything. Check for a newer Windows wheel at implementation time.
- b) Use the latest SDK and install Claude Code separately (`winget install Anthropic.ClaudeCode`). This adds a program that pip does not install.

Recommendation: a.

### O17. The bot restarts while Claude works

After a restart, the bot does not know the last event that it got. It does not speak the reply of the command that was open.

- a) The bot saves the last event ID and the open command ID in `.local_assets/state/`. After a restart it gets the missed events and the reply.
- b) Accept the loss of that reply. The reply is still in the logs.

Recommendation: a.

### O18. Claude usage limit

Claude can stop because the usage limit of the subscription is reached.

- a) The server sends a `notice` event, for example "Claude usage limit reached, try again at 14:00". The bot speaks it.
- b) Treat it as a usual failure.

Recommendation: a.

## Conversation

### O2. Long replies

- a) Speak the full reply.
- b) Speak only the first part.

Recommendation: a. A voice command that stops the reply can come later.

### O15. Spoken language

The design uses English models: Whisper `tiny.en`, an English Piper voice and an English repair prompt.

- a) English only. This is the fastest option. The design stays as it is.
- b) Polish only. Use the multilingual Whisper `tiny`, a Polish Piper voice and a Polish repair prompt.
- c) English and Polish, with language detection. This is slower on the N4100. The repair model is weaker in Polish.

Recommendation: a if you speak English to Claude, else b.

### O16. "Stop Claude" while a command runs

- a) Interrupt the command, then close the session.
- b) Refuse the command while Claude works.

Recommendation: a.

### G6. Context for the repair model

The repair model runs in the voice client. The client does not know the git branch of the working repository.

- a) Give it the last instruction and the last reply.
- b) Give it no context.

Recommendation: a.

## Defaults

### O6. Maximum length of an utterance

`segmenter.max_utterance_ms` ends a long utterance. 8 seconds can cut a long command.

- a) 30000 ms.
- b) 8000 ms (the original design).
- c) Another value.

Recommendation: a.

### O7. Command timeout

`claude.command_timeout_s` stops a command that takes too long. 180 seconds can stop a long task.

- a) 900 s. Status cues tell you that Claude works.
- b) 180 s (the original design).
- c) Another value.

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

## Outside the code

### O8. Security of zotac1

Windows 10 21H2 gets no security updates. Device encryption is not available. The vault key and the TLS key are on this disk.

This is your decision. Recommendation: upgrade Windows, and turn on BitLocker with a startup password.

## Deferred

### O13. Access from outside the home network

Not in the first release. Decide when the phone app starts. See DESIGN.md, section 22.1.

## Closed on 4 October 2026

These items need no decision. DESIGN.md covers them:

- G1: load and unload of the models (DESIGN.md, sections 5, 8, 10).
- G10: configuration groups and dependencies (sections 15, 19).
- G16: format of the log lines (section 13).
- O9: if Pycord PR #3159 fails, stop and ask (section 6). This is a rule, not a decision.
- O10: replaced by the G items in this file.
