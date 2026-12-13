@echo off
setlocal
pushd "%~dp0"
title War Thunder Flight Dashboard
where python >nul 2>&1
if not errorlevel 1 (
    python "%~dp0war_thunder_lan.py" %*
) else (
    where py >nul 2>&1
    if errorlevel 1 (
        echo Python 3 is not installed or not available on PATH.
        pause
        popd
        exit /b 1
    )
    py -3 "%~dp0war_thunder_lan.py" %*
)
set "result=%errorlevel%"
if not "%result%"=="0" pause
popd
exit /b %result%
