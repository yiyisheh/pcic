@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
title PCIC 鐢熶骇鍙樻洿鏅鸿兘鍗忓悓绯荤粺 - 涓€閿惎鍔?
cd /d "%~dp0"
if not defined PCIC_AI_PROVIDER set "PCIC_AI_PROVIDER=deepseek"
if not defined PCIC_DEEPSEEK_MODEL set "PCIC_DEEPSEEK_MODEL=deepseek-flash"

echo ============================================================
echo   PCIC 鐢熶骇鍙樻洿鏅鸿兘鍗忓悓绯荤粺 (鐢仈鐢靛瓙 YL-SL3-001)
echo ============================================================
echo.

REM 1. 鏌ユ壘鍙敤鐨?Python 瑙ｉ噴鍣?set "PYTHON_CMD="
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_CMD=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_CMD=venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if !errorlevel! equ 0 (
        set "PYTHON_CMD=python"
    ) else (
        where py >nul 2>&1
        if !errorlevel! equ 0 (
            set "PYTHON_CMD=py -3"
        )
    )
)

if "%PYTHON_CMD%"=="" (
    echo [閿欒] 鏈娴嬪埌 Python 3 鐜锛岃鍏堝畨瑁?Python 3.10+ 骞跺嬀閫?Add Python to PATH銆?    echo 涓嬭浇鍦板潃: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/3] 妫€娴嬪埌 Python: %PYTHON_CMD%
%PYTHON_CMD% --version

REM 2. 妫€鏌ュ苟鑷姩瀹夎鍚庣渚濊禆
echo.
echo [2/3] 妫€鏌ヨ繍琛屼緷璧?..
%PYTHON_CMD% -c "import fastapi, uvicorn, pydantic, anyio" >nul 2>&1
if errorlevel 1 (
    echo       鏈娴嬪埌瀹屾暣渚濊禆锛屾鍦ㄨ嚜鍔ㄥ畨瑁?backend\requirements.txt ...
    %PYTHON_CMD% -m pip install -r backend\requirements.txt
    if errorlevel 1 (
        echo [閿欒] 渚濊禆瀹夎澶辫触锛岃妫€鏌ョ綉缁滄垨 Python/pip 鐜鍚庨噸璇曘€?        pause
        exit /b 1
    )
) else (
    echo       渚濊禆宸插氨缁€?)

REM 3. 妫€娴嬪彲鐢ㄧ鍙ｏ紙榛樿 8000锛岃嫢琚崰鐢ㄥ垯鑷姩椤哄欢锛?set "PORT=8000"
:check_port
netstat -ano | findstr /R /C:":%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo       绔彛 %PORT% 宸茶鍗犵敤锛屽皾璇曞垏鎹㈠埌涓嬩竴绔彛...
    set /a PORT+=1
    if !PORT! gtr 8020 (
        echo [閿欒] 8000-8020 绔彛鍧囪鍗犵敤锛岃閲婃斁绔彛鍚庨噸璇曘€?        pause
        exit /b 1
    )
    goto check_port
)

echo.
echo [3/3] 姝ｅ湪鍚姩 PCIC 鍏ㄦ爤鏈嶅姟...
echo       璁块棶鍦板潃: http://127.0.0.1:%PORT%
echo       鎻愮ず: 淇濇寔姝ょ獥鍙ｈ繍琛岋紝鎸?Ctrl+C 鍙仠姝㈡湇鍔°€?echo ============================================================
echo.

REM 寤惰繜 2 绉掕嚜鍔ㄦ墦寮€榛樿娴忚鍣?start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:%PORT%"

REM 鍚姩 FastAPI + Uvicorn 鏈嶅姟
%PYTHON_CMD% -m uvicorn backend.main:app --host 127.0.0.1 --port %PORT%

if errorlevel 1 (
    echo.
    echo [鎻愮ず] 鏈嶅姟寮傚父閫€鍑猴紝璇锋煡鐪嬩笂鏂规棩蹇椾俊鎭€?    pause
)
endlocal
