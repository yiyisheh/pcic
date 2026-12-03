@echo off
setlocal EnableDelayedExpansion
title PCIC 生产变更智能协同系统 - 一键启动

cd /d "%~dp0"
if not defined PCIC_AI_PROVIDER set "PCIC_AI_PROVIDER=deepseek"
if not defined PCIC_DEEPSEEK_MODEL set "PCIC_DEEPSEEK_MODEL=deepseek-flash"

echo ============================================================
echo   PCIC 生产变更智能协同系统 (甬联电子 YL-SL3-001)
echo ============================================================
echo.

REM 1. 查找可用的 Python 解释器
set "PYTHON_CMD="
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
    echo [错误] 未检测到 Python 3 环境，请先安装 Python 3.10+ 并勾选 Add Python to PATH.
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/3] 检测到 Python: %PYTHON_CMD%
%PYTHON_CMD% --version

REM 2. 检查并自动安装后端依赖
echo.
echo [2/3] 检查运行依赖...
%PYTHON_CMD% -c "import fastapi, uvicorn, pydantic, anyio, httpx, openpyxl, pdfplumber, docx" >nul 2>&1
if errorlevel 1 (
    echo       未检测到完整依赖，正在自动安装 backend\requirements.txt ...
    %PYTHON_CMD% -m pip install -r backend\requirements.txt
    if errorlevel 1 (
        echo [错误] 依赖安装失败，请检查网络或 Python/pip 环境后重试.
        pause
        exit /b 1
    )
) else (
    echo       依赖已就绪.
)

REM 3. 检测可用端口（默认 8000，若被占用则自动顺延）
set "PORT=8000"
:check_port
netstat -ano | findstr /R /C:":%PORT% .*LISTENING" >nul 2>&1
if not errorlevel 1 (
    echo       端口 %PORT% 已被占用，尝试切换到下一端口...
    set /a PORT+=1
    if !PORT! gtr 8020 (
        echo [错误] 8000-8020 端口均被占用，请释放端口后重试.
        pause
        exit /b 1
    )
    goto check_port
)

echo.
echo [3/3] 正在启动 PCIC 全栈服务...
echo       访问地址: http://127.0.0.1:%PORT%
echo       提示: 保持此窗口运行，按 Ctrl+C 可停止服务.
echo ============================================================
echo.

REM 延迟 2 秒自动打开默认浏览器
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:%PORT%"

REM 启动 FastAPI + Uvicorn 服务
%PYTHON_CMD% -m uvicorn backend.main:app --host 127.0.0.1 --port %PORT%

if errorlevel 1 (
    echo.
    echo [提示] 服务异常退出，请查看上方日志信息.
    pause
)
endlocal
