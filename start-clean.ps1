$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

Get-CimInstance Win32_Process |
    Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*bot.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Sleep -Seconds 2
& .\.venv312\Scripts\python.exe bot.py
