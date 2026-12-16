#requires -Version 5.1
<#
Build an unpacked Windows x64 distribution. Run in PowerShell, e.g.
  .\build.ps1 -Name Luch2 -OutDir D:\Builds -RuntimeDir D:\LuchAssets
The final folder must not exist. See licenses\BUILD.txt for dependencies.
#>
[CmdletBinding()]
param(
    [ValidatePattern('^[\p{L}\d][\p{L}\d_-]{0,62}$')]
    [string] $Name = 'Luch2',
    [string] $OutDir = (Join-Path (Split-Path -Parent $PSScriptRoot) 'outputs'),
    [string] $RuntimeDir = $PSScriptRoot,
    [switch] $CheckOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($Name -match '^(CON|PRN|AUX|NUL|LPT\d|COM\d)$') { throw 'Reserved Windows file name.' }
if (-not [Environment]::Is64BitProcess) { throw 'Run this in 64-bit PowerShell.' }
$OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
$final = Join-Path $OutDir $Name
if (Test-Path -LiteralPath $final) { throw "Destination already exists: $final" }
$RuntimeDir = (Resolve-Path -LiteralPath $RuntimeDir).ProviderPath
$source = Join-Path $PSScriptRoot 'src'
$entry = Join-Path $source 'main.py'
$icon = Join-Path $source 'luch.ico'
$python = Join-Path $PSScriptRoot 'venv\Scripts\python.exe'
$notices = Join-Path $PSScriptRoot 'licenses'
$manifest = Join-Path $notices 'runtime-sha256.txt'
foreach ($required in @($python, $manifest, (Join-Path $notices 'requirements.lock'),
                         (Join-Path $notices 'Vosk-model-Apache-2.0.txt'),
                         (Join-Path $notices 'Vosk-model-source.txt'))) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Missing $required" }
}

# Include only the reviewed runtime files from the original archives. The
# manifest has relative paths and covers the DLLs, server, licence and ASR data.
$assets = [ordered]@{}
foreach ($line in Get-Content -LiteralPath $manifest) {
    if ($line -notmatch '^([a-f0-9]{64})  ((?:engine|model-ru)/[a-zA-Z0-9._+/-]+)$') {
        throw "Invalid manifest line: $line"
    }
    $sha = $Matches[1]
    $rel = $Matches[2]
    if ($rel.Contains('..') -or $assets.Contains($rel)) { throw "Unsafe or duplicate path: $rel" }
    if ($rel.StartsWith('engine/') -and $rel -notmatch '^engine/([^/]+\.dll|llama-server\.exe|LICENSE[^/]*)$') {
        throw "Unexpected engine file: $rel"
    }
    $file = Join-Path $RuntimeDir $rel
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $sha) { throw "Checksum mismatch: $rel" }
    $assets[$rel] = $file
}
foreach ($key in @('engine/llama-server.exe', 'engine/llama-server-impl.dll', 'model-ru/am/final.mdl')) {
    if (-not $assets.Contains($key)) { throw "Missing manifest entry: $key" }
}
$assets['model-ru/LICENSE-APACHE-2.0.txt'] = Join-Path $notices 'Vosk-model-Apache-2.0.txt'
$assets['model-ru/SOURCE.txt'] = Join-Path $notices 'Vosk-model-source.txt'
Write-Host "Runtime checked. Preparing $($assets.Count) files."

# GetModule writes the Python COM wrappers into a fresh environment if missing.
# Static analysis alone cannot find the typelib generated at runtime.
$preflight = @'
from importlib.metadata import version
from pathlib import Path
import sys, struct
if sys.version_info[:2] != (3, 12) or struct.calcsize('P') != 8:
    raise SystemExit('Use CPython 3.12 x64.')
for line in Path(sys.argv[1]).read_text(encoding='utf-8-sig').splitlines():
    package, wanted = line.split('==')
    if version(package) != wanted:
        raise SystemExit(f'Expected {package}=={wanted}. See licenses/BUILD.txt.')
import comtypes.client
comtypes.client.GetModule('UIAutomationCore.dll')
import comtypes.gen.UIAutomationClient
import comtypes.gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0
import _sounddevice, _sounddevice_data, win32timezone, PyInstaller
from PySide6 import QtCore, QtGui, QtWidgets, QtSvg
'@
& $python -B -c $preflight (Join-Path $notices 'requirements.lock')
if ($LASTEXITCODE -ne 0) { throw 'Python preflight failed.' }
foreach ($required in @($entry, $icon)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) { throw "Missing $required" }
}
if ($CheckOnly) { Write-Host "Preflight passed. Output would be $final"; return }

$scratch = Join-Path $PSScriptRoot ('build-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $scratch
$spec = Join-Path $scratch 'spec'
$null = New-Item -ItemType Directory -Path $spec
$dist = Join-Path $scratch 'dist'
$options = @(
    '--name', $Name, '--onedir', '--windowed', '--noupx',
    '--icon', $icon, '--add-data', ($icon + ':.'),
    '--paths', $source, '--distpath', $dist, '--workpath', (Join-Path $scratch 'work'),
    '--specpath', $spec,
    '--hidden-import', 'comtypes.gen.UIAutomationClient',
    '--hidden-import', 'comtypes.gen._944DE083_8FB8_45CF_BCB7_C477ACB2F897_0_1_0',
    '--hidden-import', 'comtypes.gen._00020430_0000_0000_C000_000000000046_0_2_0',
    '--hidden-import', 'win32timezone', '--hidden-import', '_sounddevice',
    '--hidden-import', 'PySide6.QtCore', '--hidden-import', 'PySide6.QtGui',
    '--hidden-import', 'PySide6.QtWidgets', '--hidden-import', 'PySide6.QtSvg',
    '--collect-all', 'vosk', '--collect-all', '_sounddevice_data', $entry
)
& $python -B -m PyInstaller @options
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed. See $scratch" }
$bundle = Join-Path $dist $Name
foreach ($required in @("$Name.exe", '_internal\luch.ico', '_internal\vosk\libvosk.dll',
                         '_internal\_sounddevice_data\portaudio-binaries\libportaudio64bit.dll',
                         '_internal\PySide6\Qt6Core.dll', '_internal\PySide6\Qt6Widgets.dll')) {
    if (-not (Test-Path -LiteralPath (Join-Path $bundle $required) -PathType Leaf)) {
        throw "Incomplete bundle. Missing $required in $bundle"
    }
}
foreach ($rel in $assets.Keys) {
    $dest = Join-Path $bundle $rel
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
    [IO.File]::Copy($assets[$rel], $dest, $false)
}
Copy-Item -LiteralPath $notices -Destination (Join-Path $bundle 'licenses') -Recurse

Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docs\guide.md') -Destination (Join-Path $bundle 'Readme.md')
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'docs\preview.png') -Destination (Join-Path $bundle 'Preview.png')

# Reserve the final path without -Force. Never replace a live installation.
$null = [IO.Directory]::CreateDirectory($OutDir)
$null = New-Item -Path $final -ItemType Directory
foreach ($node in Get-ChildItem -LiteralPath $bundle -Force) {
    Copy-Item -LiteralPath $node.FullName -Destination $final -Recurse
}
Write-Output (Join-Path $final ($Name + '.exe'))
