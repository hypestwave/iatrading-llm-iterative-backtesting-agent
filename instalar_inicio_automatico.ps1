$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $MyInvocation.MyCommand.Path
$startup = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startup 'IATRADING.lnk'
$pythonw = 'C:\iatrading_venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $pythonw)) {
    $command = Get-Command pythonw.exe -ErrorAction Stop
    $pythonw = $command.Source
}
$ui = Join-Path $project 'iatrading_ui.py'
if (-not (Test-Path -LiteralPath $ui)) { throw "No se encontró la interfaz: $ui" }

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = ('"{0}"' -f $ui)
$shortcut.WorkingDirectory = $project
$shortcut.Description = 'Inicia IATRADING y su agente local al iniciar sesión en Windows.'
$shortcut.WindowStyle = 7
$shortcut.Save()
Write-Output "Inicio automático instalado para esta cuenta: $shortcutPath"
Write-Output 'La UI inicia el agente automáticamente después de abrirse.'
