$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$bat = Join-Path $root 'iniciar_servidor.bat'
$startup = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startup 'MasterKey Servidor.lnk'
$ws = New-Object -ComObject WScript.Shell
$shortcut = $ws.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $bat
$shortcut.WorkingDirectory = $root
$shortcut.WindowStyle = 7
$shortcut.Description = 'Inicia o servidor local do MasterKey Gestão Escolar'
$shortcut.Save()
Write-Host 'Inicializacao configurada para a conta atual.' -ForegroundColor Green
Write-Host 'O MasterKey iniciara quando este usuario entrar no Windows.'
Write-Host 'Para funcionar, o computador precisa permanecer ligado e conectado a rede.'
Read-Host 'Pressione Enter para fechar'
