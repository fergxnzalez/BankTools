@echo off
cd /d "%~dp0"
rem 1) Private environment created by Install_Windows.bat
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" BankTools.py
  exit /b
)
rem 2) No private environment: use the Python already installed if it has the libraries
py -3 -c "import tkinter, openpyxl, xlrd, xlwt" >nul 2>&1
if not errorlevel 1 (
  start "" pyw -3 BankTools.py
  exit /b
)
rem 3) Otherwise install (needs Internet once)
echo BankTools is not installed yet. Starting the installer...
call Install_Windows.bat
