@echo off
rem Double-click to build manual_ikea.pdf with XeLaTeX (MiKTeX).
setlocal
cd /d "%~dp0"

set "XELATEX=%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64\xelatex.exe"
if not exist "%XELATEX%" (
    echo XeLaTeX not found: %XELATEX%
    pause
    exit /b 1
)
rem MiKTeX aborts when a PATH entry points to an .exe, so use a minimal PATH.
set "PATH=%SystemRoot%\System32;%LOCALAPPDATA%\Programs\MiKTeX\miktex\bin\x64"

for %%i in (1 2) do (
    echo Pass %%i ...
    "%XELATEX%" -interaction=nonstopmode -halt-on-error manual_ikea.tex >nul 2>&1
    if errorlevel 1 (
        echo.
        echo BUILD FAILED. Last lines of manual_ikea.log:
        "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command "Get-Content manual_ikea.log -Tail 25"
        pause
        exit /b 1
    )
)

echo.
echo Done: %~dp0manual_ikea.pdf
start "" manual_ikea.pdf
pause
