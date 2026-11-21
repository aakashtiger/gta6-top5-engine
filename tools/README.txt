# Windows UI helpers for the user's signed-in Chrome

These scripts drive the user's own Chrome window with ordinary OS input
(foreground, pointer, keys, screenshots). They exist because some uploads are
not possible from an agent-hosted browser: payload caps and missing sessions
are capability limits, not permission to copy cookies or tokens.

Rules:
- Act only in the user's browser session that is already signed in.
- Verify the account and each step from a screenshot before continuing.
- Paste long text by typing it (type_unicode.ps1) when a clipboard monitor
  (e.g. IDM) intercepts Ctrl+V and replaces the paste with its own dialog.
- Coordinates are per display. Re-check them with a fresh screenshot; do not
  reuse numbers from another resolution or DPI setting.

## chrome_ui.ps1

```powershell
. Y:\GTA6\tools\chrome_ui.ps1
Focus-Chrome
Click-At 960 600
Snap "Y:\GTA6\.render-temp\step.png"
```

- `Focus-Chrome` brings the first Chrome window forward.
- `Click-At X Y` moves the pointer and sends a left click.
- `Send-Keys "..."` / `Send-Text "..."` send SendKeys syntax.
- `Set-Clip "text"` puts text on the clipboard (then `Send-Keys "^v"`).
- `Snap PATH` saves a full-screen PNG.

## type_unicode.ps1

```powershell
. Y:\GTA6\tools\type_unicode.ps1
[UInput]::TypeText($text)
```

Sends real Unicode keystrokes through SendInput. Use it for descriptions that
contain URLs when a clipboard monitor would hijack the paste. Newlines are sent
as Enter, so multi-line captions keep their layout.
