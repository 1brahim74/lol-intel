$ErrorActionPreference = "Stop"

git diff --quiet
if ($LASTEXITCODE -ne 0) { throw "Commit tracked changes before deploying." }
$revision = (git rev-parse --short=12 HEAD).Trim()
if ($revision -notmatch "^[0-9a-f]+$") { throw "Could not resolve a revision." }

$archive = Join-Path $env:TEMP "lol-intel-$revision.tar"
try {
    git archive --format=tar --output=$archive HEAD
    scp -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" `
        $archive "ubuntu@52.74.208.5:/tmp/lol-intel-$revision.tar"
    if ($LASTEXITCODE -ne 0) { throw "Archive upload failed." }
    ssh -i "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem" `
        ubuntu@52.74.208.5 "sudo tar -xf /tmp/lol-intel-$revision.tar -C /opt/lol-intel && sudo sed -i 's/\r$//' /opt/lol-intel/deploy/*.sh /opt/lol-intel/deploy/*.cron /opt/lol-intel/scripts/*.sh && sudo sh /opt/lol-intel/deploy/deploy_remote.sh $revision"
    if ($LASTEXITCODE -ne 0) { throw "Remote deployment failed." }
    & "$PSScriptRoot\smoke_production.ps1"
} finally {
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
}
