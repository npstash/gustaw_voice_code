# Changes to the OS of zotac1

This file lists each change to Windows on zotac1 for Voice Code: done, planned and optional. To undo a change, see [recovery.md](recovery.md). For the machine, see [DESIGN.md](../sdd/DESIGN.md), section 9.1.

Status values: **Done** (the change is on the machine), **Planned** (do it at bring-up), **Optional** (do it only if necessary), **Not planned**.

Update this file when you make a change. Write the date.

## Software

| ID | Change | Status | How |
| --- | --- | --- | --- |
| I1 | Python 3.12 or later on the `PATH` | Done. Python 3.14 is at `C:\Program Files\Python314`. The `py` launcher is not installed. | Python installer or `winget install -e --id Python.Python.3.12` |
| I2 | Git for Windows | Done | `winget install -e --id Git.Git` |
| I3 | Microsoft Visual C++ Redistributable x64 | Done 2026-10-07. Piper loads its voice. | `winget install -e --id Microsoft.VCRedist.2015+.x64`, in an administrator prompt. `onnxruntime` (Piper) needs it. |
| I4 | Microsoft C++ Build Tools | Done 2026-10-07. Necessary: the prebuilt Whisper library stops with an illegal instruction on the N4100. The wheels built with it are in [celeron/](celeron/README.md). | [INSTRUCTIONS.md](../INSTRUCTIONS.md), sections 2.4 and 4 |

## Microsoft Defender

| ID | Change | Status | How |
| --- | --- | --- | --- |
| D1 | Tamper Protection off | Done. Seen off on 2026-10-07. | Windows Security, Virus and threat protection settings |
| D2 | Real-time protection off | Done. Seen off on 2026-10-07. Windows can turn it on again after some time or after a restart. | Windows Security, or `Set-MpPreference -DisableRealtimeMonitoring $true` |
| D3 | Defender services off (`MsMpEng.exe` does not start) | Not planned. It needs Safe Mode, and NoMachine and the Claude link do not work in Safe Mode. | In Safe Mode, set `Start` = 4 for `WinDefend`, `WdNisSvc`, `WdNisDrv`, `WdFilter` and `WdBoot` in `HKLM\SYSTEM\CurrentControlSet\Services`. Write the old values here first. A Defender platform update can undo this. |

## Memory

| ID | Change | Status | How |
| --- | --- | --- | --- |
| S1 | Stop and disable the services in [services.ps1](services.ps1) | Planned | [reduce_memory.ps1](reduce_memory.ps1), elevated PowerShell |
| S2 | `HKLM\SYSTEM\CurrentControlSet\Control\SvcHostSplitThresholdInKB` = `0x800000`, so Windows groups services into fewer `svchost` processes | Planned. Applies after a restart. | [reduce_memory.ps1](reduce_memory.ps1) |
| S3 | Disable the startup apps Steam, Discord, Firefox autostart and OneDriveSetup | Planned | Task Manager, Startup |
| S4 | Disable the TeamViewer service. NoMachine stays for remote access. | Optional | `Set-Service TeamViewer -StartupType Disabled`, then quit TeamViewer |
| S5 | Close the Claude desktop app in normal use. It uses about 0.6 GB. | Optional. A linked Claude session needs the app. | Quit the app. Disable its startup entry in Task Manager. |

These services stay on: network (DHCP, DNS, `WlanSvc`, firewall, `IKEEXT`), `FDResPub` and `fdPHost` (network discovery), audio, Task Scheduler, Windows Update, `esifsvc` (CPU thermal control), `LanmanServer` (file sharing).

## Power and updates

| ID | Change | Status | How |
| --- | --- | --- | --- |
| P1 | No sleep on AC power | Planned | `powercfg /change standby-timeout-ac 0` |
| P2 | No hibernation | Planned | `powercfg /hibernate off` |
| P3 | Active hours of Windows Update | Planned | Settings, Update and Security, Change active hours |

## Start at boot and network

| ID | Change | Status | How |
| --- | --- | --- | --- |
| T1 | Two scheduled tasks that start the Claude server and the voice client at boot | Planned | [install_tasks.bat](../components/common/tasks/install_tasks.bat) |
| N1 | Windows Firewall rule for the server port (38443) | Not planned. Necessary only for a client on another machine. | `New-NetFirewallRule -DisplayName "Voice Code server" -Direction Inbound -Protocol TCP -LocalPort 38443 -Action Allow` |
