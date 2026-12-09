# Clipper engine launcher (Windows). Creates .venv on first run, starts the app, opens the simple UI.
# Python 3.14+ is NOT supported yet (some packages have no wheels) — this finds a 3.10–3.13 python instead
# of blindly using whatever `python` is on PATH.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Real-Python {
    # a working python 3.10 to 3.13 (3.14+ has no wheels for some packages yet) that is NOT the Microsoft Store stub
    $cands = @()
    foreach ($n in @('python', 'python3')) {
        $c = Get-Command $n -ErrorAction SilentlyContinue
        if ($c -and $c.Source -notmatch 'WindowsApps') { $cands += $c.Source }
    }
    $cands += @(Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName)
    $cands += @(Get-ChildItem "$env:ProgramFiles\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | ForEach-Object FullName)
    foreach ($p in $cands) {
        try {
            $v = & $p -c "import sys;print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and [version]$v -ge [version]'3.10' -and [version]$v -lt [version]'3.14') { return $p }
        } catch {}
    }
    return $null
}

if (-not (Test-Path .venv/Scripts/python.exe)) {
    $py = Real-Python
    if (-not $py) {
        throw "Python 3.10-3.13 not found. Install Python 3.12 from https://www.python.org/downloads/ (tick 'Add python.exe to PATH'), then run this again. Python 3.14+ is not supported yet."
    }
    Write-Host "Creating the private Python environment with $py (first run installs packages, a few minutes)..."
    & $py -m venv .venv
    .venv/Scripts/python.exe -m pip install -r requirements.txt
}
if (-not $env:NEONCLIPPING_PORT) {
    $port = 8770
    $busy = Get-NetTCPConnection -LocalPort 8770 -State Listen -ErrorAction SilentlyContinue
    if ($busy) { $port = 8771 }
    $env:NEONCLIPPING_PORT = "$port"
}
$env:NEONCLIPPING_NO_AUTOUPDATE = '1'   # Clipper ships its own updates; never auto-update from upstream NeonClipping
Start-Process "http://127.0.0.1:$env:NEONCLIPPING_PORT/simple"
.venv/Scripts/python.exe app.py
