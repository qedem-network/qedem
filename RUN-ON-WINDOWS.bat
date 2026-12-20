@echo off
title Ownership Network - build and test
echo ==============================================================
echo  Ownership Network: build the node and test 4 validators
echo  Runs inside WSL (Ubuntu). Takes about 10-30 minutes.
echo  Keep this window open until it says Finished.
echo ==============================================================
where wsl >/dev/null 2>&1
if errorlevel 1 (
  echo WSL is not installed. Open PowerShell as administrator, run:  wsl --install
  echo then restart the computer and run this file again.
  pause
  exit /b 1
)
echo WSL distributions on this computer:
wsl -l -v
wsl --cd "%~dp0." -e bash -lc "bash scripts/run_all.sh"
echo.
echo Finished. Results are in the "results" folder next to this file.
pause
