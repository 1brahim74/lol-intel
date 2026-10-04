param([ValidatePattern("^[0-9a-f]+$")][string]$Revision = "")
$ErrorActionPreference = "Stop"

$suffix = if ($Revision) { " $Revision" } else { "" }
ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" `
    ubuntu@52.74.208.5 "sudo sh /opt/lol-intel/deploy/rollback_remote.sh$suffix"
if ($LASTEXITCODE -ne 0) { throw "Remote rollback failed." }
& "$PSScriptRoot\smoke_production.ps1"
