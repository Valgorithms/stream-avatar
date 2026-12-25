param(
    [string]$Python = '',
    [switch]$AllowGplDev,
    [switch]$BuildWeb,
    [string]$OutputRoot = 'dist'
)

$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

# Resolve Python explicitly (never invoke bare python/python3 on Windows).
if (-not $Python) {
    $VenvPython = Join-Path $RepoRoot '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $VenvPython) {
        $Python = $VenvPython
    } else {
        throw "Python interpreter not found at $VenvPython. Pass -Python <path> or run setup.bat first."
    }
}
if (-not (Test-Path -LiteralPath $Python)) {
    throw "Specified Python interpreter does not exist: $Python"
}

$Version = (& $Python -c "import streamavatar; print(streamavatar.__version__)" 2>&1).Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) {
    throw "Could not read streamavatar.__version__ using $Python"
}

# 1. License audit (blocks unless clean or -AllowGplDev is explicitly passed).
$AuditScript = Join-Path $RepoRoot 'packaging\audit_licenses.py'
$AuditArgs = @($AuditScript, '--repo-root', $RepoRoot)
if ($AllowGplDev) {
    $AuditArgs += '--allow-gpl-dev'
}
Write-Host "Running license audit..."
& $Python @AuditArgs
if ($LASTEXITCODE -ne 0) {
    throw "License audit failed (exit $LASTEXITCODE). Remediate GPL/nonfree issues or pass -AllowGplDev for dev staging."
}

# 2. Check or build web/stage.bundle.js.
$BundlePath = Join-Path $RepoRoot 'streamavatar\webroot\stage.bundle.js'
if ($BuildWeb -or -not (Test-Path -LiteralPath $BundlePath)) {
    $WebDir = Join-Path $RepoRoot 'web'
    $Npm = (Get-Command npm -ErrorAction SilentlyContinue).Source
    if (-not $Npm) {
        throw "npm is required to build web/stage.bundle.js."
    }
    Push-Location -LiteralPath $WebDir
    try {
        if (Test-Path -LiteralPath (Join-Path $WebDir 'package-lock.json')) {
            & $Npm ci
        } else {
            & $Npm install
        }
        if ($LASTEXITCODE -ne 0) { throw "npm install failed ($LASTEXITCODE)" }
        & $Npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed ($LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
}
if (-not (Test-Path -LiteralPath $BundlePath)) {
    throw "Missing web bundle: $BundlePath"
}

# 3. Prepare staging directory.
$StageRoot = if ([System.IO.Path]::IsPathRooted($OutputRoot)) {
    $OutputRoot
} else {
    Join-Path $RepoRoot $OutputRoot
}
$StageDir = Join-Path $StageRoot "stream-avatar-$Version-windows"
if (Test-Path -LiteralPath $StageDir) {
    Remove-Item -LiteralPath $StageDir -Recurse -Force
}
New-Item -ItemType Directory -Path $StageDir -Force | Out-Null

# 4. Copy streamavatar/ excluding bytecode caches and non-sample avatar/art files.
$ArtExtensions = @('.vrm', '.vrma', '.vrca', '.glb', '.gltf', '.fbx', '.blend', '.blend1', '.unitypackage', '.spp', '.psd', '.kra', '.clip')
$SrcAppDir = Join-Path $RepoRoot 'streamavatar'
$DstAppDir = Join-Path $StageDir 'streamavatar'
New-Item -ItemType Directory -Path $DstAppDir -Force | Out-Null

Get-ChildItem -LiteralPath $SrcAppDir -Recurse -Force | ForEach-Object {
    $Rel = $_.FullName.Substring($SrcAppDir.Length).TrimStart('\', '/')
    $Parts = $Rel -split '[\\/]'
    if ($Parts -contains '__pycache__' -or $Parts -contains '.pytest_cache') {
        return
    }
    $Target = Join-Path $DstAppDir $Rel
    if ($_.PSIsContainer) {
        New-Item -ItemType Directory -Path $Target -Force | Out-Null
        return
    }
    if ($_.Extension -eq '.pyc') {
        return
    }
    if ($ArtExtensions -contains $_.Extension.ToLowerInvariant()) {
        $NormRel = $Rel.Replace('\', '/')
        if ($NormRel -ne 'webroot/sample.vrm') {
            return
        }
    }
    $Parent = Split-Path -Parent $Target
    if (-not (Test-Path -LiteralPath $Parent)) {
        New-Item -ItemType Directory -Path $Parent -Force | Out-Null
    }
    Copy-Item -LiteralPath $_.FullName -Destination $Target -Force
}

# 5. Copy Stream Deck plugin archive(s).
$DeckDir = Join-Path $RepoRoot 'streamdeck'
if (Test-Path -LiteralPath $DeckDir) {
    $DeckFiles = Get-ChildItem -LiteralPath $DeckDir -Filter '*.streamDeckPlugin' -File
    if ($DeckFiles) {
        $DstDeckDir = Join-Path $StageDir 'streamdeck'
        New-Item -ItemType Directory -Path $DstDeckDir -Force | Out-Null
        foreach ($f in $DeckFiles) {
            Copy-Item -LiteralPath $f.FullName -Destination (Join-Path $DstDeckDir $f.Name) -Force
        }
    }
}

# 6. Copy top-level runtime files.
$RootFiles = @(
    'rigmesh-jobs.json',
    'LICENSE',
    'THIRD_PARTY.md',
    'README.md',
    'setup.bat',
    'start.bat',
    'help-main-computer.bat',
    'help-at-sign-in.bat',
    'requirements.txt'
)
foreach ($FileName in $RootFiles) {
    $SrcFile = Join-Path $RepoRoot $FileName
    if (-not (Test-Path -LiteralPath $SrcFile)) {
        throw "Required release file missing: $SrcFile"
    }
    Copy-Item -LiteralPath $SrcFile -Destination (Join-Path $StageDir $FileName) -Force
}

# 7. Write RIGMESH_INSTALL.txt.
$RigmeshInstall = @"
Optional Rigmesh Windows Setup
==============================

Stream Avatar works standalone with setup.bat and start.bat.
To pair with Rigmesh for multi-PC tracking offload, Rigmesh Audio, or
Android/stream integration, install Rigmesh on Windows using its installer:

  external/rigmesh/scripts/install-windows.ps1
  (or from https://github.com/Valgorithms/rigmesh)

Example:
  powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1

To register Stream Avatar's tracking worker with Rigmesh, pass:
  --jobs-config <path-to-rigmesh-jobs.json>

See docs/COMPUTERS.md and docs/PACKAGING.md in the source repository for details.
"@
Set-Content -LiteralPath (Join-Path $StageDir 'RIGMESH_INSTALL.txt') -Value $RigmeshInstall -Encoding UTF8

# 8. Safety checks: never stage data/, .env, bench-*.json, or non-sample .vrm files.
$StagedAll = Get-ChildItem -LiteralPath $StageDir -Recurse -Force
foreach ($item in $StagedAll) {
    $rel = $item.FullName.Substring($StageDir.Length).TrimStart('\', '/').Replace('\', '/')
    if ($rel -eq 'data' -or $rel.StartsWith('data/')) {
        throw "Refusing package: forbidden data/ path staged: $rel"
    }
    if ($item.Name -eq '.env' -or $item.Name -like 'bench-*.json') {
        throw "Refusing package: forbidden file staged: $rel"
    }
    if (-not $item.PSIsContainer -and $item.Extension.ToLowerInvariant() -eq '.vrm' -and $rel -ne 'streamavatar/webroot/sample.vrm') {
        throw "Refusing package: non-sample VRM staged: $rel"
    }
}

# 9. Generate SHA256SUMS.txt over all staged files (excluding SHA256SUMS.txt itself).
$SumsPath = Join-Path $StageDir 'SHA256SUMS.txt'
$StagedFiles = Get-ChildItem -LiteralPath $StageDir -Recurse -File |
    Where-Object { $_.FullName -ne $SumsPath } |
    Sort-Object { $_.FullName.Substring($StageDir.Length).TrimStart('\', '/').Replace('\', '/') }

$Lines = New-Object System.Collections.Generic.List[string]
foreach ($file in $StagedFiles) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    $rel = $file.FullName.Substring($StageDir.Length).TrimStart('\', '/').Replace('\', '/')
    $Lines.Add("$hash  $rel")
}
[System.IO.File]::WriteAllLines($SumsPath, $Lines, (New-Object System.Text.UTF8Encoding($false)))

$ModeNote = if ($AllowGplDev) { 'DEV ONLY (-AllowGplDev passed)' } else { 'AUDIT CLEAN' }
Write-Host "Staged $Version ($ModeNote): $StageDir"
Write-Host "Files hashed: $($StagedFiles.Count) -> $SumsPath"
