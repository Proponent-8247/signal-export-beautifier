@echo off
setlocal
where python.exe >nul 2>nul
if not errorlevel 1 goto python
where py.exe >nul 2>nul
if not errorlevel 1 goto py
echo Install CPython 3.11-3.14 first. 1>&2
exit /b 1
:python
python "%~dp0init_env.py" --launch %*
exit /b %errorlevel%
:py
py -3 "%~dp0init_env.py" --launch %*
exit /b %errorlevel%
