<#
.SYNOPSIS
  Copy this computer's Pitwall data (knowledge base, timing data, tyre models, news archive) to the server once,
  so a fresh Oracle VM answers everything immediately instead of re-downloading for hours.

.EXAMPLE
  .\deploy\seed-server.ps1 -Server 203.0.113.10 -Key $HOME\.ssh\oracle_pitwall
  .\deploy\seed-server.ps1 -Server pitwall.duckdns.org -User ubuntu -Key .\ssh-key.key -IncludeRawDocuments

.NOTES
  Uses the ssh, scp and tar programs that come with Windows 10/11. Run it from the project folder. Your .env and
  API keys are never copied: only the cache folder's data is. The raw FIA PDFs (about 350 MB) are left out unless
  -IncludeRawDocuments is given; the server keeps their indexed text either way and downloads new ones itself.
#>
param(
    [Parameter(Mandatory)] [string] $Server,
    [string] $User = "ubuntu",
    [Parameter(Mandatory)] [string] $Key,
    [switch] $IncludeRawDocuments
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$cache = Join-Path $root "cache"
if (-not (Test-Path (Join-Path $cache "knowledge\chunks.jsonl"))) {
    throw "No knowledge base in $cache. Build it first: python -m pitwall.knowledge.ingest"
}

$items = "knowledge", "openf1", "models", "processed", "fastf1", "news_archive.jsonl", "news_seen.json", "news.json" |
    Where-Object { Test-Path (Join-Path $cache $_) }
$archive = Join-Path $env:TEMP "pitwall-seed.tgz"
$exclude = @()
if (-not $IncludeRawDocuments) { $exclude = @("--exclude", "knowledge/raw") }

Write-Host "Packing $($items -join ', ') ..."
& tar -czf $archive @exclude -C $cache @items
if ($LASTEXITCODE -ne 0) { throw "tar failed" }
Write-Host ("  {0:N0} MB" -f ((Get-Item $archive).Length / 1MB))

$target = "$User@$Server"
Write-Host "Uploading to $Server ..."
& scp -i $Key -o StrictHostKeyChecking=accept-new $archive "${target}:pitwall-seed.tgz"
if ($LASTEXITCODE -ne 0) { throw "upload failed" }

Write-Host "Unpacking into the pitwall-data volume ..."
$remote = @'
set -e
docker volume create pitwall-data >/dev/null
docker run --rm -v pitwall-data:/data -v "$HOME/pitwall-seed.tgz:/seed.tgz:ro" alpine \
  sh -c 'tar xzf /seed.tgz -C /data && chown -R 10001:10001 /data'
rm -f "$HOME/pitwall-seed.tgz"
if [ -f "$HOME/pitwall/deploy/docker-compose.yml" ] && [ -n "$(cd "$HOME/pitwall/deploy" && docker compose ps -q app)" ]; then
  cd "$HOME/pitwall/deploy" && docker compose restart app
fi
echo "Seeded."
'@
& ssh -i $Key $target $remote.Replace("`r", "")
if ($LASTEXITCODE -ne 0) { throw "unpacking on the server failed" }
Remove-Item $archive
Write-Host "Done: the server has this computer's knowledge base and race data."
