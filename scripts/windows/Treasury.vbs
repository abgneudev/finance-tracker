' Treasury launcher: double-click to open the finance app. No terminal needed.
' It starts ft-web inside WSL in the background (hidden), waits for it,
' then opens the page in its own app window. Closing the window stops the server.

Const DISTRO = "Ubuntu-24.04"
Const PROJECT = "/home/abhinav_work/projects/finance-tracker"
Const URL = "http://localhost:8000"

Set sh = CreateObject("WScript.Shell")

' 1. start the server, hidden (0 = no window). If it's already running, it just exits.
sh.Run "wsl.exe -d " & DISTRO & " --cd " & PROJECT & " -- .venv/bin/ft-web --app", 0, False

' 2. wait until it answers (WSL can take a few seconds to wake up)
ready = False
For i = 1 To 40
  On Error Resume Next
  Set http = CreateObject("MSXML2.ServerXMLHTTP.6.0")
  http.Open "GET", URL & "/api/stamp", False
  http.Send
  If Err.Number = 0 Then
    If http.Status = 200 Then ready = True
  End If
  On Error GoTo 0
  If ready Then Exit For
  WScript.Sleep 500
Next

If Not ready Then
  MsgBox "Treasury didn't start. Open Ubuntu and run:" & vbCrLf & vbCrLf & _
         "cd " & PROJECT & vbCrLf & ".venv/bin/ft-web" & vbCrLf & vbCrLf & _
         "to see the error.", vbExclamation, "Treasury"
  WScript.Quit
End If

' 3. open it as an app window (no tabs or address bar)
sh.Run "cmd /c start """" chrome --app=" & URL, 0, False
