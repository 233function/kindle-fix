@echo off
setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "PROJECT_DIR=%SCRIPT_DIR%"
set "SPEC_FILE=%PROJECT_DIR%kindle_mobi_fix.spec"
set "ICON_FILE=%PROJECT_DIR%icon.ico"
set "DIST_DIR=%PROJECT_DIR%dist"
set "BUILD_DIR=%PROJECT_DIR%build"
set "WORK_SPEC_FILE=%PROJECT_DIR%kindle_mobi_fix_portable.spec"

set "ICON_ARG="
if exist "%ICON_FILE%" set "ICON_ARG=--icon=%ICON_FILE%"

if not exist "%PROJECT_DIR%kindle_mobi_fix.py" (
    echo 找不到 kindle_mobi_fix.py
    exit /b 1
)

if exist "%DIST_DIR%" rmdir /s /q "%DIST_DIR%"
if exist "%BUILD_DIR%" rmdir /s /q "%BUILD_DIR%"

if not exist "%SPEC_FILE%" (
    echo 找不到 %SPEC_FILE%
    exit /b 1
)

copy /y "%SPEC_FILE%" "%WORK_SPEC_FILE%" >nul
if errorlevel 1 (
    echo 无法生成临时打包配置
    exit /b 1
)

py -3 -m PyInstaller --noconfirm --clean --distpath "%DIST_DIR%" --workpath "%BUILD_DIR%" %ICON_ARG% "%WORK_SPEC_FILE%"
if exist "%WORK_SPEC_FILE%" del /f /q "%WORK_SPEC_FILE%" >nul 2>&1
if errorlevel 1 (
    echo 打包失败
    exit /b 1
)

echo 打包完成
if exist "%DIST_DIR%\kindle_mobi_fix.exe" (
    echo 输出文件：%DIST_DIR%\kindle_mobi_fix.exe
)
exit /b 0
