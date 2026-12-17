' Starts fp_pull.ps1 with no window (used by the every-minute "Pharmacy Fingerprint" task).
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & here & "\fp_pull.ps1"""
CreateObject("WScript.Shell").Run cmd, 0, False
