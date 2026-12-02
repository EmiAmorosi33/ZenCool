@echo off
setlocal
set CSC=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe

if not exist "%CSC%" (
    echo Error: No se encontro el compilador .NET Framework 4.x en %CSC%
    exit /b 1
)

echo [1/2] Compilando ZenCool.exe...
"%CSC%" /nologo /target:winexe /platform:x64 /optimize+ /out:"%~dp0dist\ZenCool.exe" ^
    /reference:"%~dp0lib\AsusFanControl.exe" ^
    /reference:System.dll ^
    /reference:System.Core.dll ^
    /reference:System.Drawing.dll ^
    /reference:System.Windows.Forms.dll ^
    /reference:System.ServiceProcess.dll ^
    "%~dp0src\ZenCool.cs"

if %ERRORLEVEL% NEQ 0 (
    echo Error al compilar ZenCool.exe
    exit /b 1
)

echo [2/2] Empaquetando instalador unico ZenCool-Setup.exe...
"%CSC%" /nologo /target:winexe /platform:x64 /optimize+ /out:"%~dp0dist\ZenCool-Setup.exe" ^
    /reference:System.dll ^
    /reference:System.Windows.Forms.dll ^
    /resource:"%~dp0dist\ZenCool.exe",ZenCool.exe ^
    /resource:"%~dp0lib\AsusFanControl.exe",AsusFanControl.exe ^
    /resource:"%~dp0lib\AsusWinIO64.dll",AsusWinIO64.dll ^
    "%~dp0src\ZenCoolSetup.cs"

if %ERRORLEVEL% NEQ 0 (
    echo Error al compilar ZenCool-Setup.exe
    exit /b 1
)

echo.
echo Compilacion exitosa!
echo - App:        %~dp0dist\ZenCool.exe
echo - Instalador: %~dp0dist\ZenCool-Setup.exe
