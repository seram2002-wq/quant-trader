@echo off
rem team board data (data/artifact) refresh after market close - registered in Task Scheduler
rem log: data\logs\artifact_export.log
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
echo ==== %date% %time% >> data\logs\artifact_export.log
".venv\Scripts\python.exe" -m tools.artifact_export >> data\logs\artifact_export.log 2>&1
rem then push to the cloud server (does nothing until PUSH_HOST is set in .env)
".venv\Scripts\python.exe" -m tools.push_server >> data\logs\artifact_export.log 2>&1
