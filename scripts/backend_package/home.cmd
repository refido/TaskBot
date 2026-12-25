@echo off
setlocal
set /p TASKBOT_ACTIVE=<"%~dp0selection.txt"
"%~dp0versions\%TASKBOT_ACTIVE%\taskbot.cmd" %*
