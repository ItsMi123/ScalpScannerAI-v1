@echo off
chcp 65001 >nul
title ScalpScanner - не закрывайте это окно, пока работаете
set "LOG=%~dp0last_run.log"
set PYTHONUTF8=1
echo [%date% %time%] Нажата кнопка "Поехали" > "%LOG%"

rem Уже запущен? Тогда просто открываем браузер.
netstat -ano | findstr /R /C:":8000 .*LISTENING" >nul
if not errorlevel 1 (
  echo [%time%] Порт 8000 уже занят - открываю браузер >> "%LOG%"
  start "" http://localhost:8000
  exit /b
)

cd /d "%~dp0..\backend" || (echo Не найдена папка backend >> "%LOG%" & echo Не найдена папка backend & pause & exit /b)
if not exist .venv\Scripts\activate.bat (
  echo Создаю виртуальное окружение...
  echo [%time%] Создаю .venv >> "%LOG%"
  py -3 -m venv .venv >> "%LOG%" 2>&1
)
call .venv\Scripts\activate.bat >> "%LOG%" 2>&1
echo [%time%] python: >> "%LOG%"
where python >> "%LOG%" 2>&1

echo  Проверяю библиотеки (первый раз 1-3 минуты)...
python -m pip install -q --disable-pip-version-check -r requirements.txt >> "%LOG%" 2>&1
echo [%time%] pip завершён, код %errorlevel% >> "%LOG%"

rem Браузер откроется сам, как только сервер будет готов
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 180;$i++){try{Invoke-WebRequest http://127.0.0.1:8000/health -UseBasicParsing -TimeoutSec 1 | Out-Null; Start-Process 'http://localhost:8000'; break}catch{Start-Sleep -Seconds 1}}"

echo.
echo  Скринер запускается, браузер откроется сам: http://localhost:8000
echo  Чтобы выключить - закройте это окно.
echo.
echo [%time%] Запускаю сервер >> "%LOG%"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 >> "%LOG%" 2>&1
echo [%time%] Сервер остановлен, код %errorlevel% >> "%LOG%"
echo.
echo  Сервер остановился. Последние строки журнала:
echo  ------------------------------------------------
powershell -NoProfile -Command "Get-Content -Encoding UTF8 '%LOG%' -Tail 25"
echo.
pause
