@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "app\zapret_web.py" (echo Сначала распакуйте архив целиком. & pause & exit /b 1)
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs" & exit /b)
set "DIR=%LOCALAPPDATA%\zapret-web\python"
if exist "%DIR%\pythonw.exe" goto run
echo Первый запуск: устанавливаю Python, около минуты...
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol='Tls12'; $z=$env:TEMP+'\py.zip'; Invoke-WebRequest 'https://www.python.org/ftp/python/3.12.7/python-3.12.7-embed-amd64.zip' -OutFile $z; Expand-Archive $z $env:DIR -Force"
if not exist "%DIR%\pythonw.exe" (echo Не удалось скачать Python. Проверьте интернет. & pause & exit /b 1)
:run
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Zapret Web.lnk'); $s.TargetPath='%~f0'; $s.IconLocation='%~dp0app\web\assets\logo.ico'; $s.WindowStyle=7; $s.Save()"
start "" "%DIR%\pythonw.exe" "%~dp0app\zapret_web.py" %*
