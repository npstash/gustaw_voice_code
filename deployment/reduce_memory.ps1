#Requires -RunAsAdministrator
# Reduce the memory use of zotac1: changes S1 and S2 in os_changes.md.
# Run this script by hand in an elevated PowerShell. recovery.ps1 undoes the changes.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'services.ps1')

Write-Host 'These services will be stopped and disabled:'
$VoiceCodeServices.Keys | ForEach-Object { Write-Host "  $_" }
Write-Host "SvcHostSplitThresholdInKB will be set to $SplitThresholdNewKB (applies after a restart)."
if ((Read-Host 'Continue? Type yes') -ne 'yes') { Write-Host 'Nothing was changed.'; exit 0 }

foreach ($name in $VoiceCodeServices.Keys) {
    $key = Join-Path $ServicesKey $name
    if (-not (Test-Path $key)) { Write-Host "Not present: $name"; continue }
    try {
        Set-ItemProperty $key -Name Start -Value 4
    } catch {
        Write-Warning "Not changed: $name ($($_.Exception.Message))"
        continue
    }
    Get-Service -Name $name, "${name}_*" -ErrorAction SilentlyContinue |
        Stop-Service -Force -ErrorAction SilentlyContinue
    Write-Host "Disabled: $name"
}
Set-ItemProperty $ControlKey -Name SvcHostSplitThresholdInKB -Value $SplitThresholdNewKB -Type DWord
Write-Host 'Done. Restart Windows to group the services into fewer svchost processes.'
