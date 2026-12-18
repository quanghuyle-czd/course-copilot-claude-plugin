@echo off
rem Run the CLI from this repo's own environment, in whatever folder it is called from.
rem For PowerShell and cmd on Windows; the script named course beside it does the same elsewhere.
where uv >nul 2>nul
if errorlevel 1 (
    echo {"ok": false, "error": "course-copilot needs uv to run, and it is not installed or not on PATH. Install it from https://docs.astral.sh/uv/ and start a new shell."}
    exit /b 1
)
uv run --quiet --project "%~dp0.." course %*
