# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Réglages de Windows de l'installateur EXE (installation express, lot E4a, étape 563 ; cahier § 7.1), lancé SANS
# fenêtre par openRemoteTRX.iss avec les droits administrateur (une seule autorisation UAC) :
#   post-install.ps1 -AppDir DOSSIER [-PrivateNetwork] [-NoSleep]   après la copie des fichiers
#   post-install.ps1 -AppDir DOSSIER -Uninstall                     avant le retrait des fichiers (garde déjà passée)
# Mêmes réglages que installer.ps1 (zip), avec le Python embarqué de l'installateur. Rien n'est envoyé au poste ;
# la station démarre toujours en réception. Compte-rendu : C:\ProgramData\trx-remote\logs\installateur.log.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$AppDir,
    [switch]$PrivateNetwork,
    [switch]$NoSleep,
    [switch]$Uninstall
)
$ErrorActionPreference = "Continue"
$TaskName = "TRX distant"
$StatsTaskName = "TRX distant - statistiques"
$FirewallGroup = "TRX distant"
$DataDir = Join-Path $env:ProgramData "trx-remote"
$Config = Join-Path $DataDir "station.toml"
$LogDir = Join-Path $DataDir "logs"
$Python = Join-Path $AppDir "python\python.exe"
$Pythonw = Join-Path $AppDir "python\pythonw.exe"
New-Item -ItemType Directory -Force -Path $DataDir, $LogDir | Out-Null

$BinDir = Join-Path $AppDir "bin"
$EnvKey = "SYSTEM\CurrentControlSet\Control\Session Manager\Environment"

# PATH du SYSTÈME (installation pour tous les comptes, dans Program Files), lu et écrit dans le registre sans
# développer les %VARIABLES% : [Environment]::GetEnvironmentVariable les remplacerait (REG_EXPAND_SZ perdu).
# Inno Setup (ChangesEnvironment=yes) prévient ensuite les programmes ouverts : un NOUVEAU terminal voit les commandes.
function Get-MachinePath {
    $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey($EnvKey)
    try { return [string]$key.GetValue("Path", "", [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames) }
    finally { $key.Close() }
}
function Set-MachinePath([string]$Value) {
    $key = [Microsoft.Win32.Registry]::LocalMachine.OpenSubKey($EnvKey, $true)
    try { $key.SetValue("Path", $Value, [Microsoft.Win32.RegistryValueKind]::ExpandString) } finally { $key.Close() }
}
function Without-BinDir([string]$PathValue) {
    return @($PathValue -split ';' | Where-Object {
        $_.Trim() -and -not [string]::Equals($_.Trim().TrimEnd('\'), $BinDir.TrimEnd('\'), [StringComparison]::OrdinalIgnoreCase)
    }) -join ';'
}

function Remove-Station {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $StatsTaskName -Confirm:$false -ErrorAction SilentlyContinue
    Get-NetFirewallRule -Group $FirewallGroup -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    $current = Get-MachinePath
    $clean = Without-BinDir $current
    if ($clean -and $clean -ne $current) { Set-MachinePath $clean }     # jamais un PATH vide
}

if ($Uninstall) {
    Start-Transcript -LiteralPath (Join-Path $LogDir "installateur.log") -Append | Out-Null
    Remove-Station
    Write-Host "tâches planifiées, règles du pare-feu et commandes (PATH) retirées ; configuration gardée dans $DataDir"
    Stop-Transcript | Out-Null
    exit 0
}

$me = "$env:USERDOMAIN\$env:USERNAME"

# 1. Dossier de la configuration : station.toml contient les empreintes des mots de passe.
# Droits posés sur le DOSSIER seul (par le SID du compte : un nom « AzureAD\… » n'est pas toujours compris), puis tout
# son contenu remis en héritage. JAMAIS « /inheritance:r … /T » : sur les fichiers déjà là, il retire les droits hérités
# sans rien remettre (liste vide : la station ne lit plus son état ; essai de l'étape 564).
$mySid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls $DataDir /inheritance:r /grant:r "*S-1-5-32-544:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" "*${mySid}:(OI)(CI)M" /C /Q | Out-Null
& icacls (Join-Path $DataDir "*") /reset /T /C /Q | Out-Null
Start-Transcript -LiteralPath (Join-Path $LogDir "installateur.log") -Append | Out-Null
Write-Host "$DataDir réservé à $me (et aux administrateurs), contenu remis en héritage"

# 2. Pare-feu : réseaux PRIVÉS seulement, jamais « Public ».
Get-NetFirewallRule -Group $FirewallGroup -ErrorAction SilentlyContinue | Remove-NetFirewallRule
$port = 8443
if (Test-Path -LiteralPath $Config) {
    $match = Select-String -LiteralPath $Config -Pattern '^\s*gateway_port\s*=\s*(\d+)' | Select-Object -First 1
    if ($match) { $port = [int]$match.Matches[0].Groups[1].Value }
}
foreach ($program in @($Python, $Pythonw)) {
    New-NetFirewallRule -DisplayName "openRemoteTRX ($([IO.Path]::GetFileName($program)))" -Group $FirewallGroup `
        -Direction Inbound -Action Allow -Program $program -Profile Private | Out-Null
}
New-NetFirewallRule -DisplayName "openRemoteTRX (page web, port $port)" -Group $FirewallGroup -Direction Inbound `
    -Action Allow -Protocol TCP -LocalPort $port -Profile Private | Out-Null
Write-Host "pare-feu : entrées autorisées sur les réseaux privés (port $port et audio WebRTC)"

# 3. Réseau de la maison en profil Privé (case cochée par l'opérateur) : seulement le réseau de la route par défaut.
if ($PrivateNetwork) {
    $index = (Get-NetRoute -DestinationPrefix "0.0.0.0/0" -ErrorAction SilentlyContinue |
              Sort-Object RouteMetric | Select-Object -First 1).InterfaceIndex
    if ($index) {
        Get-NetConnectionProfile -InterfaceIndex $index -ErrorAction SilentlyContinue |
            Where-Object { $_.NetworkCategory -eq "Public" } |
            ForEach-Object { Set-NetConnectionProfile -InterfaceIndex $index -NetworkCategory Private; Write-Host "réseau « $($_.Name) » passé en profil Privé" }
    }
}

# 4. Pas de veille sur secteur (case cochée par l'opérateur) ; la batterie garde son réglage.
if ($NoSleep) {
    & powercfg /change standby-timeout-ac 0
    & powercfg /change hibernate-timeout-ac 0
    Write-Host "veille sur secteur désactivée"
}

# 5. Démarrage de la station à l'ouverture de session (tâche planifiée, sans fenêtre) et statistiques d'usage.
$action = New-ScheduledTaskAction -Execute $Pythonw -WorkingDirectory $DataDir `
    -Argument "-m trxstation.supervisor.main --config `"$Config`" --log-dir `"$LogDir`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $me -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description "Station openRemoteTRX : superviseur, rigctld et passerelle (sans fenêtre). Journaux : $LogDir" -Force | Out-Null
$statsAction = New-ScheduledTaskAction -Execute $Pythonw -WorkingDirectory $DataDir `
    -Argument "-m trxstation.stats.send --config `"$Config`" --log-dir `"$LogDir`""
$statsTrigger = New-ScheduledTaskTrigger -AtLogOn -User $me
$statsTrigger.Delay = "PT5M"
$statsTrigger.Repetition = (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 15)).Repetition
$statsSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $StatsTaskName -Action $statsAction -Trigger $statsTrigger -Settings $statsSettings `
    -Principal $principal -Description "openRemoteTRX : statistiques d'usage (pays, poste, version, temps d'émission ; jamais d'indicatif)" `
    -Force | Out-Null
Write-Host "station démarrée à l'ouverture de session de $me (tâche « $TaskName »)"

# 6. Commandes trx-console, trx-setup… dans le PATH du système (relais .cmd de bin\, fabriqués avec l'installateur).
if (Test-Path -LiteralPath $BinDir) {
    $current = Get-MachinePath
    $clean = Without-BinDir $current
    $wanted = if ($clean) { "$clean;$BinDir" } else { $BinDir }
    if ($wanted -ne $current) { Set-MachinePath $wanted }
    Write-Host "commandes lançables depuis un NOUVEAU terminal (dossier $BinDir ajouté au PATH du système)"
}

# 7. Vérification des modules du Python embarqué.
& $Python -c "import trxstation, aiohttp, aiortc, sounddevice, cryptography, serial; print('modules OK')"
Stop-Transcript | Out-Null
exit $LASTEXITCODE
