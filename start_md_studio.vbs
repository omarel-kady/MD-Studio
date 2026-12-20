' Starts MD Studio without a console window and opens the page when the
' server is actually answering (the launcher waits for /api/health itself).
Option Explicit
Dim fso, shell, here, pythonw, launcher
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = fso.BuildPath(here, ".venv\Scripts\pythonw.exe")
launcher = fso.BuildPath(here, "launcher.py")

If Not fso.FileExists(pythonw) Then
    MsgBox "MD Studio is not installed yet." & vbCrLf & vbCrLf & _
           "Run install.bat first.", vbExclamation, "MD Studio"
    WScript.Quit 1
End If

shell.CurrentDirectory = here
shell.Run """" & pythonw & """ """ & launcher & """ --open", 0, False
