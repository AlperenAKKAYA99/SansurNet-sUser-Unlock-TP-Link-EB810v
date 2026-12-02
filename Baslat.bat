@echo off
setlocal
cd /d "%~dp0"

set "TARGET="
if exist "run.py" (
    set "TARGET=run.py"
) else if exist "suser-unlock.pyz" (
    set "TARGET=suser-unlock.pyz"
) else (
    echo run.py veya suser-unlock.pyz bulunamadi.
    pause
    exit /b 1
)

if exist ".venv\Scripts\pythonw.exe" (
    ".venv\Scripts\pythonw.exe" -c "import tkinter" >nul 2>nul
    if %errorlevel%==0 (
        start "" ".venv\Scripts\pythonw.exe" "%TARGET%" ui
        exit /b 0
    )
)

where pyw >nul 2>nul
if %errorlevel%==0 (
    pyw -3 -c "import tkinter" >nul 2>nul
    if %errorlevel%==0 (
        start "" pyw -3 "%TARGET%" ui
        exit /b 0
    )
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    pythonw -c "import tkinter" >nul 2>nul
    if %errorlevel%==0 (
        start "" pythonw "%TARGET%" ui
        exit /b 0
    )
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 "%TARGET%" ui
    goto :done
)

where python >nul 2>nul
if %errorlevel%==0 (
    python "%TARGET%" ui
    goto :done
)

echo Python 3.10+ bulunamadi. Lutfen python.org uzerinden Python kurun.
pause
exit /b 1

:done
if %errorlevel% neq 0 (
    echo.
    echo Uygulama bir hata ile kapandi.
    pause
)
