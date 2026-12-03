@echo off
setlocal
cd /d "%~dp0desktop_app"

set "project_conda_command="
if defined CONDA_EXE if exist "%CONDA_EXE%" set "project_conda_command=%CONDA_EXE%"
if not defined project_conda_command (
    where conda >nul 2>nul
    if not errorlevel 1 set "project_conda_command=conda"
)
if not defined project_conda_command if exist "D:\miniconda\Scripts\conda.exe" set "project_conda_command=D:\miniconda\Scripts\conda.exe"

if not defined project_conda_command (
    echo Conda was not found. Open Miniconda Prompt and run:
    echo conda activate aim-trial
    echo cd /d "%~dp0desktop_app"
    echo python -u routine_app_v3_3_trial.py
    pause
    exit /b 1
)

call "%project_conda_command%" run --no-capture-output -n aim-trial python -u routine_app_v3_3_trial.py
set "project_exit_code=%errorlevel%"
if not "%project_exit_code%"=="0" (
    echo The dashboard exited with code %project_exit_code%.
    echo Check that the aim-trial environment and project dependencies are installed.
    pause
)
exit /b %project_exit_code%
