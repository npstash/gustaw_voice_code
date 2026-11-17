# Product Requirements Document (Living PRD) — Voice Code

Change the stable core of this document only through a pull request. User stories are GitHub Issues. They are linked below.

## 1. Goal and context

- **Problem:** The owner cannot develop software while driving. Claude Code needs a keyboard and a screen.
- **Why now:** **MISSING:** the reason to do this now.
- **Vision:** Speak to Claude Code while you drive, and hear the result. The communication is smooth and clear enough to develop software hands-free, by voice only.

## 2. Target group

- **Main users:** The owner: one developer who works with Claude Code.
- **Personas / segments:** The developer in a car, with the Discord app on the phone. The same developer at a desk, for maintenance.
- **Key needs:** Give commands and hear replies without hands and without a screen. Know what Claude does while it works. Maintain the system remotely.

## 3. Success criteria (metrics)

| Metric | Current state | Target |
| :-: | :-: | :-: |
| An app created hands-free by voice, from the design to the implementation | **MISSING** | 1 app, a complete success |
| Time from speech to command | 1.3–1.6 s for 10 s of speech, 0.9–2.0 s for 24–30 s of speech (median, target tests on nuc15, 2026-10-28) | QAS-001 |
| Time from reply to speech | 0.18–0.28 s to the first sentence (median, target tests on nuc15, 2026-10-28) | QAS-002 |

## 4. Scope

### In scope

- A voice conversation with a coding agent through a Discord voice channel. The agents are Claude Code and the other agents of the Agent Broker.
- Typed commands in a Discord text channel.
- Replies in voice and in text.
- Status cues while Claude works.
- Maintenance through Discord text channels: status, start and stop, restarts, log levels, configuration.
- English and Polish.
- A command-line client for tests.
- Operation on one Ubuntu Server machine, in Docker containers, with free components. The only remote services are Discord and the Claude service.

### Out of scope (non-goals)

**MISSING:** the owner fills this section later.

## 5. Functional requirements

Write the required behaviour of the system as requirements in [SRS.md](SRS.md).

## 6. Non-functional requirements

Write measurable quality attributes as scenarios in [QAS.md](QAS.md). Each line links to its QAS.

- **Performance:** QAS-001, QAS-002, QAS-003, QAS-014, QAS-015
- **Security:** QAS-010, QAS-011; QAS-016 of [gustaw_claude_server](https://github.com/npstash/gustaw_claude_server/blob/main/sdd/QAS.md)
- **Scalability:** Not applicable. The system has one user.
- **Availability:** QAS-007, QAS-008; QAS-005 and QAS-006 of [gustaw_claude_server](https://github.com/npstash/gustaw_claude_server/blob/main/sdd/QAS.md)
- **Reliability:** QAS-004
- **Modifiability:** QAS-012 of [gustaw_claude_server](https://github.com/npstash/gustaw_claude_server/blob/main/sdd/QAS.md)
- **Testability:** QAS-013

## 7. User stories (living layer — GitHub Issues)

Add them progressively. Each entry links to its issue.

| # | Story | Requirements | Milestone | Status | Link |
| :-: | :-: | :-: | :-: | :-: | :-: |
| 1 | As the owner, I talk hands-free with Claude Code by voice, so that I can develop software while I drive. | REQ-001 to REQ-053, REQ-138 to REQ-145; the agent: the SRS of gustaw_claude_server | **MISSING** | Implemented; move to nuc15 and Docker in progress | **MISSING** |
| 2 | As the owner, I do maintenance actions and troubleshooting remotely, so that the system stays usable without access to the machine. | REQ-054 to REQ-105, REQ-152 | **MISSING** | Implemented; move to nuc15 and Docker in progress | **MISSING** |
