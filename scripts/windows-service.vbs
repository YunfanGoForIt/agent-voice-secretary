Option Explicit

Dim shell, fso, root, python, main
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(fso.GetParentFolderName(WScript.ScriptFullName))
python = WScript.Arguments(0)
main = root & "\main.py"
shell.CurrentDirectory = root
shell.Environment("PROCESS")("SECRETARY_SERVICE_MODE") = "background"
shell.Run """" & python & """ """" & main & """ run", 0, False
