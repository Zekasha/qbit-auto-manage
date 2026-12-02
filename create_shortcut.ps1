$ErrorActionPreference = 'Stop'

$base = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $base '.venv\Scripts\pythonw.exe'
$tray = Join-Path $base 'tray.py'
$shortcutPath = Join-Path $base 'qBit-AutoManager.lnk'

if (-not (Test-Path -LiteralPath $pythonw)) {
    Write-Error "pythonw.exe not found at $pythonw. Run setup.bat first."
}
if (-not (Test-Path -LiteralPath $tray)) {
    Write-Error "tray.py not found at $tray"
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = '"' + $tray + '"'
$shortcut.WorkingDirectory = $base
$shortcut.Description = 'qBit-AutoManager'
$shortcut.WindowStyle = 7  # minimized; pythonw has no window anyway
$shortcut.Save()

Write-Host "Shortcut created: $shortcutPath"
