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
$Venv = Join-Path $Runtime "venv"

New-Item -ItemType Directory -Force -Path $Runtime, $UvFolder | Out-Null
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Runtime "python"
$env:UV_CACHE_DIR = Join-Path $Runtime "cache"

if (-not (Test-Path $UvExe)) {
    Write-Host "Downloading the small setup utility..."
    Invoke-WebRequest -Uri "https://github.com/astral-sh/uv/releases/latest/download/uv-$UvTarget.zip" -OutFile $UvZip
    Expand-Archive -Path $UvZip -DestinationPath $UvFolder -Force
    $FoundUv = Get-ChildItem -Path $UvFolder -Filter "uv.exe" -Recurse | Select-Object -First 1
    if (-not $FoundUv) { throw "Could not find uv.exe in the downloaded archive." }
    Copy-Item $FoundUv.FullName $UvExe -Force
}

Write-Host "Installing a private Python runtime on this USB drive..."
& $UvExe python install 3.12
if ($LASTEXITCODE -ne 0) { throw "Python runtime installation failed." }

Write-Host "Creating the portable app environment..."
& $UvExe venv --python 3.12 --python-preference only-managed $Venv
if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed." }

Write-Host "Installing the app and its libraries..."
& $UvExe pip install --python (Join-Path $Venv "Scripts\python.exe") -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Library installation failed." }

Write-Host ""
Write-Host "Portable setup is complete for this Windows computer."
Write-Host "You can now use START_APP_WINDOWS.bat."
