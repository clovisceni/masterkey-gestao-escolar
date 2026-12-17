@echo off
setlocal
pushd "%~dp0"
if errorlevel 1 (
    echo ERRO: nao foi possivel acessar a pasta do aplicativo.
    echo Confira se a unidade ou pasta de rede esta disponivel.
    pause
    exit /b 1
)

if not exist "requirements.txt" (
    echo ERRO: requirements.txt nao foi encontrado na pasta do aplicativo.
    goto erro
)
if not exist "app.py" (
    echo ERRO: app.py nao foi encontrado na pasta do aplicativo.
    goto erro
)

title MasterKey Gestao Escolar
echo ==========================================
echo       MASTERKEY - GESTAO ESCOLAR
echo ==========================================
echo.
echo Preparando o sistema...

where py >nul 2>nul
if not errorlevel 1 (
    py -3 -m pip install -r requirements.txt
    if errorlevel 1 goto erro
    set "PYTHON_CMD=py -3"
) else (
    python -m pip install -r requirements.txt
    if errorlevel 1 goto erro
    set "PYTHON_CMD=python"
)

echo.
echo Iniciando o servidor...
echo O navegador sera aberto automaticamente quando o site estiver pronto.
echo.
echo Endereco local: http://127.0.0.1:5000
echo Consulte o endereco IPv4 exibido pelo servidor para acesso pela rede.
echo.

start "" /b powershell.exe -NoProfile -WindowStyle Hidden -Command "$u='http://127.0.0.1:5000'; for($i=0;$i -lt 90;$i++){try{$r=Invoke-WebRequest -Uri $u -TimeoutSec 2; if($r.StatusCode -ge 200){Start-Process $u; exit}}catch{}; Start-Sleep -Seconds 1}"

%PYTHON_CMD% app.py
goto fim

:erro
echo.
echo Nao foi possivel iniciar o MasterKey.
echo Confira as mensagens acima e as dependencias em requirements.txt.

:fim
popd
echo.
echo O servidor foi encerrado. Pressione qualquer tecla para fechar.
pause >nul
endlocal
