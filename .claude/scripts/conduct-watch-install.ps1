# Registers the scheduled task that runs conduct_watch.py every ten minutes while the owner is signed in. The owner
# runs it, from the main checkout; a second run replaces the task, and -DryRun prints it and registers nothing:
#   powershell -NoProfile -ExecutionPolicy Bypass -File .claude/scripts/conduct-watch-install.ps1
# To remove it: Unregister-ScheduledTask -TaskName BlueprintConductWatch
param([switch]$DryRun)
$ErrorActionPreference = 'Stop'

$name = 'BlueprintConductWatch'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
# A linked worktree's .git is a file, and the worktree is removed once its branch lands, the task's script with it.
if (-not (Test-Path -LiteralPath (Join-Path $root '.git') -PathType Container)) {
    [Console]::Error.WriteLine("refused: $root is not the main checkout")
    exit 2
}

# pyw is the py launcher without a console, so no window opens every ten minutes.
$script = Join-Path $PSScriptRoot 'conduct_watch.py'
$action = New-ScheduledTaskAction -Execute 'pyw.exe' -Argument "-3.12 `"$script`" --root `"$root`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

if ($DryRun) {
    "task: $name"
    "run: $($action.Execute) $($action.Arguments)"
    "every: $($trigger.Repetition.Interval)"
    exit 0
}
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
"registered: $name"
