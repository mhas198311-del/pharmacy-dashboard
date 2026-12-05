# H2O Galaxy sync - READ ONLY.
# Mirrors the existing RUN.bat: Instant Client + "PMS@GALAXY", password piped from
# tools\pms_password.txt (never read or shown here). Each query runs READ ONLY and
# ROLLBACKs. Rows are pushed to the cloud over HTTPS. Nothing is written to Galaxy;
# nothing under C:\MGS is touched. The cloud token is read from token.dat (DPAPI).
[CmdletBinding()]
param(
  [string]$ConfigPath,     # defaults to config.json next to this script
  [switch]$DryRun          # read + build payloads but do not POST
)
$ErrorActionPreference = "Stop"
# $PSScriptRoot can be empty in a param() default on Windows PowerShell 5.1, so
# resolve the script folder here in the body instead.
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Definition }
if (-not $ConfigPath) { $ConfigPath = Join-Path $here "config.json" }
$log  = Join-Path $here "sync.log"
function Log($m){ $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m
                  Add-Content -Path $log -Value $line -Encoding UTF8; Write-Host $line }

try {
  $cfg = Get-Content -Raw -Path $ConfigPath | ConvertFrom-Json

  # --- cloud token: decrypt from DPAPI (never logged, never written to disk) ---
  $token = $null
  if (-not $DryRun) {
    $tokFile = Join-Path $here "token.dat"
    if (-not (Test-Path $tokFile)) { throw "token.dat missing - run setup.ps1 first." }
    $sec  = ((Get-Content -Raw -Path $tokFile).Trim()) | ConvertTo-SecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }

  # --- Oracle environment, same as RUN.bat (password stays in its file) ---
  $env:PATH      = "{0};{1}" -f $cfg.instantClient, $env:PATH
  $env:TNS_ADMIN = $cfg.tnsAdmin
  $env:NLS_LANG  = $cfg.nlsLang
  $sqlplus = Join-Path $cfg.instantClient "sqlplus.exe"
  if (-not (Test-Path $cfg.outDir)) { New-Item -ItemType Directory -Path $cfg.outDir | Out-Null }

  # --- warm up the cloud (free tier sleeps when idle; the first hit can take ~1 min) ---
  if (-not $DryRun) {
    $wake = "{0}/login" -f $cfg.cloudBase.TrimEnd('/')
    for ($w = 1; $w -le 20; $w++) {
      try { Invoke-WebRequest -Uri $wake -TimeoutSec 60 -UseBasicParsing | Out-Null; break }
      catch { Log ("  waking cloud ({0}) ..." -f $w); Start-Sleep -Seconds 5 }
    }
  }

  foreach ($job in $cfg.jobs) {
    $sqlFile = Join-Path $here $job.sql
    $csv     = Join-Path $cfg.outDir ("{0}.csv" -f $job.table)
    if (Test-Path $csv) { Remove-Item $csv -Force }

    Log ("read {0} ..." -f $job.table)
    # password is piped from its file (as RUN.bat does); it is never shown here.
    # SQL*Plus stdout/stderr go to a per-table log so real Oracle errors are visible.
    $splog = Join-Path $cfg.outDir ("{0}.sqlplus.log" -f $job.table)
    $cmd = '"{0}" -S -L {1} "@{2}" "{3}" < "{4}" > "{5}" 2>&1' -f `
           $sqlplus, $cfg.connect, $sqlFile, $csv, $cfg.passwordFile, $splog
    & cmd.exe /c $cmd | Out-Null
    if (-not (Test-Path $csv)) {
      $tail = if (Test-Path $splog) { (Get-Content $splog -Tail 8) -join " | " } else { "(no log)" }
      throw ("SQL*Plus produced no output for {0}: {1}" -f $job.table, $tail)
    }

    $rows  = Import-Csv -Path $csv -Header $job.columns -Encoding UTF8 |
             Where-Object { $_.($job.columns[0]) -ne $null -and $_.($job.columns[0]).Trim() -ne "" }
    $count = @($rows).Count
    Log ("  {0} rows read" -f $count)
    if ($DryRun) { continue }

    # --- push in batches ---
    $uri  = "{0}/ingest/{1}" -f $cfg.cloudBase.TrimEnd('/'), $job.table
    $sent = 0
    for ($i = 0; $i -lt $count; $i += $cfg.batchSize) {
      $slice = $rows[$i..([Math]::Min($i + $cfg.batchSize - 1, $count - 1))]
      $body  = @{ key = $job.key; note = "scheduled"; rows = $slice } | ConvertTo-Json -Depth 5 -Compress
      # retry each batch: a sleeping/restarting free-tier server can drop one mid-flight
      $resp = $null
      for ($try = 1; $try -le 4; $try++) {
        try {
          $resp = Invoke-RestMethod -Uri $uri -Method Post -Body $body `
                  -ContentType "application/json; charset=utf-8" `
                  -Headers @{ "X-Sync-Token" = $token } -TimeoutSec 120
          break
        } catch {
          if ($try -eq 4) { throw }
          Log ("  batch retry {0} ({1})" -f $try, $_.Exception.Message); Start-Sleep -Seconds ($try * 5)
        }
      }
      $sent += [int]$resp.rows
    }
    Log ("  {0} rows pushed to cloud" -f $sent)
    Remove-Item $csv -Force  # don't leave data on disk
  }
  Log "done."
  exit 0
}
catch {
  Log ("ERROR: {0}" -f $_.Exception.Message)
  exit 1
}
