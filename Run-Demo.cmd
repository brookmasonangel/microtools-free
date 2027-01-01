@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not exist "%~dp0Open-Tools.cmd" goto missing
rem Transfer to the shared launcher and preserve its exit code.
"%~dp0Open-Tools.cmd" --demo
:missing
echo Open-Tools.cmd is missing. Extract the complete source ZIP and try again.
pause
exit /b 2
