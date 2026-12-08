param(
    [string] $Python = 'python',
    [string] $Iscc,
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string] $Version = '1.0.1'
)

$ErrorActionPreference = 'Stop'
$pythonCommand = (Get-Command $Python -ErrorAction Stop).Source
$installerCompiler = if ($Iscc) { (Get-Command $Iscc -ErrorAction Stop).Source }
$originalTcl = $env:TCL_LIBRARY
$originalTk = $env:TK_LIBRARY
Push-Location -LiteralPath $PSScriptRoot
try {
    $build = Join-Path $PSScriptRoot '.build'
    New-Item -ItemType Directory -Force -Path $build | Out-Null
    $icon = Join-Path $build 'LGWashMonitor.ico'

    & $pythonCommand -c 'from lg_wash_monitor import dibujar_icono; import sys; dibujar_icono().save(sys.argv[1])' $icon
    if ($LASTEXITCODE -ne 0) { throw 'Falló la generación del icono.' }

    $pythonBase = & $pythonCommand -c 'import sys; print(sys.base_prefix)'
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo ubicar el entorno de Python.' }
    $opciones = @(
        '--noconfirm', '--windowed', '--onefile', '--noupx', '--name', 'LGWashMonitor',
        '--icon', $icon, '--specpath', $build, '--workpath', (Join-Path $build 'final'),
        '--distpath', (Join-Path $PSScriptRoot 'dist')
    )
    $certificados = Join-Path $pythonBase 'Lib/codex-rejected-cas.pem'
    if (Test-Path -LiteralPath $certificados) {
        $opciones += '--add-data', "$certificados;."
        $tclLocal = Join-Path $build 'tcl'
        if (!(Test-Path -LiteralPath $tclLocal)) {
            Copy-Item -LiteralPath (Join-Path $pythonBase 'tcl') -Destination $tclLocal -Recurse
        }
        $env:TCL_LIBRARY = Join-Path $tclLocal 'tcl8.6'
        $env:TK_LIBRARY = Join-Path $tclLocal 'tk8.6'
    }
    & $pythonCommand -m PyInstaller @opciones lg_wash_monitor.py
    if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación del ejecutable.' }

    if ($installerCompiler) {
        & $installerCompiler "/DAppVersion=$Version" LGWashMonitor.iss
        if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación del instalador.' }
    }
} finally {
    $env:TCL_LIBRARY = $originalTcl
    $env:TK_LIBRARY = $originalTk
    Pop-Location
}
