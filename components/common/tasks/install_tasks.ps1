# Register the two Voice Code tasks in Task Scheduler (DESIGN.md, section 9.2).
# Each task starts the launcher of one part at boot, also when nobody logs in.
# Run this script by hand. It shows the tasks and asks before it registers them.
$ErrorActionPreference = 'Stop'

$components = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$parts = @(
    @{ Name = 'Voice Code - Claude server'; Folder = Join-Path $components 'claude_code_server' },
    @{ Name = 'Voice Code - voice client';  Folder = Join-Path $components 'discord_voice_code' }
)
$account = "$env:USERDOMAIN\$env:USERNAME"

Write-Host 'These tasks will be registered:'
foreach ($part in $parts) {
    Write-Host ''
    Write-Host "  Task:     $($part.Name)"
    Write-Host "  Trigger:  at system start"
    Write-Host "  Program:  cmd.exe /c `"$($part.Folder)\run.bat`""
    Write-Host "  Folder:   $($part.Folder)"
    Write-Host "  Account:  $account (runs also when nobody logs in)"
    Write-Host "  Limits:   no time limit, runs on battery power"
}
Write-Host ''
$answer = Read-Host 'Register these tasks? Type yes to continue'
if ($answer -ne 'yes') {
    Write-Host 'Nothing was registered.'
    exit 0
}

$credential = Get-Credential -UserName $account -Message 'The password of the account that runs the tasks'
$password = $credential.GetNetworkCredential().Password

foreach ($part in $parts) {
    $action = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"$($part.Folder)\run.bat`"" -WorkingDirectory $part.Folder
    $trigger = New-ScheduledTaskTrigger -AtStartup
    $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $part.Name -Action $action -Trigger $trigger -Settings $settings `
        -User $account -Password $password -RunLevel Limited -Force | Out-Null
    Write-Host "Registered: $($part.Name)"
}
