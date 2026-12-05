[CmdletBinding()]
param(
    [ValidateSet("Install", "Update", "Start", "Stop", "Status")]
    [string]$Action = "Install",
    [string]$Repository = $(if ($env:WACKIE_REPOSITORY) { $env:WACKIE_REPOSITORY } else { "IgorJFS/Wackie-Bot" })
)

$ErrorActionPreference = "Stop"
$TaskName = "WackieBot"
$AppDir = Join-Path $env:LOCALAPPDATA "WackieBot"
$VenvPython = Join-Path $AppDir ".venv\Scripts\python.exe"
$BotScript = Join-Path $AppDir "wackie_bot.py"
$ConfigPath = Join-Path $AppDir "config.json"
$CredentialService = "WackieBot"
$CredentialUser = "discord_bot_token"

function Get-LocalPython {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    $hasPython313 = $false
    if ($launcher) {
        & $launcher.Source -3.13 -c "import sys" 2>$null
        $hasPython313 = ($LASTEXITCODE -eq 0)
    }
    if (-not $hasPython313) {
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if (-not $winget) {
            throw "Instale o Python 3.13 e o Windows Package Manager (winget), depois execute novamente."
        }
        winget install --exact --id Python.Python.3.13 --scope user --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar o Python 3.13." }
        $env:PATH = @(
            [Environment]::GetEnvironmentVariable("Path", "Machine"),
            [Environment]::GetEnvironmentVariable("Path", "User")
        ) -join ";"
        $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
        if (-not $launcher) {
            foreach ($candidate in @(
                (Join-Path $env:LOCALAPPDATA "Programs\Python\Launcher\py.exe"),
                (Join-Path $env:WINDIR "py.exe")
            )) {
                if (Test-Path $candidate) { $launcher = @{ Source = $candidate }; break }
            }
        }
    }
    if (-not $launcher -or -not $launcher.Source) {
        throw "O Python foi instalado. Feche e reabra o PowerShell e execute o instalador novamente."
    }
    & $launcher.Source -3.13 -c "import sys" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "O Python 3.13 foi instalado. Feche e reabra o PowerShell e execute o instalador novamente."
    }
    return $launcher.Source
}

function Ensure-Tool([string]$Command, [string]$PackageId) {
    if (Get-Command $Command -ErrorAction SilentlyContinue) { return }
    $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Não encontrei $Command. Instale o Windows Package Manager (winget) e tente novamente."
    }
    winget install --exact --id $PackageId --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar $Command ($PackageId)." }
}

function Get-SourceDirectory {
    if ($Action -ne "Update" -and $PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "wackie_bot.py"))) {
        return $PSScriptRoot
    }
    if ([string]::IsNullOrWhiteSpace($Repository)) {
        throw "Defina o repositório público em WACKIE_REPOSITORY ou execute install.ps1 localmente."
    }
    $archiveUrl = "https://github.com/$Repository/archive/refs/heads/main.zip"
    $temporary = Join-Path ([IO.Path]::GetTempPath()) ("wackie-source-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $temporary | Out-Null
    $archive = Join-Path $temporary "source.zip"
    Invoke-WebRequest -Uri $archiveUrl -OutFile $archive
    Expand-Archive -LiteralPath $archive -DestinationPath $temporary
    $source = Get-ChildItem -Path $temporary -Directory | Select-Object -First 1
    if (-not $source -or -not (Test-Path (Join-Path $source.FullName "wackie_bot.py"))) {
        throw "O repositório não contém os arquivos do Wackie Bot."
    }
    return $source.FullName
}

function Write-TokenToCredentialManager {
    $secureToken = Read-Host "Cole o token do bot do Discord (ele ficará no Credential Manager)" -AsSecureString
    $token = [System.Net.NetworkCredential]::new("", $secureToken).Password
    if ([string]::IsNullOrWhiteSpace($token)) { throw "O token não pode ficar vazio." }
    $python = Join-Path $AppDir ".venv\Scripts\python.exe"
    $pythonCode = "import os,keyring; keyring.set_password('$CredentialService','$CredentialUser',os.environ['WACKIE_SETUP_TOKEN'])"
    try {
        $env:WACKIE_SETUP_TOKEN = $token
        & $python -c $pythonCode
        if ($LASTEXITCODE -ne 0) { throw "Não foi possível guardar o token no Credential Manager." }
    } finally {
        Remove-Item Env:WACKIE_SETUP_TOKEN -ErrorAction SilentlyContinue
        $token = $null
        $secureToken.Dispose()
    }
}

function Register-WackieTask {
    $pythonw = Join-Path $AppDir ".venv\Scripts\pythonw.exe"
    if (-not (Test-Path $pythonw)) { throw "Não encontrei pythonw.exe para executar sem janela." }
    $userId = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $taskAction = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $BotScript + '"') -WorkingDirectory $AppDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $userId
    $principal = New-ScheduledTaskPrincipal -UserId $userId -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
    Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
}

if (-not $env:LOCALAPPDATA) { throw "Este instalador requer uma sessão de usuário do Windows." }

if ($Repository -match "^OWNER/" -and (Test-Path $ConfigPath)) {
    try {
        $savedConfig = Get-Content -Raw $ConfigPath | ConvertFrom-Json
        if ($savedConfig.repository) { $Repository = [string]$savedConfig.repository }
    } catch {}
}

switch ($Action) {
    "Start" {
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "Wackie Bot iniciado em segundo plano."
        exit 0
    }
    "Stop" {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Write-Host "Wackie Bot parado."
        exit 0
    }
    "Status" {
        Get-ScheduledTask -TaskName $TaskName | Get-ScheduledTaskInfo | Select-Object TaskName, LastRunTime, LastTaskResult
        exit 0
    }
}

if ($Action -eq "Update") {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Path $AppDir -Force | Out-Null
$sourceDir = Get-SourceDirectory
foreach ($file in @("wackie_bot.py", "requirements.txt", "install.ps1", "manage.ps1")) {
    $sourceFile = Join-Path $sourceDir $file
    if (Test-Path $sourceFile) { Copy-Item -LiteralPath $sourceFile -Destination $AppDir -Force }
}

$pythonLauncher = Get-LocalPython
if (-not (Test-Path $VenvPython)) {
    & $pythonLauncher -3.13 -m venv (Join-Path $AppDir ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Não foi possível preparar o ambiente Python." }
}
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Não foi possível atualizar o pip." }
& $VenvPython -m pip install --upgrade -r (Join-Path $AppDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Não foi possível instalar as dependências Python." }

Ensure-Tool "ffmpeg.exe" "Gyan.FFmpeg.Shared"
Ensure-Tool "deno.exe" "DenoLand.Deno"
$env:PATH = @(
    [Environment]::GetEnvironmentVariable("Path", "Machine"),
    [Environment]::GetEnvironmentVariable("Path", "User")
) -join ";"

$config = @{}
if (Test-Path $ConfigPath) {
    try {
        $savedConfig = Get-Content -Raw $ConfigPath | ConvertFrom-Json
        $config = @{
            cookie_browser = $savedConfig.cookie_browser
            repository = $savedConfig.repository
        }
    } catch { $config = @{} }
}
if (-not $config.ContainsKey("cookie_browser") -or ($config.cookie_browser -eq $null -and $Action -eq "Install")) {
    $browser = Read-Host "Navegador para usar sua sessão (Firefox, Edge, Chrome ou nenhum)"
    switch ($browser.Trim().ToLowerInvariant()) {
        "edge" { $config.cookie_browser = "edge" }
        "chrome" { $config.cookie_browser = "chrome" }
        "firefox" { $config.cookie_browser = "firefox" }
        default { $config.cookie_browser = $null }
    }
}
$config.repository = $Repository
$config | ConvertTo-Json | Set-Content -LiteralPath $ConfigPath -Encoding utf8

$savedToken = & $VenvPython -c "import keyring; print('yes' if keyring.get_password('$CredentialService','$CredentialUser') else 'no')"
if ($savedToken.Trim() -ne "yes") {
    Write-TokenToCredentialManager
} elseif ($Action -eq "Install") {
    $replace = Read-Host "Já existe um token local. Deseja substituí-lo? (s/N)"
    if ($replace.Trim().ToLowerInvariant() -eq "s") { Write-TokenToCredentialManager }
}

Register-WackieTask
Start-ScheduledTask -TaskName $TaskName
Write-Host "Instalação concluída. O bot iniciou oculto e também iniciará ao entrar no Windows."
Write-Host "Gerenciamento disponível em $AppDir\manage.ps1"

