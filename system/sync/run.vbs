' Starts sync.ps1 with no window at all (window style 0 = hidden, no flash).
' Used by the scheduled task; nothing to click or see.
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
cmd = "powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File """ & here & "\sync.ps1"""
CreateObject("WScript.Shell").Run cmd, 0, False
