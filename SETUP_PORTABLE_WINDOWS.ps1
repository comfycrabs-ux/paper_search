$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Architecture = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()

switch ($Architecture) {
    "x64"   { $ArchName = "x86_64"; $UvTarget = "x86_64-pc-windows-msvc" }
    "arm64" { $ArchName = "aarch64"; $UvTarget = "aarch64-pc-windows-msvc" }
    default { throw "Unsupported Windows architecture: $Architecture. This portable build supports 64-bit Intel/AMD and ARM64 Windows." }
}

# Use the last regular binary release in the Python 3.12 series. Later 3.12
# releases are security-only and the newest standalone builds may be less stable
# to fetch from some networks.
$PythonVersion = "3.12.10"

$Runtime = Join-Path $Root ".portable-runtime\windows-$ArchName"
$UvFolder = Join-Path $Runtime "uv-download"
$UvZip = Join-Path $Runtime "uv.zip"
$UvExe = Join-Path $Runtime "uv.exe"

New-Item -ItemType Directory -Force -Path $Runtime, $UvFolder | Out-Null
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime "python"
$env:UV_CACHE_DIR = Join-Path $Runtime "cache"

# Increase download timeouts and retries for slower connections.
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

Write-Host "Installing private Python $PythonVersion runtime on this USB drive..."
$PythonInstalled = $false
for ($Attempt = 1; $Attempt -le 3; $Attempt++) {
    Write-Host "Python download/install attempt $Attempt of 3..."

    # Clear uv's cache between attempts to discard any incomplete archive.
    if ($Attempt -gt 1) {
        Write-Host "Clearing the download cache before retrying..."
        & $UvExe cache clean
        if ($LASTEXITCODE -ne 0) { Write-Warning "Cache cleanup reported a problem; continuing with retry." }
    }

    & $UvExe python install --reinstall $PythonVersion
    if ($LASTEXITCODE -eq 0) {
        $PythonInstalled = $true
        break
    }

    if ($Attempt -lt 3) {
        $WaitSeconds = 20 * $Attempt
        Write-Warning "Python installation did not complete. Retrying in $WaitSeconds seconds."
        Start-Sleep -Seconds $WaitSeconds
    }
}

if (-not $PythonInstalled) {
    throw "Python runtime installation failed after 3 attempts. The download is timing out repeatedly; please try setup on a more stable connection or at a different time."
}

Write-Host "Preparing the app libraries on this USB drive..."
& $UvExe run --python $PythonVersion --with-requirements (Join-Path $Root "requirements.txt") -- streamlit --version
if ($LASTEXITCODE -ne 0) { throw "Library installation failed." }

Write-Host ""
Write-Host "Portable setup is complete for this Windows computer."
Write-Host "You can now use START_APP_WINDOWS.bat."
