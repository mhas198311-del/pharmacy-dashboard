# H2O Galaxy sync - READ ONLY.
# Reads selected Galaxy tables with SQL*Plus (SET TRANSACTION READ ONLY + ROLLBACK),
# then pushes rows to the cloud over HTTPS. It never writes to Galaxy and never
# touches C:\MGS. The secret token is read from token.dat (DPAPI, this user only).
[CmdletBinding()]
param(
  [string]$ConfigPath = (Join-Path $PSScriptRoot "config.json"),
  [switch]$DryRun     # read + build payloads but do not POST
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$log  = Join-Path $here "sync.log"
function Log($m){ $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m
                  Add-Content -Path $log -Value $line -Encoding UTF8; Write-Host $line }

try {
  $cfg = Get-Content -Raw -Path $ConfigPath | ConvertFrom-Json

  # --- secret token: decrypt from DPAPI (never logged, never written to disk) ---
  $token = $null
  if (-not $DryRun) {
    $tokFile = Join-Path $here "token.dat"
    if (-not (Test-Path $tokFile)) { throw "token.dat missing - run setup.ps1 first." }
    $sec   = Get-Content -Raw -Path $tokFile | ConvertTo-SecureString
    $bstr  = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  }

  # --- Oracle password read locally at runtime; never printed or sent ---
  $pw = (Get-Content -Raw -Path $cfg.passwordFile).Trim()
  $connect = "{0}/{1}@{2}" -f $cfg.oracleUser, $pw, $cfg.tnsAlias
  $env:NLS_LANG = ".AL32UTF8"
  if (-not (Test-Path $cfg.outDir)) { New-Item -ItemType Directory -Path $cfg.outDir | Out-Null }

  foreach ($job in $cfg.jobs) {
    $sqlFile = Join-Path $here $job.sql
    $csv     = Join-Path $cfg.outDir ("{0}.csv" -f $job.table)
    if (Test-Path $csv) { Remove-Item $csv -Force }

    Log ("read {0} ..." -f $job.table)
    # -S silent, -L no reconnect; pass csv path as &1 to the SQL
    & $cfg.sqlplus -S -L $connect "@$sqlFile" "$csv" | Out-Null
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $csv)) { throw ("SQL*Plus failed for {0}" -f $job.table) }

    $rows = Import-Csv -Path $csv -Encoding UTF8
    $count = @($rows).Count
    Log ("  {0} rows read" -f $count)

    if ($DryRun) { continue }

    # --- push in batches ---
    $uri = "{0}/ingest/{1}" -f $cfg.cloudBase.TrimEnd('/'), $job.table
    $sent = 0
    for ($i = 0; $i -lt $count; $i += $cfg.batchSize) {
      $slice = $rows[$i..([Math]::Min($i + $cfg.batchSize - 1, $count - 1))]
      $body  = @{ key = $job.key; note = "scheduled"; rows = $slice } | ConvertTo-Json -Depth 5 -Compress
      $resp  = Invoke-RestMethod -Uri $uri -Method Post -Body $body `
               -ContentType "application/json; charset=utf-8" `
               -Headers @{ "X-Sync-Token" = $token } -TimeoutSec 120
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
