[CmdletBinding()]
param(
    [ValidateSet("Start", "Stop", "Status", "Update")]
    [string]$Action = "Status"
)

$installer = Join-Path $PSScriptRoot "install.ps1"
if (-not (Test-Path $installer)) {
    throw "Não encontrei o instalador em $PSScriptRoot."
}
if ($Action -eq "Update") {
    & $installer -Action Update
    exit $LASTEXITCODE
}

$taskName = "WackieBot"
switch ($Action) {
    "Start" {
        Start-ScheduledTask -TaskName $taskName
        Write-Host "Wackie Bot iniciado."
    }
    "Stop" {
        Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
        Write-Host "Wackie Bot parado."
    }
    "Status" {
        Get-ScheduledTask -TaskName $taskName | Get-ScheduledTaskInfo | Select-Object TaskName, LastRunTime, LastTaskResult
    }
}

