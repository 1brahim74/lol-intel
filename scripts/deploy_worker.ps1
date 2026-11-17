$ErrorActionPreference = "Stop"

# Deploys the committed HEAD to the worker host (crawler + corpus database +
# counters refresh). See docs/WORKER_SPLIT.md. When a release changes the corpus
# schema, deploy the worker first: the site reads the corpus through a
# read-only replica, which only gets new tables from the worker.
$workerHost = "ubuntu@18.142.27.20"
$key = "$env:USERPROFILE\.ssh\lol-intel-lightsail.pem"

git diff --quiet
if ($LASTEXITCODE -ne 0) { throw "Commit tracked changes before deploying." }
$revision = (git rev-parse --short=12 HEAD).Trim()
if ($revision -notmatch "^[0-9a-f]+$") { throw "Could not resolve a revision." }

$archive = Join-Path $env:TEMP "lol-intel-$revision.tar"
try {
    git archive --format=tar --output=$archive HEAD
    scp -i $key $archive "${workerHost}:/tmp/lol-intel-$revision.tar"
    if ($LASTEXITCODE -ne 0) { throw "Archive upload failed." }
    ssh -i $key $workerHost "sudo tar -xf /tmp/lol-intel-$revision.tar -C /opt/lol-intel && sudo sed -i 's/\r$//' /opt/lol-intel/deploy/*.sh /opt/lol-intel/deploy/*.cron /opt/lol-intel/scripts/*.sh && sudo sh /opt/lol-intel/deploy/deploy_remote.sh $revision"
    if ($LASTEXITCODE -ne 0) { throw "Remote deployment failed." }
} finally {
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
}
