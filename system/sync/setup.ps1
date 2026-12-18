# Pharmacy data sync - one-time setup (run once, as the user who stays logged in).
# 1) Creates config.json from the sample if missing.
# 2) Makes a NEW cloud key (or uses -Token), stores it encrypted with Windows DPAPI
#    (readable only by THIS user on THIS PC) and leaves a one-time copy in
#    cloud_key.txt so it can be set on the cloud; sync.ps1 deletes that copy after
#    the first successful upload.
# 3) Registers a hidden scheduled task: at logon + every hour. No window, icon or
#    shortcut. Replaces the old "H2O Galaxy Sync" task if it exists.
param([string]$Token)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Definition }

# --- config.json ---
$cfgPath = Join-Path $here "config.json"
if (-not (Test-Path $cfgPath)) { Copy-Item (Join-Path $here "config.sample.json") $cfgPath }

# --- cloud key -> DPAPI ---
if (-not $Token) {
  $bytes = New-Object byte[] 32
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
  $Token = ([Convert]::ToBase64String($bytes)).TrimEnd('=').Replace('+','-').Replace('/','_')
  Set-Content -Path (Join-Path $here "cloud_key.txt") -Value $Token -Encoding ASCII -NoNewline
}
$sec = ConvertTo-SecureString $Token -AsPlainText -Force
ConvertFrom-SecureString $sec | Set-Content -Path (Join-Path $here "token.dat") -Encoding ASCII
$Token = $null

# --- hidden scheduled task: at logon + hourly ---
foreach ($old in @("H2O Galaxy Sync", "Pharmacy Sync")) {
  if (Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $old -Confirm:$false
  }
}
$act  = New-ScheduledTaskAction -Execute "wscript.exe" `
        -Argument ('"{0}"' -f (Join-Path $here "run.vbs")) -WorkingDirectory $here
$hourly = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(10) `
          -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$logon  = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set  = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 45)
Register-ScheduledTask -TaskName "Pharmacy Sync" -Action $act -Trigger @($hourly, $logon) `
        -Settings $set -Description "Pharmacy data sync (read-only, hourly)" | Out-Null
Write-Host ""
Write-Host "OK - setup done. The sync starts by itself in 10 minutes, then every hour."
