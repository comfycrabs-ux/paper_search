$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Architecture = [Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()

switch ($Architecture) {
    "x64"   { $PythonArchiveName = "amd64" }
    "arm64" { $PythonArchiveName = "arm64" }
    default { throw "Unsupported Windows architecture: $Architecture. This portable build supports 64-bit Intel/AMD and ARM64 Windows." }
}

$PythonVersion = "3.12.10"
$Runtime = Join-Path $Root ".portable-runtime\windows-$($PythonArchiveName)"
$PythonFolder = Join-Path $Runtime "python"
$PythonExe = Join-Path $PythonFolder "python.exe"
$Archive = Join-Path $Runtime "python-embed.zip"
$ExtractTemp = Join-Path $Runtime "python-extract"
$GetPip = Join-Path $Runtime "get-pip.py"

New-Item -ItemType Directory -Force -Path $Runtime | Out-Null

# Use the official python.org embeddable distribution directly. This avoids
# the Astral/uv managed-runtime archive that repeatedly timed out.
$PythonUrl = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-$PythonArchiveName.zip"

if (-not (Test-Path $PythonExe)) {
    $Installed = $false
    for ($Attempt = 1; $Attempt -le 3; $Attempt++) {
        Write-Host "Downloading portable Python $PythonVersion from python.org (attempt $Attempt of 3)..."
        Remove-Item -Force -ErrorAction SilentlyContinue $Archive
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $ExtractTemp

        try {
            Invoke-WebRequest -Uri $PythonUrl -OutFile $Archive -TimeoutSec 240
            if (-not (Test-Path $Archive) -or (Get-Item $Archive).Length -lt 5000000) {
                throw "The downloaded Python archive is missing or unexpectedly small."
            }

            New-Item -ItemType Directory -Force -Path $ExtractTemp | Out-Null
            Expand-Archive -Path $Archive -DestinationPath $ExtractTemp -Force
            if (-not (Test-Path (Join-Path $ExtractTemp "python.exe"))) {
                throw "The Python archive did not contain python.exe."
            }

            New-Item -ItemType Directory -Force -Path $PythonFolder | Out-Null
            Copy-Item -Path (Join-Path $ExtractTemp "*") -Destination $PythonFolder -Recurse -Force
            if (-not (Test-Path $PythonExe)) {
                throw "Python extraction did not complete."
            }

            $Installed = $true
            break
        }
        catch {
            Write-Warning "Python download/extraction attempt failed: $($_.Exception.Message)"
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $ExtractTemp
            Remove-Item -Force -ErrorAction SilentlyContinue $Archive
            if ($Attempt -lt 3) {
                Start-Sleep -Seconds (15 * $Attempt)
            }
        }
    }

    if (-not $Installed) {
        throw "Could not download and extract Python from python.org after 3 attempts. Please try again on a more stable connection."
    }
}

# The embeddable distribution disables site-packages by default. Enable site
# so pip and installed dependencies can be imported by the local app.
$PthFile = Join-Path $PythonFolder "python312._pth"
if (-not (Test-Path $PthFile)) {
    throw "Python configuration file python312._pth is missing."
}
$PthContent = Get-Content -Raw $PthFile
if ($PthContent -notmatch "(?m)^\s*import site\s*$") {
    $PthContent = $PthContent -replace "(?m)^#\s*import site\s*$", "import site"
    if ($PthContent -notmatch "(?m)^\s*import site\s*$") {
        $PthContent += [Environment]::NewLine + "import site" + [Environment]::NewLine
    }
    Set-Content -Path $PthFile -Value $PthContent -Encoding ASCII
}

Write-Host "Checking the portable Python runtime..."
& $PythonExe --version
if ($LASTEXITCODE -ne 0) { throw "The downloaded Python runtime did not start." }

if (-not (Test-Path (Join-Path $PythonFolder "Lib\site-packages\pip"))) {
    Write-Host "Installing pip into the portable Python folder..."
    Invoke-WebRequest -Uri "https://bootstrap.pypa.io/get-pip.py" -OutFile $GetPip -TimeoutSec 240
    & $PythonExe $GetPip --no-warn-script-location
    if ($LASTEXITCODE -ne 0) { throw "pip bootstrap failed." }
}

Write-Host "Installing app libraries into the portable Python folder..."
& $PythonExe -m pip install --disable-pip-version-check --no-warn-script-location --upgrade -r (Join-Path $Root "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Library installation failed." }

Write-Host ""
Write-Host "Portable setup is complete for this Windows computer."
Write-Host "You can now use START_APP_WINDOWS.bat."
