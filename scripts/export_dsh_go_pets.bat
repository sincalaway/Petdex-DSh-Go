@echo off
setlocal
py "%~dp0export_dsh_go_pets.py" %*
exit /b %ERRORLEVEL%
