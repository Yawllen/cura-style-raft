@echo off
setlocal
set "ORCA_DATA=%LOCALAPPDATA%\OrcaCuraRaft-2.5.4-a10"
set "RAFT_PLUGIN=%ORCA_DATA%\orca_plugins\cura_style_raft_prototype.whl"
set "RAFT_WHEEL=cura_style_raft_prototype-0.1.0a10-py3-none-any.whl"
set "ORCA_CURA_RAFT_ENGINE=%~dp0CuraEngine-5.13.0\CuraEngine.exe"
set "ORCA_CURA_RAFT_PORTABLE=1"
if not exist "%~dp0orca-slicer.exe" goto failed
if not exist "%ORCA_DATA%\" (
    "%~dp0python\python.exe" -I -B "%~dp0prepare_profiles.py" "%APPDATA%\OrcaSlicer" "%ORCA_DATA%" || goto failed
)
if not exist "%RAFT_PLUGIN%\.install_state.json" (
    if not exist "%RAFT_PLUGIN%\" mkdir "%RAFT_PLUGIN%" || goto failed
    copy /Y "%~dp0%RAFT_WHEEL%" "%RAFT_PLUGIN%\%RAFT_WHEEL%" >nul || goto failed
    copy /Y "%~dp0CuraRaft-install-state.json" "%RAFT_PLUGIN%\.install_state.json" >nul || goto failed
)
start "" "%~dp0orca-slicer.exe" --datadir "%ORCA_DATA%"
exit /b %errorlevel%

:failed
echo Unable to prepare the portable Cura Raft profile. Extract the whole ZIP and try again.
pause
exit /b 1
