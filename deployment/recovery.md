# Recovery

How to undo each change in [os_changes.md](os_changes.md). Use an elevated PowerShell. Restart Windows at the end.

## Services and svchost grouping (S1, S2)

Run [recovery.ps1](recovery.ps1):

```powershell
cd C:\storage\repo\personal_workspace-voice-code-impl\projects\voice_code\deployment
powershell -NoProfile -ExecutionPolicy Bypass -File .\recovery.ps1
```

The script sets each service in [services.ps1](services.ps1) back to its old start type, starts the automatic services and sets `SvcHostSplitThresholdInKB` back to the Windows default (`0x380000`). Then restart Windows.

If the repository is not available, set the values by hand. The old values are in `services.ps1` on GitHub. For example:

```powershell
Set-ItemProperty HKLM:\SYSTEM\CurrentControlSet\Services\WSearch -Name Start -Value 2
```

## Startup apps (S3)

Task Manager, Startup: enable the apps again.

## TeamViewer (S4)

```powershell
Set-Service TeamViewer -StartupType Automatic
Start-Service TeamViewer
```

## Defender (D1, D2, D3)

1. D3 only: start in Safe Mode (`msconfig`, Boot, Safe boot). In `HKLM\SYSTEM\CurrentControlSet\Services`, set `Start` back to the values that you wrote in `os_changes.md`. The Windows defaults are: `WinDefend` 2, `WdNisSvc` 3, `WdNisDrv` 3, `WdFilter` 0, `WdBoot` 0. Turn Safe boot off. Restart.
2. D2: `Set-MpPreference -DisableRealtimeMonitoring $false`
3. D1: Windows Security, Virus and threat protection settings, Tamper Protection on.

## Power (P1, P2)

```bat
powercfg /change standby-timeout-ac 30
powercfg /hibernate on
```

## Scheduled tasks (T1)

Run [remove_tasks.bat](../components/common/tasks/remove_tasks.bat).

## Firewall rule (N1)

```powershell
Remove-NetFirewallRule -DisplayName "Voice Code server"
```

## Software (I1 to I4)

Keep the software. If necessary, remove it in Settings, Apps. Without the Visual C++ Redistributable (I3), the bot cannot speak. Without the Build Tools (I4), `run.bat native` cannot build the model libraries.
