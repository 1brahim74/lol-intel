$ErrorActionPreference = "Stop"

$health = Invoke-RestMethod "https://laninglab.com/api/healthz"
if ($health.status -ne "ok") { throw "Health endpoint is not OK" }

$tier = Invoke-RestMethod "https://laninglab.com/api/v1/counters/tier-list?role=TOP&band=HIGH&region=ALL"
if (-not $tier.refreshed_at) { throw "Tier-list response has no refresh timestamp" }
$refreshed = if ($tier.refreshed_at -is [DateTime]) {
    [DateTimeOffset]$tier.refreshed_at
} else {
    [DateTimeOffset]::Parse(
        [string]$tier.refreshed_at,
        [Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::RoundtripKind
    )
}
$age = [DateTimeOffset]::UtcNow - $refreshed.ToUniversalTime()
if ($age.TotalMinutes -gt 15) {
    throw "Tier-list aggregates are $([math]::Round($age.TotalMinutes, 1)) minutes stale"
}

foreach ($url in @(
    "https://laninglab.com/",
    "https://laninglab.com/tier-list",
    "https://laninglab.com/sitemap.xml",
    "https://laninglab.com/robots.txt"
)) {
    $response = Invoke-WebRequest $url
    if ($response.StatusCode -ne 200) { throw "$url returned $($response.StatusCode)" }
}

Write-Output "Production smoke test passed; aggregate age is $([math]::Round($age.TotalMinutes, 1)) minutes."
