$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

Get-CimInstance Win32_Process |
    Where-Object { ($_.Name -eq 'java.exe' -and $_.CommandLine -like '*Lavalink*') -or ($_.Name -eq 'python.exe' -and $_.CommandLine -like '*bot.py*') } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }

Start-Sleep -Seconds 2

$java = 'C:\temurin21\jdk-21.0.13.1+2\bin\java.exe'
Start-Process -FilePath $java -ArgumentList '-jar','C:\lavalink\Lavalink.jar' -WorkingDirectory 'C:\lavalink' -WindowStyle Hidden

Start-Sleep -Seconds 25

try {
    $lavalinkPassword = $env:LAVALINK_PASSWORD
    if (-not $lavalinkPassword) {
        throw 'LAVALINK_PASSWORD is not set in the environment.'
    }
    Invoke-RestMethod -Uri 'http://127.0.0.1:2333/v4/info' -Headers @{Authorization=$lavalinkPassword} -TimeoutSec 5 | Out-Null
} catch {
    throw 'Lavalink did not open port 2333 after startup.'
}

& .\.venv312\Scripts\python.exe bot.py
