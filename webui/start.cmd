@echo off
rem 总控台启动器。必须从计划任务拉起，不能由受限制的会话直接启动。
rem 否则会话一结束进程就失去创建子进程的能力，渲染会报「ffmpeg 失败（码 5）」。

setlocal
set TASK=FramePilotConsole
set DIR=%~dp0..
for %%I in ("%DIR%") do set DIR=%%~fI

where python >nul 2>nul
if errorlevel 1 (
  echo [x] 找不到 python，请先在 PATH 里配好 Python 3.11+。
  pause
  exit /b 1
)

for /f "delims=" %%I in ('where python') do (
  set PY=%%I
  goto :got
)
:got

schtasks /Query /TN "%TASK%" >nul 2>nul
if errorlevel 1 (
  echo [i] 首次使用，正在注册计划任务 %TASK% ...
  powershell -NoProfile -Command ^
    "$p='%PY%'; $d='%DIR%';" ^
    "$a=New-ScheduledTaskAction -Execute $p -Argument ('-X utf8 -u \"'+$d+'\webui\server.py\"') -WorkingDirectory $d;" ^
    "$t=New-ScheduledTaskTrigger -Once -At (Get-Date).AddYears(5);" ^
    "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew;" ^
    "Register-ScheduledTask -TaskName '%TASK%' -Action $a -Trigger $t -Settings $s -Force | Out-Null"
  if errorlevel 1 (
    echo [x] 注册失败。请在 PowerShell 里手动执行 README 里的注册命令。
    pause
    exit /b 1
  )
)

schtasks /Run /TN "%TASK%" >nul 2>nul
if errorlevel 1 (
  echo [x] 启动失败，任务 %TASK% 没能跑起来。
  pause
  exit /b 1
)

echo [ok] 总控台已启动，请在浏览器打开 http://127.0.0.1:8790/
timeout /t 2 >nul
endlocal
