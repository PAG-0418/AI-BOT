#requires -Version 7.5
$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
 if(Get-NetTCPConnection -LocalPort 8009 -State Listen -ErrorAction SilentlyContinue){throw 'Operator port already used'}
 $env:OASIS_OPERATOR_CONFIG=(Resolve-Path ../.local/oasis-rag/operator.private.json).Path
 $env:OASIS_RAG_CONFIG=(Resolve-Path ../.local/oasis-rag/services.private.json).Path
 $env:PYTHONUTF8='1'
 $null=New-Item -ItemType Directory -Force output/oasis
 $stamp=[DateTime]::UtcNow.ToString('yyyyMMddHHmmss')
 $child=Start-Process (Resolve-Path venv/Scripts/python.exe).Path -ArgumentList @('-m','uvicorn','oasis.operator_api:app','--host','127.0.0.1','--port','8009','--no-access-log') -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -PassThru -RedirectStandardOutput "output/oasis/operator-$stamp.log" -RedirectStandardError "output/oasis/operator-$stamp.err.log"
 Write-Output "Oasis local operator PID $($child.Id), port8009. Publication requires guest RAG offline."
} finally {Pop-Location}
