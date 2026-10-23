# deployment

The changes to Windows on zotac1 for Voice Code, and how to undo them. For the installation steps, see [INSTRUCTIONS.md](../INSTRUCTIONS.md).

| File | Contents |
| --- | --- |
| [os_changes.md](os_changes.md) | Each change to the OS: done, planned and optional. |
| [recovery.md](recovery.md) | How to undo each change. |
| [services.ps1](services.ps1) | The services to disable, and their start type before the change. |
| [reduce_memory.ps1](reduce_memory.ps1) | Disable the services and group the rest into fewer `svchost` processes. |
| [recovery.ps1](recovery.ps1) | Undo `reduce_memory.ps1`. |
| [celeron/](celeron/README.md) | Model library wheels built for the Celeron N4100, without AVX. |

Run the scripts by hand in an elevated PowerShell:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\reduce_memory.ps1
```
