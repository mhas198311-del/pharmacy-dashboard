# H2O Galaxy sync - one-time setup (run once on this PC, as the user who stays logged in).
# 1) Encrypts the secret token with Windows DPAPI (readable only by THIS user on THIS PC).
# 2) Creates config.json from the sample if missing.
# 3) Registers an hourly scheduled task to run the read-only sync.
param([string]$Token)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Definition }

# --- config.json ---
$cfgPath = Join-Path $here "config.json"
if (-not (Test-Path $cfgPath)) {
  Copy-Item (Join-Path $here "config.sample.json") $cfgPath
  Write-Host "Created config.json - edit it if your paths differ, then re-run."
}

# --- token -> DPAPI ---
if (-not $Token) {
  $sec = Read-Host "Paste the sync secret token" -AsSecureString
} else {
  $sec = ConvertTo-SecureString $Token -AsPlainText -Force
}
# ConvertFrom-SecureString uses DPAPI (current user) by default -> can't be read elsewhere.
ConvertFrom-SecureString $sec | Set-Content -Path (Join-Path $here "token.dat") -Encoding ASCII
Write-Host "token.dat written (encrypted, this user only)."

# --- scheduled task: hourly ---
$ps      = (Get-Command powershell.exe).Source
$script  = Join-Path $here "sync.ps1"
$action  = "`"$ps`" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`""
schtasks /Create /F /TN "H2O Galaxy Sync" /SC HOURLY /TR $action | Out-Null
Write-Host "Scheduled task 'H2O Galaxy Sync' created (hourly)."
Write-Host "Setup done. Test now with:  powershell -File `"$script`" -DryRun"
