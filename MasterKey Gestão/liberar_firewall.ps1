$ErrorActionPreference = 'Stop'
$ruleName = 'MasterKey Gestao Escolar TCP 5000 (Rede Privada)'

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Start-Process powershell.exe -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',"`"$PSCommandPath`"")
    exit
}

$profiles = Get-NetConnectionProfile
Write-Host 'Perfis de rede encontrados:' -ForegroundColor Cyan
$profiles | Format-Table Name, InterfaceAlias, NetworkCategory
if (($profiles | Where-Object {$_.NetworkCategory -eq 'Public'}).Count -gt 0) {
    Write-Warning 'Existe uma rede marcada como Publica. Por seguranca, este script NAO altera esse perfil.'
    Write-Host 'No Windows, altere somente a rede local confiavel da escola para Privada e execute este script novamente.'
    Read-Host 'Pressione Enter para sair'
    exit
}

Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5000 -Profile Private -RemoteAddress LocalSubnet | Out-Null
Write-Host 'Regra criada: TCP 5000, somente perfil Privado e sub-rede local.' -ForegroundColor Green
Read-Host 'Pressione Enter para fechar'
