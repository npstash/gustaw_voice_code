# Voice Code — install on Windows

Status: draft. Steps marked **Confirm on zotac1** need a test on the machine.

pip installs all Python packages. This file lists only the tools that pip cannot install. For the design, see [sdd/DESIGN.md](sdd/DESIGN.md).

The system has two parts: the Claude server and the voice client (the Discord bot). In the first release, both run on zotac1.

## 1. Target machine

ZOTAC ZBOX CI329 nano, Intel Celeron N4100 (no AVX), 4 GB RAM, Windows 10 Pro x64. See [sdd/DESIGN.md](sdd/DESIGN.md), section 9.1.

## 2. Tools that pip cannot install

These are global installs. Install them only with the approval of the owner (rule per-project-runtimes).

### 2.1 Python 3.12 (always necessary)

Use Python 3.12 or later, 64-bit. numpy needs 3.12 or later. CI uses 3.12.

- Check: `python --version`. It must show 3.12 or later. The `py` launcher is optional: the launchers also use `python` on the `PATH`.
- Install: `winget install -e --id Python.Python.3.12`

### 2.2 Git for Windows (always necessary)

The launcher uses git to get the latest commit of the current branch before each start. Claude Code also uses Git Bash for its Bash tool.

- Check: `git --version`
- Install: `winget install -e --id Git.Git`

### 2.3 Microsoft Visual C++ Redistributable (always necessary)

The speech engine Piper uses `onnxruntime`. Its DLL needs the latest Visual C++ runtime. Without it, the bot stops with `DLL load failed while importing onnxruntime_pybind11_state`.

- Install: `winget install -e --id Microsoft.VCRedist.2015+.x64`

### 2.4 Microsoft C++ Build Tools (necessary on zotac1)

Two packages of the voice client contain native code: `pywhispercpp` and `llama-cpp-python`. If no wheel works on the N4100, pip must build them. A build needs the C++ compiler and the Windows SDK. pip gets CMake itself.

You need the Build Tools in these two cases:

- `llama-cpp-python` has no Windows wheel on PyPI. Try the CPU wheel index first (section 4). If that wheel fails, build from source.
- A prebuilt wheel stops with an illegal-instruction error, because the N4100 has no AVX. Then build from source.

Install:

```bat
winget install -e --id Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
```

The workload "Desktop development with C++" contains the compiler (MSVC) and the Windows SDK.

They are necessary on zotac1: see section 4.

### 2.5 Claude Code

Not necessary. The requirements pin `claude-agent-sdk` to 0.2.159. Its Windows wheel bundles Claude Code ([sdd/DESIGN.md](sdd/DESIGN.md), section 9.3).

### 2.6 Not necessary

Node.js, npm, ffmpeg, CMake, Ollama, whisper-cli.

## 3. Check the tools

Run in a new Command Prompt:

```bat
py -3.12 --version
git --version
```

Both must show a version.

## 4. Native model libraries

The prebuilt wheels of `pywhispercpp` and `llama-cpp-python` use AVX. The N4100 has no AVX, so the bot stops with exit code `-1073741795` (illegal instruction) at the first transcription. This was seen on zotac1 on 2026-10-07.

If `projects\voice_code\deployment\celeron` has wheels for the Python version of the machine, the launcher installs them. Then no build is necessary.

Else, build both libraries from source, for SSE 4.2 only:

1. Install the Microsoft C++ Build Tools (section 2.4).
2. Stop the voice client.
3. In `projects\voice_code\components\discord_voice_code`, run `run.bat native`. The build of both libraries takes a long time on the N4100.
4. Copy the wheels from `components\discord_voice_code\.local_assets\wheels` to `deployment\celeron`, and commit them.
5. Start the voice client again.

pip keeps these builds while the pins in `requirements-audio.txt` stay the same. After a change of a pin, or a new venv, run `run.bat native` again.

## 5. Machine settings

These change Windows settings. Run them in an administrator Command Prompt, after approval. Record each change in [os_changes.md](deployment/os_changes.md). [recovery.md](deployment/recovery.md) tells how to undo it.

- Never sleep on AC power: `powercfg /change standby-timeout-ac 0`
- No hibernation: `powercfg /hibernate off`
- Set the active hours of Windows Update. This reduces restarts while you drive.
- Close the Claude desktop app in normal use. It uses about 0.6 GB of RAM.

## 6. First installation

1. Clone the repository: `git clone https://github.com/npstash/personal_workspace`
2. Run `setup.bat` in the clone. It gets the submodules `shared` and `vault-home`.
3. Enrol the machine into the vault. Run it in a terminal, as the account that runs the parts:

   ```bat
   shared\tools\auth\run.bat enrol zotac1
   ```

   - Keep the key passphrase in Windows Credential Manager: answer yes.
   - Type the vault passphrase. The machine is then enrolled at once. Commit and push `vault-home`.
   - Without the passphrase, the result is a request. Approve it in a trusted clone:
     `run.sh approve zotac1`. Then pull `vault-home`.
   - If the key file is plain, allow only your account to read it:
     `icacls vault-home\clone.zotac1.key /inheritance:r /grant:r "%USERNAME%:R"`

4. Make sure that the vault has the entries in [sdd/DESIGN.md](sdd/DESIGN.md), section 8.6. The vault already has `Voice Code server API 01` and `Voice Code server TLS 01`. Add the two tokens by hand:

   - `Discord bot voice_code 01`, secret `token`: the token of the Discord bot.
   - `Claude Code voice_code 01`, secret `token`: the output of `claude setup-token`.

   In the Discord Developer Portal, turn on the Message Content intent of the bot.
   Invite the bot to the Discord server. Open `https://discord.com/oauth2/authorize?client_id=<application ID>&scope=bot&permissions=3214400` and select the server. The permissions are View Channels, Send Messages, Add Reactions, Read Message History, Connect and Speak. If the channels are private, give the bot access to them.
5. Write the configuration of each part:
   - `projects\voice_code\components\claude_code_server\config\config.yaml`: `claude.repo_path` and the listen address.
   - `projects\voice_code\components\discord_voice_code\config\config.yaml`: `server.url`. The Discord IDs are already in the committed file.
6. Start the Claude server with its `run.bat`. It reads its TLS key from the vault. The certificate is already in the clone.
7. Start the voice client with its `run.bat`. The launcher installs Pycord from the pinned archive with `install_pycord.py`. The downloader gets the models at the first start.

## 7. Start at boot

Task Scheduler starts the Claude server and the voice client at boot, also when nobody logs in ([sdd/DESIGN.md](sdd/DESIGN.md), section 9.2).

- To register the two tasks, run `install_tasks.bat` of the component `common`. It shows the tasks before it registers them.
- To remove the tasks, run `remove_tasks.bat` of the component `common`.
- Run both scripts by hand, only when you decide.

## 8. Test the server connection

The command-line mode of the voice client tests the connection to the server without Discord and without audio ([sdd/SRS.md](sdd/SRS.md), UI-04).

1. In `projects\voice_code\components\discord_voice_code`, run `run.bat cli`.
2. Type a command and push Enter. The tool prints the events of the server.

You can also type a command in the text channel in Discord ([sdd/SRS.md](sdd/SRS.md), section 2.1).
