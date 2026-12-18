# Fingerprint device -> cloud (READ ONLY on the device).
# Reads the attendance log of the ZKTeco UA300 on the pharmacy network (TCP 4370,
# the same protocol its own PC software uses) and sends the last 14 days of punches
# to the cloud as sync table FP_LOG. It never clears, changes or writes anything
# on the device. The cloud key is read from token.dat like sync.ps1.
#   powershell -ExecutionPolicy Bypass -File fp_pull.ps1 -Test     (read + show, send nothing)
#   powershell -ExecutionPolicy Bypass -File fp_pull.ps1 -Install  (hidden task: every minute + at logon)
# Each run sends only when there is a new punch (state in fp_state.txt), so
# a punch shows in the app within about a minute.
[CmdletBinding()]
param(
  [string]$Ip = "192.168.1.10",
  [int]$Port = 4370,
  [int]$Days = 14,
  [string]$Branch = "H2O",      # Pharmacity PC: -Branch Pharmacity (same numbers on two devices never mix)
  [switch]$Test,
  [switch]$Install
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $here) { $here = Split-Path -Parent $MyInvocation.MyCommand.Definition }
$log = Join-Path $here "sync.log"
function Log($m){ $line = "{0}  FP  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m
                  Add-Content -Path $log -Value $line -Encoding UTF8; Write-Host $line }

$bf = Join-Path $here "fp_branch.txt"     # -Install -Branch X remembers the branch for the hidden task
if (-not $PSBoundParameters.ContainsKey("Branch") -and (Test-Path $bf)) { $Branch = (Get-Content -Raw $bf).Trim() }
if ($Install) {
  Set-Content -Path $bf -Value $Branch
  $act = New-ScheduledTaskAction -Execute "wscript.exe" -WorkingDirectory $here `
         -Argument ('"{0}"' -f (Join-Path $here "fp_run.vbs"))
  $min = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) `
         -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
  $set = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
         -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
  Register-ScheduledTask -TaskName "Pharmacy Fingerprint" -Action $act `
    -Trigger @($min, (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME)) -Settings $set -Force `
    -Description "Fingerprint punches to the H2O app (read-only, every minute)" | Out-Null
  Write-Host "OK - fingerprint task installed (every minute)."; return
}

# ---- ZK protocol (as in the open pyzk library) ----
$CMD_CONNECT = 1000; $CMD_EXIT = 1001; $CMD_ACK_OK = 2000; $CMD_ACK_UNAUTH = 2005
$CMD_PREPARE_DATA = 1500; $CMD_DATA = 1501; $CMD_FREE_DATA = 1502
$CMD_DATA_WRRQ = 1503; $CMD_DATA_RDY = 1504; $CMD_ATTLOG_RRQ = 13; $CMD_GET_FREE_SIZES = 50; $CMD_USERTEMP_RRQ = 9
$script:session = 0; $script:reply = 65534

function Checksum([byte[]]$p) {
  $c = 0; $i = 0
  while ($i + 1 -lt $p.Length) { $c += [BitConverter]::ToUInt16($p, $i); if ($c -gt 65535) { $c -= 65535 }; $i += 2 }
  if ($i -lt $p.Length) { $c += $p[$p.Length - 1] }
  while ($c -gt 65535) { $c -= 65535 }
  $c = (-bnot $c) -band 0xFFFF
  return [uint16]$c
}
function Send($stream, [int]$cmd, [byte[]]$data) {
  $script:reply = $script:reply + 1; if ($script:reply -ge 65535) { $script:reply -= 65535 }
  if (-not $data) { $data = [byte[]]@() }
  $h = New-Object byte[] (8 + $data.Length)
  [BitConverter]::GetBytes([uint16]$cmd).CopyTo($h, 0)
  [BitConverter]::GetBytes([uint16]$script:session).CopyTo($h, 4)
  [BitConverter]::GetBytes([uint16]$script:reply).CopyTo($h, 6)
  $data.CopyTo($h, 8)
  [BitConverter]::GetBytes((Checksum $h)).CopyTo($h, 2)
  $top = New-Object byte[] 8
  $top[0] = 0x50; $top[1] = 0x50; $top[2] = 0x82; $top[3] = 0x7d
  [BitConverter]::GetBytes([uint32]$h.Length).CopyTo($top, 4)
  $stream.Write($top, 0, 8); $stream.Write($h, 0, $h.Length)
}
function ReadN($stream, [int]$n) {
  $b = New-Object byte[] $n; $got = 0
  while ($got -lt $n) { $r = $stream.Read($b, $got, $n - $got); if ($r -le 0) { throw "device closed the connection" }; $got += $r }
  return ,$b
}
function Recv($stream) {   # one frame: @{cmd; session; data}
  $top = ReadN $stream 8
  $len = [BitConverter]::ToUInt32($top, 4)
  $p = ReadN $stream $len
  $d = New-Object byte[] ($len - 8); [Array]::Copy($p, 8, $d, 0, $len - 8)
  return @{ cmd = [BitConverter]::ToUInt16($p, 0); session = [BitConverter]::ToUInt16($p, 4); data = $d }
}
function ReadChunk($stream, [int]$start, [int]$size) {
  $q = New-Object byte[] 8
  [BitConverter]::GetBytes([int32]$start).CopyTo($q, 0); [BitConverter]::GetBytes([int32]$size).CopyTo($q, 4)
  Send $stream $CMD_DATA_RDY $q
  $ms = New-Object IO.MemoryStream
  while ($ms.Length -lt $size) {
    $f = Recv $stream
    if ($f.cmd -eq $CMD_DATA) { $ms.Write($f.data, 0, $f.data.Length) }
    elseif ($f.cmd -eq $CMD_ACK_OK -and $ms.Length -ge $size) { break }
  }
  if ($ms.Length -ge $size) { try { $null = Recv $stream } catch {} }   # trailing ACK_OK
  return ,$ms.ToArray()
}
function ReadBuffer($stream, [int]$cmd, [int]$fct) {   # whole table from the device (read only)
  $q = New-Object byte[] 11; $q[0] = 1
  [BitConverter]::GetBytes([int16]$cmd).CopyTo($q, 1); [BitConverter]::GetBytes([int32]$fct).CopyTo($q, 3)
  Send $stream $CMD_DATA_WRRQ $q
  $f = Recv $stream
  if ($f.cmd -eq $CMD_DATA) { return ,$f.data }
  $size = [BitConverter]::ToInt32($f.data, 1)
  $ms = New-Object IO.MemoryStream; $pos = 0
  while ($pos -lt $size) {
    $n = [math]::Min(0xFFC0, $size - $pos)
    $c = ReadChunk $stream $pos $n; $ms.Write($c, 0, $c.Length); $pos += $n
  }
  Send $stream $CMD_FREE_DATA $null; $null = Recv $stream
  return ,$ms.ToArray()
}
function DecodeTime([uint32]$t) {
  $s = $t % 60; $t = [math]::Floor($t / 60); $mi = $t % 60; $t = [math]::Floor($t / 60)
  $h = $t % 24; $t = [math]::Floor($t / 24); $d = $t % 31 + 1; $t = [math]::Floor($t / 31)
  $mo = $t % 12 + 1; $y = [math]::Floor($t / 12) + 2000
  return "{0:0000}-{1:00}-{2:00} {3:00}:{4:00}:{5:00}" -f $y, $mo, $d, $h, $mi, $s
}

$client = $null
try {
  $client = New-Object Net.Sockets.TcpClient
  $client.ReceiveTimeout = 15000; $client.SendTimeout = 15000
  $client.Connect($Ip, $Port)
  $st = $client.GetStream()
  Send $st $CMD_CONNECT $null
  $f = Recv $st
  if ($f.cmd -eq $CMD_ACK_UNAUTH) { throw "the device has a communication password (Comm Key); tell Claude" }
  if ($f.cmd -ne $CMD_ACK_OK) { throw "device refused the connection ($($f.cmd))" }
  $script:session = $f.session

  # how many punches are stored (to know the record size)
  Send $st $CMD_GET_FREE_SIZES $null
  $f = Recv $st
  $records = if ($f.data.Length -ge 36) { [BitConverter]::ToInt32($f.data, 32) } else { 0 }

  $nusers = if ($f.data.Length -ge 20) { [BitConverter]::ToInt32($f.data, 16) } else { 0 }
  $ubuf = ReadBuffer $st $CMD_USERTEMP_RRQ 5      # user list (names)
  $buf  = ReadBuffer $st $CMD_ATTLOG_RRQ 0        # attendance log
  Send $st $CMD_EXIT $null

  $total = [BitConverter]::ToInt32($buf, 0); $body = 4
  if ($records -le 0) { throw "device reported no punches" }
  $rs = [int]($total / $records)
  $since = (Get-Date).AddDays(-$Days).ToString("yyyy-MM-dd")
  $rows = New-Object Collections.ArrayList
  for ($o = $body; $o + $rs -le $body + $total; $o += $rs) {
    if ($rs -eq 40) {
      $uid = [Text.Encoding]::ASCII.GetString($buf, $o + 2, 24).Trim([char]0).Trim()
      $ts  = DecodeTime ([BitConverter]::ToUInt32($buf, $o + 27))
    } elseif ($rs -eq 16) {
      $uid = [string][BitConverter]::ToUInt32($buf, $o)
      $ts  = DecodeTime ([BitConverter]::ToUInt32($buf, $o + 4))
    } else {
      $uid = [string][BitConverter]::ToUInt16($buf, $o)
      $ts  = DecodeTime ([BitConverter]::ToUInt32($buf, $o + 4))
    }
    if ($ts.Substring(0, 10) -ge $since) { [void]$rows.Add(@{ BRANCH = $Branch; USER_ID = $uid; TS = $ts }) }
  }
  $people = New-Object Collections.ArrayList     # device user number -> name
  $ut = [BitConverter]::ToInt32($ubuf, 0)
  $us = if ($nusers -gt 0) { [int]($ut / $nusers) } else { 72 }
  for ($o = 4; $o + $us -le 4 + $ut; $o += $us) {
    if ($us -eq 72) { $nm = [Text.Encoding]::UTF8.GetString($ubuf, $o + 11, 24); $id = [Text.Encoding]::ASCII.GetString($ubuf, $o + 48, 24) }
    else { $nm = [Text.Encoding]::UTF8.GetString($ubuf, $o + 8, 8); $id = [string][BitConverter]::ToUInt32($ubuf, $o + 24) }
    $id = $id.Split([char]0)[0].Trim(); if ($id) { [void]$people.Add(@{ BRANCH = $Branch; USER_ID = $id; NAME = $nm.Split([char]0)[0].Trim() }) }
  }
  $state = "{0}|{1}|{2}" -f $records, $people.Count, (($rows | Select-Object -Last 1).TS)
  $stf = Join-Path $here "fp_state.txt"
  if ($Test) {
    Log ("read {0} punches ({1}-byte records), {2} in the last {3} days; {4} users" -f $records, $rs, $rows.Count, $Days, $people.Count)
    $people | ForEach-Object { Write-Host ("  user {0} = {1}" -f $_.USER_ID, $_.NAME) }
    $rows | Select-Object -Last 8 | ForEach-Object { Write-Host ("  punch {0}  {1}" -f $_.USER_ID, $_.TS) }; return
  }
  if ((Test-Path $stf) -and ((Get-Content -Raw $stf).Trim() -eq $state)) { return }   # nothing new

  # ---- send (same cloud key and address as sync.ps1) ----
  $cfg = Get-Content -Raw -Path (Join-Path $here "config.json") | ConvertFrom-Json
  $base = $cfg.cloudBase.TrimEnd('/')
  $sec  = ((Get-Content -Raw -Path (Join-Path $here "token.dat")).Trim()) | ConvertTo-SecureString
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
  $hdr  = @{ "X-Sync-Token" = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
  [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
  $ub = @{ key = @("BRANCH", "USER_ID"); rows = $people } | ConvertTo-Json -Depth 4 -Compress
  Invoke-RestMethod -Method Post -Uri "$base/ingest/FP_USER" -Headers $hdr -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes($ub)) -TimeoutSec 60 | Out-Null
  $body = @{ key = @("BRANCH", "USER_ID", "TS"); rows = $rows } | ConvertTo-Json -Depth 4 -Compress
  Invoke-RestMethod -Method Post -Uri "$base/ingest/FP_LOG" -Headers $hdr -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 120 | Out-Null
  $fin = @{ rows = $rows.Count; since = $since; note = "fingerprint device" } | ConvertTo-Json -Compress
  Invoke-RestMethod -Method Post -Uri "$base/ingest/FP_LOG/finish" -Headers $hdr -ContentType "application/json" `
    -Body $fin -TimeoutSec 120 | Out-Null
  Set-Content -Path $stf -Value $state
  Log ("sent {0} punches, {1} users" -f $rows.Count, $people.Count)
} catch {
  Log ("ERROR {0}" -f $_.Exception.Message)
} finally {
  if ($client) { $client.Close() }
}
