# Checks every file against MANIFEST.sha256, then writes __NAME___LOCAL.xml with the paths of this folder.
$ErrorActionPreference = 'Stop'
$pkg = Split-Path -Parent $PSScriptRoot
$utf8 = New-Object System.Text.UTF8Encoding $false
$bad = @(); $n = 0
Write-Host "Checking $pkg"
foreach ($line in [IO.File]::ReadAllLines((Join-Path $pkg 'MANIFEST.sha256'), $utf8)) {
    if ($line.Trim() -eq '') { continue }
    $hash = $line.Substring(0, 64); $rel = $line.Substring(66); $n++
    $p = Join-Path $pkg $rel
    if (-not (Test-Path -LiteralPath $p)) { $bad += "missing  $rel" }
    elseif ((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower() -ne $hash) { $bad += "damaged  $rel" }
}
if ($bad.Count -gt 0) {
    $bad | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
    Write-Host "$($bad.Count) of $n files are missing or damaged. Copy the package again." -ForegroundColor Red
    exit 1
}
Write-Host "All $n files are here and in one piece." -ForegroundColor Green

$parts = (Resolve-Path -LiteralPath $pkg).ProviderPath.TrimEnd('\').Split('\')
if ($pkg.StartsWith('\\')) { $root = 'file:/'; $parts = @($parts | Select-Object -Skip 2) }       # network folder
else { $root = 'file://localhost/' + $parts[0].TrimEnd(':') + '%3a'; $parts = @($parts | Select-Object -Skip 1) }
foreach ($s in $parts) { $root += '/' + [Uri]::EscapeDataString($s) }
$xml = [IO.File]::ReadAllText((Join-Path $pkg '__NAME__.xml'), $utf8)
[IO.File]::WriteAllText((Join-Path $pkg '__NAME___LOCAL.xml'), $xml.Replace('__OLDROOT__', $root + '/'), $utf8)
Write-Host "Now in Premiere: File > Import > __NAME___LOCAL.xml" -ForegroundColor Green
