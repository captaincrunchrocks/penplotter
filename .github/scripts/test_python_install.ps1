# End-to-end test of the Python install on a real Windows machine (CI only).
# Builds the package, runs the setup script, checks the shortcut and starts the app (simulator).
$ErrorActionPreference = "Stop"
python packaging/make_source_zip.py dist-py
python dist-py/A5Plotter-setup.py --yes
if ($LASTEXITCODE -ne 0) { Write-Error "Setup failed"; exit 1 }

$root = Join-Path $env:LOCALAPPDATA "A5 Plotter (Python)"
$lnkPath = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\A5 Plotter.lnk"
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($lnkPath)
"Shortcut target: $($lnk.TargetPath)"
"Shortcut args:   $($lnk.Arguments)"
"Shortcut dir:    $($lnk.WorkingDirectory)"
if ($lnk.TargetPath -ne (Join-Path $root "venv\Scripts\pythonw.exe")) { Write-Error "Shortcut target is wrong"; exit 1 }
if ($lnk.Arguments -notlike "*A5Plotter.pyw*") { Write-Error "Shortcut arguments are wrong"; exit 1 }

$log = Join-Path $env:USERPROFILE "plotter-data\logs\plotter.log"
Remove-Item $log -ErrorAction SilentlyContinue
$p = Start-Process (Join-Path $root "venv\Scripts\python.exe") -ArgumentList "`"$root\A5Plotter.pyw`"", "--sim", "--browser" -PassThru
Start-Sleep -Seconds 12
Get-Content $log -ErrorAction SilentlyContinue
$alive = -not $p.HasExited
Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
if (-not $alive) { Write-Error "The installed app exited early"; exit 1 }
if (-not (Select-String -Path $log -Pattern "Connected: Grbl 1.1h" -Quiet)) { Write-Error "App did not start the simulator"; exit 1 }
"Python install OK"
