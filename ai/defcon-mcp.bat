@echo off
rem The command defcon-mcp: DEFCON as tools for Claude Desktop, Claude Code and other MCP clients.
rem Runs in the private environment that install.bat makes, from any folder: ai\defcon-mcp --http 8765
setlocal
if not exist "%~dp0.venv\Scripts\python.exe" goto missing
rem The code next to this file, also after the folder was moved. Not what lies in the current folder, from Python 3.11 on.
rem And text as UTF-8 in files and pipes: other programs expect that, and players have names that not every code page knows.
set "PYTHONPATH=%~dp0src"
set "PYTHONSAFEPATH=1"
set "PYTHONUTF8=1"
"%~dp0.venv\Scripts\python.exe" -m defcon_ai.mcp_server %*
if %ERRORLEVEL% equ 103 echo The Python behind these tools was removed or replaced. Start install.bat again: "%~dp0install.bat">&2
goto :eof
:missing
echo These tools are not installed yet. Start install.bat first, once: "%~dp0install.bat">&2
exit /b 9
