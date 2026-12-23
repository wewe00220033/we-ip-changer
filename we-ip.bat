@echo off
setlocal
set "PYTHONPATH=%~dp0src"
python -m we_ip_changer %*
exit /b %errorlevel%
