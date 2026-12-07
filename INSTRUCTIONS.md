# gustaw_voice_code — install on Ubuntu Server

gustaw_voice_code runs the Discord bot and the voice client in one Docker container. It uses the agents through the
Agent Broker and the speech to text of the audio service. The deployment follows the rule docker-deployment of the
workspace. For the design, see [sdd/DESIGN.md](sdd/DESIGN.md), section 9.

## 1. Target environment

Ubuntu Server 26.04 LTS with Docker Engine, Compose and buildx, git, and the daemon vaultkeeper of the project
gustaw_vaultkeeper. The Agent Broker and the audio service run on the same host. Record each change to the OS of
the target host in [deployment/nuc15_changes.md](deployment/nuc15_changes.md).

## 2. Clones

The project needs these repositories beside it. [dependencies.txt](dependencies.txt) gives the folders:

```
<root>/projects/gustaw/gustaw_voice_code       npstash/gustaw_voice_code
<root>/projects/gustaw/gustaw_agent_broker     npstash/gustaw_agent_broker (the client library)
```

A separate clone beside the clone of `gustaw_agent_broker` also works. The image holds no vault and no part of
maya-agent-kit.

## 3. Secrets

The process gets its secrets at the start ([sdd/DESIGN.md](sdd/DESIGN.md), section 8.5):

- With vaultkeeper: `local.yaml` of the host names the vault, the socket of vaultkeeper and each vault entry.
  `vaultkeeper-grants.override.yaml` of the deployment project grants the entries. vaultkeeper must be enrolled in
  the vault: see the README of gustaw_vaultkeeper, "Enrolment".
- Without a vault: the file `gustaw_voice_code.env` of the configuration folder gives the environment variables of
  `compose.yaml`, mode 640.

In the Discord Developer Portal, turn on the Message Content intent of the bot. Invite the bot to the Discord server:
open `https://discord.com/oauth2/authorize?client_id=<application ID>&scope=bot&permissions=3214400` and select the
server. The permissions are View Channels, Send Messages, Add Reactions, Read Message History, Connect and Speak. If
the channels are private, give the bot access to them.

## 4. Configuration

The default values are committed in `config/config.yaml` of each component. Put the values of the host into one
file `local.yaml` of the configuration folder `${HOST_CONFIG_HOME}/gustaw_voice_code/`, only the keys that differ.
The menus of the command channel write this file too ([sdd/DESIGN.md](sdd/DESIGN.md), section 8.4). The deployment
project of the host keeps the reference copy, and its `deploy.sh` copies it.

The keys that each host gives:

```yaml
server:
  ca_file: server.crt          # the certificate of the Agent Broker, in the configuration folder
credentials:
  vault: <vault>
  vaultkeeper: /run/gustaw/vaultkeeper.sock
  secrets:
    broker_username: {entry: <vault entry>}
    broker_password: {entry: <vault entry>}
    hf_token: {entry: <vault entry>}
discord:
  bot_token: {entry: <vault entry>}
```

## 5. Deploy

Run `deploy.sh` of the folder of gustaw_voice_code in the deployment project of the host. It runs `update.sh` of the
clone: pull, build the image from the committed code, `prepare.sh`. Then it copies the configuration files and runs
`docker compose up -d`.

- The first build of the image takes some minutes.
- At the first start, the voice client downloads its models into the cache folder: the Piper voices and the Silero
  model.
- Docker starts the container again after an end and at boot, with the restart policy `unless-stopped`. Restart bot
  in the command channel ends the process with the exit code 3; Docker starts it again.
- A restart of the container does not update the code. Only `deploy.sh` does.

## 6. Commands on the host

- The command-line mode, without Discord and without audio ([sdd/SRS.md](sdd/SRS.md), UI-04):
  `components/discord_bot/run.sh cli`. Type a command and push Enter. The tool prints the events of the session.
- The tests on the target machine (QAS-001, QAS-002, QAS-014, QAS-015) and the bot flow tests: `components/discord_bot/run.sh qas`.
- Only the model download: `components/discord_bot/run.sh download`.
- You can also type a command in the text channel in Discord ([sdd/SRS.md](sdd/SRS.md), section 2.1).
