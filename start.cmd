@echo off
setlocal
set "probe=import sys;raise SystemExit(not (sys.implementation.name=='cpython' and sys.version_info[:2]>=(3,11) and sys.platform=='win32'))"
if defined SEB_PYTHON goto override
where python.exe >nul 2>nul
if errorlevel 1 goto launcher
python -I -c "%probe%" >nul 2>nul
if not errorlevel 1 goto python
:launcher
where py.exe >nul 2>nul
if errorlevel 1 goto missing
for %%V in (3 3.15 3.14 3.13 3.12 3.11) do (
    py -%%V -I -c "%probe%" >nul 2>nul
    if not errorlevel 1 (
        set "seb_version=%%V"
        goto py
    )
)
:missing
echo Install CPython 3.11 or newer first. 1>&2
exit /b 1
:override
"%SEB_PYTHON%" -I -c "%probe%" >nul 2>nul
if errorlevel 1 (
    echo SEB_PYTHON is not supported; choose CPython 3.11 or newer. 1>&2
    exit /b 1
)
"%SEB_PYTHON%" "%~dp0init_env.py" --launch %*
exit /b %errorlevel%
:python
python "%~dp0init_env.py" --launch %*
exit /b %errorlevel%
:py
py -%seb_version% "%~dp0init_env.py" --launch %*
exit /b %errorlevel%
