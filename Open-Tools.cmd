@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || goto folder_error
if not exist "microtools_free\__main__.py" goto source_error

rem Probe the interpreter first. Never rerun a failed demo under another Python.
set "runner=py -3"
%runner% -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto ready
set "runner=python"
%runner% -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto ready
set "runner=python3"
%runner% -I -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
if not errorlevel 1 goto ready
echo Could not start Python 3.11 or newer. Install Python from python.org,
echo enable its launcher or add Python to PATH, then reopen this file.
goto failed

:ready
if /i "%~1"=="--demo" goto demo
echo Micro Tools Free - read README.md for examples.
echo Help: %runner% -m microtools_free --help
echo Demo: %runner% -m microtools_free.demo
echo Type exit to close this prompt.
"%ComSpec%" /d /k
set "result=%errorlevel%"
goto finished

:demo
if not exist "examples\prompt-before.txt" goto source_error
%runner% -m microtools_free.demo
set "result=%errorlevel%"
if not "%result%"=="0" echo Demo failed. Check the error above and use a writable, fully extracted folder.
pause
goto finished

:source_error
echo Extract the complete source ZIP before opening the tools.
:failed
pause
set "result=2"
:finished
popd
exit /b %result%

:folder_error
echo Could not open the source folder. Extract the ZIP to a local, writable folder.
pause
exit /b 2
