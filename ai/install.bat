@echo off
rem Prepares the tools in this folder. Double-click it, or start it from a terminal. It can be started again at any time,
rem for example after a new version was unpacked over this one, or after Python was updated.
rem
rem It makes a private Python environment in the folder .venv next to this file, installs the package with its extras into
rem it, and has "defcon doctor" look whether everything works. Nothing outside of this folder is changed. To get rid of it
rem all, delete the folder .venv.
rem
rem     install.bat                 with the newest Python on this computer
rem     install.bat 3.14            with this one
rem     install.bat --no-pause      does not wait for a key at the end
setlocal
title DEFCON tools
set "HERE=%~dp0"
set "HERE=%HERE:~0,-1%"
set "INSIDE=%HERE%\.venv\Scripts\python.exe"
set "LOG=%HERE%\.venv\install.log"
set "RESULT=1"
set "VERSION="
set "PAUSE=pause"
:words
if "%~1"=="" goto start
if /i "%~1"=="--no-pause" (set "PAUSE=") else set "VERSION=%~1"
shift
goto words

:start
rem What other Pythons on this computer were told is not for this one
set "PYTHONPATH="
set "PYTHONHOME="
echo.
echo   The tools for playing DEFCON with programs and language models
echo.
if exist "%HERE%\pyproject.toml" goto environment
echo   This file needs the others that belong to it. Did you start it from inside the zip file?
echo   Unpack that first: right click on it, "Extract All". Then start install.bat in the new folder.
goto end

rem ---- The private environment of last time, if there is one. It stops working when the Python behind it was removed.
:environment
if not exist "%INSIDE%" goto python
if defined VERSION goto python
"%INSIDE%" -c "import pip, sys; print('  Using the private environment of last time, with Python', sys.version.split()[0])" 2>nul
if not errorlevel 1 goto install
echo   The private environment of last time does not work any more, so it is made anew.

rem ---- A Python that is new enough. "py" comes with Python from python.org, "python" only if it was put on the PATH.
rem      The "python" that Windows brings along only opens the Store and ends with an error, so it is passed over.
:python
set "PYTHON="
set "TOOOLD="
if defined VERSION call :try py -%VERSION%
if defined VERSION goto chosen
call :try py -3
if not defined PYTHON call :try python
if not defined PYTHON call :try python3
if not defined PYTHON for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do if exist "%%~D\python.exe" call :try "%%~D\python.exe"
:chosen
if defined PYTHON goto make
if defined VERSION echo   There is no Python %VERSION% on this computer that the tools could use. They need 3.10 or later.
if not defined VERSION if defined TOOOLD echo   The Python on this computer is too old. The tools need Python 3.10 or later.
if not defined VERSION if not defined TOOOLD echo   There is no Python on this computer, and the tools need it.
echo.
echo     1. Get it from https://www.python.org/downloads/ and install it the way it suggests.
echo     2. Start install.bat again.
goto end

rem ---- A new private environment
:make
call %PYTHON% -c "import sys; print('  Found Python', sys.version.split()[0])"
echo   Making a private environment for the tools: "%HERE%\.venv"
call %PYTHON% -m venv --clear "%HERE%\.venv"
if errorlevel 1 goto noenvironment
if exist "%INSIDE%" goto install
:noenvironment
echo.
echo   The private environment could not be made. The usual reasons:
echo     - Nothing can be written to this folder. Move the game to one of your own, such as Documents, not to "Program Files".
echo     - A program of last time still runs, such as Claude Desktop with these tools. Close it and start install.bat again.
goto end

rem ---- The package, with everything if possible. If a part cannot be had, for example because this Python is so new that
rem      nobody has made that part for it yet, then what can be had. The tools themselves need none of these parts.
:install
echo   Installing. The first time this takes a minute or two and loads about 20 MB from the internet ...
set "NOCLAUDE="
set "NOMCP="
if exist "%LOG%" del "%LOG%"
rem      The pip that came with Python 3.10.0 to 3.10.2 cannot install a folder like this one.
"%INSIDE%" -c "import pip, sys; sys.exit(int(pip.__version__.split('.')[0]) < 22)" >nul 2>nul
if errorlevel 1 "%INSIDE%" -m pip install --disable-pip-version-check --upgrade pip >>"%LOG%" 2>&1
call :pip "[all]"
if not errorlevel 1 goto look
echo   That did not work with all parts at once, so now one by one ...
call :pip ""
call :pip "[anthropic]"
if errorlevel 1 set "NOCLAUDE=1"
call :pip "[mcp]"
if errorlevel 1 set "NOMCP=1"

:look
echo   A look at whether everything works. If Windows asks whether defcon-headless or Defcon may use the network, allow it
echo   for private networks.
echo.
rem From the folder of the game, so that the doctor names its commands the way they are typed there: ai\defcon
pushd "%HERE%\.."
call "%HERE%\defcon.bat" doctor
if not errorlevel 1 set "RESULT=0"
popd
echo.
if not defined NOCLAUDE if not defined NOMCP goto done
echo   NOT INSTALLED:
if defined NOCLAUDE echo     - what Claude needs to play with a key of your own: the package "anthropic"
if defined NOMCP echo     - what Claude Desktop, Claude Code and other MCP clients need: the package "mcp"
echo   Everything else works without them, also a model on your own computer.
rem Windows takes no path of more than 259 characters unless it is told to, and the files of these parts lie deep
"%INSIDE%" -c "import sys; sys.exit('long path' in open(sys.argv[1], errors='replace').read().lower())" "%LOG%"
if errorlevel 1 goto toolong
echo   Is there no internet? Then start install.bat again when there is. Otherwise this Python may be too new for these
echo   parts. Then get Python 3.15 as well, and start in a terminal in the folder of the game:  ai\install 3.15
echo   What went wrong is in "%LOG%"
echo.
goto done
:toolong
echo   The reason: the path of this folder is too long for Windows. Move the folder of the game nearer to the top of a drive,
echo   for example to C:\DEFCON, and start install.bat there again.
echo   What went wrong is in "%LOG%"
echo.
:done
echo   Done. From now on, in a terminal in the folder of the game:
echo.
echo       ai\defcon doctor        what works on this computer, and what to do next
echo       ai\defcon --help        all commands
goto end

:end
echo.
%PAUSE%
exit /b %RESULT%

rem ---- call :try COMMAND       takes the command for PYTHON if it is a Python that is new enough
:try
cmd /d /c "%* -c "import sys; sys.exit(0 if sys.version_info[0] == 3 and sys.version_info[1] in range(10, 99) else 77)"" >nul 2>nul
if %ERRORLEVEL% equ 0 set PYTHON=%*
if %ERRORLEVEL% equ 77 set "TOOOLD=1"
exit /b 0

rem ---- call :pip "[EXTRAS]"    installs this folder with these extras. What pip says goes to the log
:pip
"%INSIDE%" -m pip install --disable-pip-version-check --only-binary :all: -e "%HERE%%~1" >>"%LOG%" 2>&1
exit /b %ERRORLEVEL%
