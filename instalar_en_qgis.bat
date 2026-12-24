@echo off
chcp 65001 >nul
setlocal

set "SRC=%~dp0rs_world"
set "PLUGINS=%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins"
set "DST=%PLUGINS%\rs_world"
set "LEGACY=%PLUGINS%\RS World"

if not exist "%SRC%" (
    echo [ERROR] No se encontro la carpeta del plugin: "%SRC%"
    pause
    exit /b 1
)

echo Instalando plugin "RS World (Remote Sensing World)" (rs_world) en QGIS...
if exist "%LEGACY%" (
    echo Eliminando carpeta antigua "RS World" para evitar duplicados...
    rmdir /s /q "%LEGACY%"
)
if exist "%DST%" (
    rmdir /s /q "%DST%"
)
xcopy /e /i /y "%SRC%" "%DST%" >nul
if errorlevel 1 (
    echo [ERROR] No se pudo copiar el plugin a "%DST%".
    pause
    exit /b 1
)

for /d /r "%DST%" %%d in (__pycache__) do @if exist "%%d" rmdir /s /q "%%d"

echo.
echo [OK] Plugin instalado correctamente en:
echo      %DST%
echo.
echo Abra QGIS (o reinicielo) y active "RS World (Remote Sensing World)"
echo en: Complementos -^> Administrar e instalar complementos -^> Instalados.
echo.
pause
