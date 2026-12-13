Dim WinScriptHost
Set WinScriptHost = CreateObject("Wscript.Shell")

Dim scriptdir
scriptdir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)

WinScriptHost.Run Chr(34) & scriptdir & "\watchdog.bat" & Chr(34), 0

Set WinScriptHost = Nothing
