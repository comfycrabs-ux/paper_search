@echo off
setlocal
cd /d "%~dp0"

for /f %%A in ('powershell -NoProfile -Command "[Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString().ToLowerInvariant()"') do set "ARCH=%%A"
if /I "%ARCH%"=="x64" set "ARCHNAME=x86_64"
if /I "%ARCH%"=="arm64" set "ARCHNAME=aarch64"
if not defined ARCHNAME (
  echo This launcher supports 64-bit Intel/AMD and ARM64 Windows.
  pause
  exit /b 1
)

set "RUNTIME=%~dp0.portable-runtime\windows-%ARCHNAME%"
set "UV=%RUNTIME%\uv.exe"

if not exist "%UV%" (
  echo First-time setup is needed. An internet connection is required.
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0SETUP_PORTABLE_WINDOWS.ps1"
  if errorlevel 1 (
    echo Setup failed. Check the messages above and try again.
    pause
    exit /b 1
  )
)

set "UV_PYTHON_INSTALL_DIR=%RUNTIME%\python"
set "UV_CACHE_DIR=%RUNTIME%\cache"
echo Starting Chemistry Paper Search...
"%UV%" run --python 3.12 --with-requirements "%~dp0requirements.txt" -- streamlit run "%~dp0app.py" --server.address 127.0.0.1 --server.port 8501
pause
