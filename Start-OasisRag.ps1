#requires -Version 7.5
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
 if(Get-NetTCPConnection -LocalPort 8008 -State Listen -ErrorAction SilentlyContinue){throw 'Port 8008 already used; no duplicate started'}
 $env:OASIS_RAG_CONFIG=(Resolve-Path ../.local/oasis-rag/runtime.private.json).Path
 $env:PYTHONUTF8='1'
 $null=New-Item -ItemType Directory -Force output/oasis
 $oasisStamp=[DateTime]::UtcNow.ToString('yyyyMMddHHmmss')
 $oasisPython=(Resolve-Path venv/Scripts/python.exe).Path
 $oasisChild=Start-Process $oasisPython -ArgumentList @('-m','uvicorn','oasis.api:app','--host','127.0.0.1','--port','8008','--no-access-log') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput "output/oasis/server-$oasisStamp.log" -RedirectStandardError "output/oasis/server-$oasisStamp.err.log"
 Write-Output "Oasis private RAG PID $($oasisChild.Id): 127.0.0.1:8008"
} finally {Pop-Location}
