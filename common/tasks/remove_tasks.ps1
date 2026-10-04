# Remove the two Voice Code tasks from Task Scheduler (DESIGN.md, section 19.3).
# Run this script by hand. It does not stop a part that runs now.
$ErrorActionPreference = 'Stop'
$names = @('Voice Code - Claude server', 'Voice Code - voice client')
foreach ($name in $names) {
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "Removed: $name"
    } else {
        Write-Host "Not registered: $name"
    }
}
