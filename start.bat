@echo off
rem Start the EnigmaBrowser Desktop Manager in development mode (Tauri + Vite).
rem Uses the development CLI from packages\python\.venv and the repo's .devhome data folder.
setlocal
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"

set "ENIGMABROWSER_CLI=%ROOT%\packages\python\.venv\Scripts\enigmabrowser.exe"
set "ENIGMABROWSER_HOME=%ROOT%\.devhome"
set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"

if not exist "%ENIGMABROWSER_CLI%" (
  echo [start] Development CLI not found: %ENIGMABROWSER_CLI%
  echo [start] Create it with:  cd packages\python ^&^& python -m venv .venv ^&^& .venv\Scripts\pip install -e .
  exit /b 1
)
where cargo >nul 2>nul || (
  echo [start] Rust ^(cargo^) not found. Install it from https://rustup.rs and try again.
  exit /b 1
)
where npm >nul 2>nul || (
  echo [start] Node.js ^(npm^) not found. Install Node.js 18.17 or newer and try again.
  exit /b 1
)

netstat -ano | findstr /R /C:"127\.0\.0\.1:5173 .*LISTENING" >nul && (
  echo [start] The Desktop Manager dev server is already running ^(port 5173^). Use the open window, or close it first.
  exit /b 1
)

cd /d "%ROOT%\apps\desktop" || exit /b 1
rem Nothing serves port 5173 (checked above), so any Vite dev lock is stale: a dev server that was killed
rem (closed console, crash) cannot remove its lock, and Windows may reuse its PID, which makes Vite refuse to start.
if exist "node_modules\.vite\lock\*.json" del /q "node_modules\.vite\lock\*.json" >nul 2>nul
if not exist node_modules (
  echo [start] Installing desktop dependencies...
  call npm install || exit /b 1
)

echo [start] CLI:  %ENIGMABROWSER_CLI%
echo [start] Data: %ENIGMABROWSER_HOME%
call npm run tauri dev
exit /b %ERRORLEVEL%
