H2O Galaxy sync connector (runs on the admin PC)
================================================

What it does
  Reads selected Galaxy tables (READ ONLY) with SQL*Plus and pushes the rows to
  the H2O cloud over HTTPS. It never writes to Galaxy and never touches C:\MGS.

Files
  sync.ps1            Main script (read -> push). Run hourly by a scheduled task.
  setup.ps1           One-time setup: encrypts the token, writes config.json, adds the task.
  config.sample.json  Template config (cloud URL, SQL*Plus path, Oracle user/TNS, jobs).
  config.json         Your real config (created by setup; edit paths if needed).
  queries\*.sql       Read-only SELECTs, one per synced table.
  token.dat           The secret token, encrypted with Windows DPAPI (this user, this PC only).
  out\                Temp CSV folder; files are deleted right after each push.
  sync.log            Run log.

Security
  - token.dat is DPAPI-encrypted: unreadable on any other PC or by any other user.
  - The Oracle password is read locally from its existing file at run time; it is
    never logged and never sent to the cloud.
  - All traffic to the cloud is HTTPS.
  - Access is READ ONLY (SET TRANSACTION READ ONLY + ROLLBACK): it cannot change Galaxy.

Install
  1) Copy this folder to:  D:\Pharmacy_Operations\Galaxy data\sync\
  2) In PowerShell:        powershell -ExecutionPolicy Bypass -File setup.ps1
     (paste the secret token when asked)
  3) Test:                 powershell -File sync.ps1 -DryRun     (reads only, no push)
     Then real run:        powershell -File sync.ps1
