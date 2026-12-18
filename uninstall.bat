@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
setlocal EnableExtensions
title Xiaomi BE7000 - удаление русской локализации
echo ============================================================
echo  Удаление русской локализации веб-панели Xiaomi BE7000
echo ============================================================
echo.

set "IP=192.168.0.1"
if not "%~1"=="" set "IP=%~1"
if "%~1"=="" set /p "IP=Адрес роутера [192.168.0.1]: "
if "%IP%"=="" set "IP=192.168.0.1"

set "PW="
if not "%~2"=="" set "PW=%~2"
if "%~2"=="" set /p "PW=Пароль root (SSH) роутера (ввод виден): "
if "%PW%"=="" (
  echo Пароль не введён — выход.
  pause
  exit /b 1
)

set "ROOT=%~dp0"
set "PY="
where py >nul 2>&1
if not errorlevel 1 (
  py -3 -c "import sys" >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  where python >nul 2>&1
  if not errorlevel 1 (
    python -c "import sys" >nul 2>&1
    if not errorlevel 1 set "PY=python"
  )
)
if not defined PY (
  echo Python 3 не найден — пробую установить через winget...
  where winget >nul 2>&1
  if errorlevel 1 (
    echo winget не найден. Установите Python 3 с https://www.python.org/downloads/windows/ и запустите снова.
    pause
    exit /b 1
  )
  winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
  where py >nul 2>&1
  if not errorlevel 1 set "PY=py -3"
  if not defined PY (
    where python >nul 2>&1
    if not errorlevel 1 set "PY=python"
  )
  if not defined PY (
    echo Не удалось установить Python автоматически. Установите вручную: https://www.python.org/downloads/windows/
    pause
    exit /b 1
  )
)
set "VENV=%LOCALAPPDATA%\xiaomi-be7000-ru\venv"
if not exist "%VENV%\Scripts\python.exe" (
  echo Создаю Python-окружение...
  %PY% -m venv "%VENV%"
  if errorlevel 1 (
    echo Не удалось создать окружение.
    pause
    exit /b 1
  )
)
"%VENV%\Scripts\python.exe" -c "import paramiko" >nul 2>&1
if errorlevel 1 (
  echo Устанавливаю зависимость paramiko ^(нужен интернет^)...
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r "%ROOT%installer\requirements.txt"
  if errorlevel 1 (
    echo Не удалось установить paramiko. Проверьте подключение к интернету и повторите.
    pause
    exit /b 1
  )
)

set "BE7000_PASS=%PW%"
"%VENV%\Scripts\python.exe" "%ROOT%installer\install.py" --uninstall --ip "%IP%" --password-env BE7000_PASS
set "RC=%ERRORLEVEL%"
set "BE7000_PASS="
echo.
if "%RC%"=="0" (
  echo Готово: локализация удалена, интерфейс снова китайский.
) else (
  echo Удаление завершилось с ошибкой ^(код %RC%^).
)
if not defined BE7000_NO_PAUSE pause
exit /b %RC%
