$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Architecture = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()

switch ($Architecture) {
    "x64"   { $ArchName = "x86_64"; $UvTarget = "x86_64-pc-windows-msvc" }
    "arm64" { $ArchName = "aarch64"; $UvTarget = "aarch64-pc-windows-msvc" }
    default { throw "Unsupported Windows architecture: $Architecture. This portable build supports 64-bit Intel/AMD and ARM64 Windows." }
}

$Runtime = Join-Path $Root ".portable-runtime\windows-$ArchName"
$UvFolder = Join-Path $Runtime "uv-download"
$UvZip = Join-Path $Runtime "uv.zip"
$UvExe = Join-Path $Runtime "uv.exe"

New-Item -ItemType Directory -Force -Path $Runtime, $UvFolder | Out-Null
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime "python"
$env:UV_CACHE_DIR = Join-Path $Runtime "cache"

# Give slow or unstable connections more time and retries when downloading Python.
$env:UV_HTTP_TIMEOUT = "180"
$env:UV_HTTP_RETRIES = "5"

if (-not (Test-Path $UvExe)) {
    Write-Host "Downloading the small setup utility..."
    Invoke-WebRequest -Uri "https://github.com/astral-sh/uv/releases/latest/download/uv-$UvTarget.zip" -OutFile $UvZip
    Expand-Archive -Path $UvZip -DestinationPath $UvFolder -Force
    $FoundUv = Get-ChildItem -Path $UvFolder -Filter "uv.exe" -Recurse | Select-Object -First 1
    if (-not $FoundUv) { throw "Could not find uv.exe in the downloaded archive." }
    Copy-Item $FoundUv.FullName $UvExe -Force
}

Write-Host "Installing a private Python runtime on this USB drive..."
$PythonInstalled = $false
for ($Attempt = 1; $Attempt -le 3; $Attempt++) {
    Write-Host "Python download/install attempt $Attempt of 3..."
    & $UvExe python install --reinstall 3.12
    if ($LASTEXITCODE -eq 0) {
        $PythonInstalled = $true
        break
    }

    if ($Attempt -lt 3) {
        $WaitSeconds = 15 * $Attempt
        Write-Warning "Python installation did not complete. Retrying in $WaitSeconds seconds. This can happen when the download is interrupted."
        Start-Sleep -Seconds $WaitSeconds
    }
}

if (-not $PythonInstalled) {
    throw "Python runtime installation failed after 3 attempts. Check your internet connection and run setup again; the installer now uses longer download timeouts and retries."
}

Write-Host "Preparing the app libraries on this USB drive..."
& $UvExe run --python 3.12 --with-requirements (Join-Path $Root "requirements.txt") -- streamlit --version
if ($LASTEXITCODE -ne 0) { throw "Library installation failed." }

Write-Host ""
Write-Host "Portable setup is complete for this Windows computer."
Write-Host "You can now use START_APP_WINDOWS.bat."
