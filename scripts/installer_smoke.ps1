param([switch]$SimulateUpgrade)
$ErrorActionPreference = 'Stop'
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$installDir = [System.IO.Path]::GetFullPath((Join-Path $projectRoot 'demo-output\installer-test'))
if (-not $installDir.StartsWith($projectRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw 'Install test path must be inside the workspace'
}
Set-Location -LiteralPath $projectRoot
$setup = Join-Path $projectRoot 'dist\installer\RoiLookStudio-Setup-0.4.1.exe'
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $setup)) { throw 'Setup executable missing' }

try {
    if ($SimulateUpgrade) {
        $oldSetup = Join-Path $projectRoot 'dist\installer\RoiLookStudio-Setup-0.1.0.exe'
        if (-not (Test-Path -LiteralPath $oldSetup)) { throw 'Previous installer missing' }
        $oldInstaller = Start-Process -FilePath $oldSetup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', "/DIR=`"$installDir`"") -Wait -PassThru -WindowStyle Hidden
        if ($oldInstaller.ExitCode -ne 0) { throw "Previous install failed: $($oldInstaller.ExitCode)" }
        $missingDll = [System.IO.Path]::GetFullPath((Join-Path $installDir '_internal\mediapipe\tasks\c\libmediapipe.dll'))
        if (-not $missingDll.StartsWith($installDir + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw 'Test DLL path is outside the install directory'
        }
        Remove-Item -LiteralPath $missingDll -ErrorAction SilentlyContinue
    }
    $installer = Start-Process -FilePath $setup -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/NOICONS', "/DIR=`"$installDir`"") -Wait -PassThru -WindowStyle Hidden
    if ($installer.ExitCode -ne 0) { throw "Install failed: $($installer.ExitCode)" }
    $exe = Join-Path $installDir 'RoiLookStudio.exe'
    if (-not (Test-Path -LiteralPath $exe)) { throw 'Installed executable missing' }
    & $python -m scripts.packaged_smoke $exe
    if ($LASTEXITCODE -ne 0) { throw 'Installed app smoke test failed' }
} finally {
    $uninstaller = Join-Path $installDir 'unins000.exe'
    if (Test-Path -LiteralPath $uninstaller) {
        $removal = Start-Process -FilePath $uninstaller -ArgumentList @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART') -Wait -PassThru -WindowStyle Hidden
        if ($removal.ExitCode -ne 0) { throw "Uninstall failed: $($removal.ExitCode)" }
    }
}
