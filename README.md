# Script Panel

A hidden panel on the edge of your screen that holds your email templates, case notes, call scripts and snippets.

## Start it

1. Install Python 3.10 or newer from python.org (tick "Add python.exe to PATH").
2. Double-click `run.bat`. The first run installs what it needs (a few minutes). After that it starts instantly.
3. The first time, it asks for your **agent name** and **email signature**. It never asks again; the person icon in the panel edits them.

## Use it

- Move the mouse to the right edge (the small pill), or press **Ctrl+Shift+Space**.
- Click where you want to write (CSP, Teams, anywhere), then pick a script. The panel shows "Text goes into ..." so you can see the target.
- Fill every blank. The button stays disabled ("Fill in N more") until all are filled.
- Case notes, call scripts and snippets are pasted at your cursor. Your clipboard is restored afterwards.
- Email scripts open a **new Outlook draft** with To, CC, Subject and body filled in. You review it and press Send. The app never sends anything. To is blank every time; CC is optional.
- The trash icon deletes a script and offers Undo for a few seconds.
- Tray icon (bottom right): Start with Windows, move the panel to the left edge, solid background, Quit.

## Make an .exe (optional)

Run `run.bat` once, then `build_exe.bat`. The result is `dist\ScriptPanel\ScriptPanel.exe`.

## Where things are stored

`%APPDATA%\ScriptPanel\data.json` holds your scripts, name, signature and settings. `scriptpanel.log` in the same folder records problems. A damaged data file is renamed to `data.json.corrupt-...` instead of being overwritten.

## Notes

- Drafts use classic Outlook. If it is not available (for example the new Outlook), the app opens an `.eml` draft in your default mail app instead.
- If the panel looks black or boxy, choose "Solid background" in the tray menu and restart.
