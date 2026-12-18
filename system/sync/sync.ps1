# Pharmacy data sync - READ ONLY.
# Reads the tables listed in config.json with SQL*Plus ("PMS@GALAXY", password piped
# from tools\pms_password.txt, never read or shown here). Every query runs READ ONLY
# and ROLLBACKs. Rows are pushed to the cloud over HTTPS. Nothing is written to the
# pharmacy program; nothing under C:\MGS is touched; no data is left on this PC.
# Since 18-12 only new/changed rows are sent (the cloud keeps a fingerprint of each
# row); if the cloud's list can't be read, the whole table is sent as before.
# The cloud key is read from token.dat (Windows DPAPI, this user on this PC only).
[CmdletBinding()]
param(
  [string]$ConfigPath,     # defaults to config.json next to this script
  [switch]$DryRun          # read + count rows but do not POST
)
$ErrorActionPreference = "Stop"
# $PSScriptRoot can be empty in a param() default on Windows PowerShell 5.1.
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Definition }
if (-not $ConfigPath) { $ConfigPath = Join-Path $here "config.json" }
$log = Join-Path $here "sync.log"
function Log($m){ $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m
                  Add-Content -Path $log -Value $line -Encoding UTF8; Write-Host $line }

$cfg = $null
function Clear-Out {   # no data stays on this PC: drop every temp CSV / SQL*Plus log
  if ($cfg -and (Test-Path $cfg.outDir)) {
    Get-ChildItem -Path $cfg.outDir -File -ErrorAction SilentlyContinue |
      Remove-Item -Force -ErrorAction SilentlyContinue
  }
}

try {
  $cfg = Get-Content -Raw -Path $ConfigPath | ConvertFrom-Json
  if (-not (Test-Path $cfg.outDir)) { New-Item -ItemType Directory -Path $cfg.outDir | Out-Null }
  Clear-Out
  $base = $cfg.cloudBase.TrimEnd('/')

  # --- cloud key: decrypt from DPAPI (never logged, never written to disk) ---
  $token = $null
  if (-not $DryRun) {
    $tokFile = Join-Path $here "token.dat"
    if (-not (Test-Path $tokFile)) { throw "token.dat missing - run setup.ps1 first." }
    $sec  = ((Get-Content -Raw -Path $tokFile).Trim()) | ConvertTo-SecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }
  $hdr = @{ "X-Sync-Token" = $token }

  # --- SQL*Plus environment (password stays in its own file) ---
  $env:PATH      = "{0};{1}" -f $cfg.instantClient, $env:PATH
  $env:TNS_ADMIN = $cfg.tnsAdmin
  $env:NLS_LANG  = $cfg.nlsLang
  $sqlplus = Join-Path $cfg.instantClient "sqlplus.exe"

  # --- wake the cloud (it can sleep when idle; the first hit may take ~1 min) ---
  if (-not $DryRun) {
    for ($w = 1; $w -le 20; $w++) {
      try { Invoke-WebRequest -Uri "$base/login" -TimeoutSec 60 -UseBasicParsing | Out-Null; break }
      catch { Log ("  waking cloud ({0}) ..." -f $w); Start-Sleep -Seconds 5 }
    }
  }

  $pushedAny = $false
  foreach ($job in $cfg.jobs) {
    $sqlFile = Join-Path $here $job.sql
    $csv     = Join-Path $cfg.outDir ("{0}.csv" -f $job.table)
    $splog   = Join-Path $cfg.outDir ("{0}.sqlplus.log" -f $job.table)

    # ---- read (READ ONLY) ----
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $cmd = '"{0}" -S -L {1} "@{2}" "{3}" < "{4}" > "{5}" 2>&1' -f `
           $sqlplus, $cfg.connect, $sqlFile, $csv, $cfg.passwordFile, $splog
    & cmd.exe /c $cmd | Out-Null
    if (-not (Test-Path $csv)) {
      $tail = if (Test-Path $splog) { (Get-Content $splog -Tail 6) -join " | " } else { "(no log)" }
      throw ("no output for {0}: {1}" -f $job.table, $tail)
    }
    $rows  = @(Import-Csv -Path $csv -Header $job.columns -Encoding UTF8 |
               Where-Object { $_.($job.columns[0]) -ne $null -and $_.($job.columns[0]).Trim() -ne "" })
    Remove-Item $csv, $splog -Force -ErrorAction SilentlyContinue   # data off the disk now
    $readSec = [Math]::Round($sw.Elapsed.TotalSeconds, 1)
    $count = $rows.Count
    Log ("{0}: {1} rows read ({2}s)" -f $job.table, $count, $readSec)
    if ($DryRun -or $count -eq 0) { continue }

    # ---- only what changed (18-12): the cloud lists what it holds (row key ->
    #      fingerprint); we send new/changed rows and the keys that are gone.
    #      If that list can't be read, the whole table is sent as before. ----
    $sw.Restart()
    $uri = "{0}/ingest/{1}" -f $base, $job.table
    $held = New-Object 'System.Collections.Generic.Dictionary[string,string]'   # case-sensitive keys
    $delta = $false
    try {
      $hr = Invoke-WebRequest -Uri ("{0}/hashes" -f $uri) -Headers $hdr -TimeoutSec 120 -UseBasicParsing
      $text = [Text.Encoding]::UTF8.GetString($hr.RawContentStream.ToArray())
      foreach ($line in $text.Split([char]10)) {
        if ($line.Length -eq 0) { continue }
        $p = $line.Split([char]9)
        $held[$p[0]] = $(if ($p.Count -gt 1) { $p[1] } else { "" })
      }
      $delta = $true
    } catch { Log ("  whole table ({0})" -f $_.Exception.Message) }
    $md5 = [Security.Cryptography.MD5]::Create()
    $utf8 = New-Object Text.UTF8Encoding($false)
    $keyCols = @($job.key)
    $seenKeys = New-Object 'System.Collections.Generic.HashSet[string]'
    $toSend = New-Object System.Collections.ArrayList
    foreach ($r in $rows) {
      $vals = @(foreach ($c in $job.columns) { [string]$r.$c })
      $h = [BitConverter]::ToString($md5.ComputeHash($utf8.GetBytes(($vals -join [string][char]31)))).Replace("-", "").ToLower()
      $rk = @(foreach ($k in $keyCols) { [string]$r.$k }) -join "|"
      if ($rk.Length -gt 160) { $rk = $rk.Substring(0, 160) }
      [void]$seenKeys.Add($rk)
      $old = $null
      if (-not $delta -or -not $held.TryGetValue($rk, [ref]$old) -or $old -ne $h) {
        $r | Add-Member -NotePropertyName "_h" -NotePropertyValue $h -Force
        [void]$toSend.Add($r)
      }
    }
    $gone = New-Object System.Collections.ArrayList
    if ($delta) { foreach ($k in $held.Keys) { if (-not $seenKeys.Contains($k)) { [void]$gone.Add($k) } } }
    $hashSec = [Math]::Round($sw.Elapsed.TotalSeconds, 1)

    # ---- push in batches (each batch retried; the server can restart mid-run) ----
    $sw.Restart()
    $sendCount = $toSend.Count
    $sent = 0; $since = $null
    for ($i = 0; $i -lt $sendCount; $i += $cfg.batchSize) {
      $slice = @($toSend[$i..([Math]::Min($i + $cfg.batchSize - 1, $sendCount - 1))])
      $body  = @{ key = $job.key; rows = $slice } | ConvertTo-Json -Depth 5 -Compress
      $body  = [Text.Encoding]::UTF8.GetBytes($body)
      $resp = $null
      for ($try = 1; $try -le 4; $try++) {
        try {
          $resp = Invoke-RestMethod -Uri $uri -Method Post -Body $body `
                  -ContentType "application/json; charset=utf-8" -Headers $hdr -TimeoutSec 120
          break
        } catch {
          if ($try -eq 4) { throw }
          Log ("  retry {0} ({1})" -f $try, $_.Exception.Message); Start-Sleep -Seconds ($try * 5)
        }
      }
      if (-not $since) { $since = $resp.at }
      $sent += [int]$resp.rows
    }
    $pushSec = [Math]::Round($sw.Elapsed.TotalSeconds, 1)

    # ---- finish: one log line on the server (time, rows, duration) + drop rows
    #      that no longer exist in the pharmacy program ----
    if ($delta) {
      $fin = @{ mode = "delta"; rows = $count; changed = $sent; gone = @($gone.ToArray())
                note = ("read {0}s, compare {1}s, upload {2}s" -f $readSec, $hashSec, $pushSec) } | ConvertTo-Json -Compress -Depth 3
    } else {
      $fin = @{ rows = $sent; since = $since
                note = ("read {0}s, upload {1}s" -f $readSec, $pushSec) } | ConvertTo-Json -Compress
    }
    $fin = [Text.Encoding]::UTF8.GetBytes($fin)
    $fr = Invoke-RestMethod -Uri ("{0}/finish" -f $uri) -Method Post -Body $fin `
          -ContentType "application/json; charset=utf-8" -Headers $hdr -TimeoutSec 120
    Log ("  {0} of {1} rows sent ({2}s), {3} old rows removed" -f $sent, $count, $pushSec, $fr.pruned)
    $pushedAny = $true
  }

  # The one-time key file from setup is only needed until the cloud has the key.
  $keyFile = Join-Path $here "cloud_key.txt"
  if ($pushedAny -and (Test-Path $keyFile)) { Remove-Item $keyFile -Force }
  Log "done."
  exit 0
}
catch {
  Log ("ERROR: {0}" -f $_.Exception.Message)
  exit 1
}
finally {
  Clear-Out
}
