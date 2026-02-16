@echo off
setlocal

:: ============================================================================
:: Раздел проверки и запроса прав администратора
:: ============================================================================
REM Проверяем текущие права.
net session >nul 2>&1
if %errorLevel% NEQ 0 (
    REM Прав нет, перезапускаем батник с запросом UAC через PowerShell
    echo Requesting administrative privileges to run the Window Manager...
    powershell -Command "Start-Process -FilePath '%~f0' -Verb RunAs" >nul
    REM Выходим из текущего (неадминистративного) экземпляра батника
    exit /b
)

:: ============================================================================
:: Код, выполняемый с правами администратора
:: Запускаем Python GUI скрипт БЕЗ консоли и выходим из батника
:: ============================================================================
cls
title Launching Window Manager...

REM Переходим в директорию, где находится этот батник (%~dp0)
pushd "%~dp0"

REM --- ЗАПУСК СКРИПТА PYTHON БЕЗ КОНСОЛИ ---
REM Используем 'start "" /B' для запуска в фоне и немедленного выхода из батника
REM Явно указываем полный путь к pythonw.exe (обычно там же, где python.exe)
echo Launching borderless_mover.py using pythonw.exe (no console)...
start "WindowManager Background Process" /B "F:\Python310\pythonw.exe" "main.py"

REM Проверка, запустился ли процесс (start не меняет errorlevel напрямую для фоновых процессов)
REM Можно добавить небольшую задержку и проверку процесса, но это усложнит батник.
REM Обычно, если путь к pythonw.exe и скрипту верный, он запустится.

REM Возвращаемся из директории и выходим
popd
endlocal
exit /b