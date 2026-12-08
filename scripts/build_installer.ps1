$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
Set-Location -LiteralPath $projectRoot

$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Missing .venv; install dependencies from README first' }
& $python -m scripts.make_icon
if ($LASTEXITCODE -ne 0) { throw 'Icon generation failed' }

& $python -m PyInstaller --noconfirm --clean --windowed --onedir --name RoiLookStudio --icon assets\app.ico --add-data 'assets/demo:assets/demo' --collect-all mediapipe.tasks.c launcher.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed' }
$mediaPipeBinary = Join-Path $projectRoot 'dist\RoiLookStudio\_internal\mediapipe\tasks\c\libmediapipe.dll'
if (-not (Test-Path -LiteralPath $mediaPipeBinary)) { throw 'Missing dynamic MediaPipe library in frozen app' }
& $python -m scripts.packaged_smoke
if ($LASTEXITCODE -ne 0) { throw 'Frozen app smoke test failed; installer was not created' }

$iscc = Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe'
if (-not (Test-Path -LiteralPath $iscc)) {
    $iscc = 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe'
}
if (-not (Test-Path -LiteralPath $iscc)) { throw 'Inno Setup 6 (ISCC.exe) missing' }
& $iscc 'installer\RoiLookStudio.iss'
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed' }

Get-Item 'dist\installer\RoiLookStudio-Setup-0.4.1.exe' | Select-Object FullName,Length
