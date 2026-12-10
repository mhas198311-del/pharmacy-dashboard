Pharmacy data sync (runs on the admin PC)
=========================================

What it does
  Reads selected tables from the pharmacy program (READ ONLY) with SQL*Plus and
  pushes the rows to the cloud over HTTPS. It never writes to the pharmacy program,
  never touches C:\MGS, and leaves no data on this PC (temp files are deleted).

Files
  sync.ps1            Main script (read -> push). Run hourly by the "Pharmacy Sync" task.
  run.vbs             Starts sync.ps1 with no window (used by the task).
  setup.ps1           One-time setup: makes the cloud key, encrypts it, adds the task.
  config.json         Paths + the list of tables (jobs).
  queries\*.sql       Read-only SELECTs, one per table.
  token.dat           The cloud key, encrypted with Windows DPAPI (this user, this PC only).
  out\                Temp folder; emptied before and after every run.
  sync.log            Run log (times, row counts, durations - no data).

Setup / re-setup
  powershell -ExecutionPolicy Bypass -File setup.ps1
Manual run
  powershell -ExecutionPolicy Bypass -File sync.ps1
