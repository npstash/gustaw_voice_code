#Requires -RunAsAdministrator
# Undo reduce_memory.ps1: changes S1 and S2 in os_changes.md. See recovery.md for the other changes.
# Run this script by hand in an elevated PowerShell.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'services.ps1')

foreach ($name in $VoiceCodeServices.Keys) {
    $key = Join-Path $ServicesKey $name
    if (-not (Test-Path $key)) { Write-Host "Not present: $name"; continue }
    $start = $VoiceCodeServices[$name]
    try {
        Set-ItemProperty $key -Name Start -Value $start
    } catch {
        Write-Warning "Not changed: $name ($($_.Exception.Message))"
        continue
    }
    if ($start -eq 2) {
        Get-Service -Name $name, "${name}_*" -ErrorAction SilentlyContinue |
            Start-Service -ErrorAction SilentlyContinue
    }
    Write-Host "Restored: $name (Start = $start)"
}
Set-ItemProperty $ControlKey -Name SvcHostSplitThresholdInKB -Value $SplitThresholdDefaultKB -Type DWord
Write-Host 'Done. Restart Windows. Per-user services and the svchost grouping return after the restart.'
