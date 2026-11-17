# Voice Code — install on Ubuntu Server

The system has two parts: the Claude server and the voice client (the Discord bot). Each part runs in a Docker container. The launcher of each part runs on the host: it gets the latest code, builds the image and runs the container. For the design, see [sdd/DESIGN.md](sdd/DESIGN.md), section 9.

## 1. Target machine

nuc15: ASUS NUC 15 Pro+, Intel Core Ultra 5 225H with Arc 130T GPU, 32 GB, Ubuntu Server 26.04 LTS. See [sdd/DESIGN.md](sdd/DESIGN.md), section 9.1. Record each change to the OS in [deployment/nuc15_changes.md](deployment/nuc15_changes.md).

## 2. Host software

The host needs git and Docker Engine with Compose and buildx. Python is not necessary on the host: the images contain it.

```bash
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-v2 docker-buildx
sudo usermod -aG docker "$USER"      # then log in again
docker run --rm hello-world
```

The account must also be in the group `render` (the GPU device files): `sudo usermod -aG render "$USER"`.

## 3. Clone

The parts need three repositories. [dependencies.txt](dependencies.txt) gives the folders where the parts look for `maya-agent-kit` and the vault. This is the first layout:

```
<root>/projects/voice_code      npstash/voice_code
<root>/maya                     npstash/maya-agent-kit
<root>/vaults/vault-voice_code  npstash/vault-voice_code
```

The repository `personal_workspace` has this layout: its submodules are these three repositories. Clone it and run `setup.sh`:

```bash
git clone git@github.com:npstash/personal_workspace.git ~/repos/personal_workspace
cd ~/repos/personal_workspace && sh setup.sh
```

Without `personal_workspace`, clone `maya-agent-kit` and `vault-voice_code` next to `voice_code`, or into it.
The folder of the `maya-agent-kit` clone can be `maya` or `maya-agent-kit`.

## 4. Vault

The parts get all secrets from `vaults/vault-voice_code`. Its entries are in [sdd/DESIGN.md](sdd/DESIGN.md), section 8.6.

1. Enrol the clone of the host. In the root folder:

   ```bash
   maya/tools/auth/run.sh --vault-home vaults/vault-voice_code enrol nuc15
   ```

   The result is a request. Commit and push `vaults/vault-voice_code/recipients/nuc15.*`.
2. Approve the request in a trusted clone, then push: `maya/tools/auth/run.sh --vault-home vaults/vault-voice_code approve-enrol nuc15`.
3. Pull `vaults/vault-voice_code` on the host. The key file `clone.nuc15.key` must be plain, with mode 600: the containers have no OS keyring.

In the Discord Developer Portal, turn on the Message Content intent of the bot. Invite the bot to the Discord server: open `https://discord.com/oauth2/authorize?client_id=<application ID>&scope=bot&permissions=3214400` and select the server. The permissions are View Channels, Send Messages, Add Reactions, Read Message History, Connect and Speak. If the channels are private, give the bot access to them.

## 5. Host settings

Write the file `projects/voice_code/.env`. It is not committed.

```bash
# RENDER_GID=991              # optional: else the launcher reads the group "render"
# EXTRA_APT_PACKAGES="pkg1 pkg2"   # optional: more Ubuntu packages for the server image
```

The workspaces of Claude sessions are in the folder `claude-code` next to the workspace repository (`../../../claude-code` from the project folder). The launcher makes the folder. The container mounts it at `/workspaces`. Each workspace is a folder directly in it. The folder must not be in the clone of Voice Code, and it must not be a submodule.

## 6. Configuration

The default values are committed in `components/<part>/config/config.yaml`. Put the values of this machine into `components/<part>/.local_assets/config/local.yaml`, only the keys that differ. Example for the voice client:

```yaml
discord:
  allowed_user_ids: ["245090435301638146"]
```

The menus of the command channel write this file too ([sdd/DESIGN.md](sdd/DESIGN.md), section 8.5).

## 7. Start by hand

Build both images and download the models one time first. This does not connect to Discord:

```bash
projects/voice_code/components/claude_code_server/run.sh build
projects/voice_code/components/discord_voice_code/run.sh build
projects/voice_code/components/discord_voice_code/run.sh download
```

Then start each launcher in its own terminal, for example in `tmux`:

```bash
projects/voice_code/components/claude_code_server/run.sh
projects/voice_code/components/discord_voice_code/run.sh
```

- The first build of each image takes some minutes.
- At the first start, the voice client downloads the models (about 4 GB) and compiles them for the GPU. Later starts use the files and the compile cache in `.local_assets/`.
- Exit code 0 stops a launcher. Restart bot and Restart server in the command channel restart a part with the latest code.

## 8. Start at boot

The start units of systemd start both launchers at boot, also when nobody logs in ([sdd/DESIGN.md](sdd/DESIGN.md), section 9.2).

- To install them, run `deployment/install_units.sh`. It shows the units and asks before it installs them. It needs sudo.
- To remove them, run `deployment/remove_units.sh`.
- Run both scripts by hand, only when you decide. Record the change in [deployment/nuc15_changes.md](deployment/nuc15_changes.md).

## 9. Tests

- Connection to the server, without Discord and without audio ([sdd/SRS.md](sdd/SRS.md), UI-04): `components/discord_voice_code/run.sh cli`. Type a command and push Enter. The tool prints the events of the server.
- Quality attributes on the target machine (QAS-001, QAS-002, QAS-014, QAS-015): `components/discord_voice_code/run.sh qas`.
- You can also type a command in the text channel in Discord ([sdd/SRS.md](sdd/SRS.md), section 2.1).
