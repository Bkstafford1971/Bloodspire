@echo off
rem Incremental backup of the saves to the cloud-synced folder set in backup_config.json.
rem Used by the nightly scheduled task; safe to double-click any time.
cd /d "%~dp0"
python backup_saves.py
