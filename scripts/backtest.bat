@echo off
chcp 65001 >nul
rem Бэктест из консоли. Пример: scripts\backtest.bat --symbols BTCUSDT,ETHUSDT --strategy fakeout_ema_v2 --days 365
cd /d "%~dp0..\backend"
call .venv\Scripts\activate.bat
python -m app.backtest.cli %*
pause
