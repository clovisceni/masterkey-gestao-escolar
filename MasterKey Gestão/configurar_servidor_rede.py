from pathlib import Path
from datetime import datetime
import shutil
import re
import sys

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app.py"
REQ = ROOT / "requirements.txt"
BAT = ROOT / "iniciar_servidor.bat"

if not APP.exists():
    print("ERRO: app.py não foi encontrado.")
    print(r"Coloque este arquivo na pasta C:\\Alunos\\MasterKey Gestão, junto de app.py.")
    input("Pressione Enter para sair...")
    sys.exit(1)

source = APP.read_text(encoding="utf-8")
start = source.rfind("if __name__=='__main__':")
if start < 0:
    start = source.rfind('if __name__ == "__main__":')
if start < 0:
    print("ERRO: não encontrei o bloco de inicialização esperado no app.py.")
    print("Nenhum arquivo foi alterado.")
    input("Pressione Enter para sair...")
    sys.exit(1)

backup_dir = ROOT / "backups" / ("antes_config_rede_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
backup_dir.mkdir(parents=True, exist_ok=True)
shutil.copy2(APP, backup_dir / "app.py")
if REQ.exists():
    shutil.copy2(REQ, backup_dir / "requirements.txt")
if BAT.exists():
    shutil.copy2(BAT, backup_dir / "iniciar.bat")

new_block = r'''if __name__=='__main__':
    host='0.0.0.0'
    port=5000
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=0.4):
            print('O MasterKey ja esta aberto em http://127.0.0.1:5000')
            raise SystemExit(0)
    except OSError:
        pass

    threading.Thread(target=automatic_backup_loop,daemon=True,name='masterkey-backup').start()

    from waitress import serve

    print()
    print('MasterKey Gestao Escolar iniciado.')
    print('Acesso neste computador:')
    print('http://127.0.0.1:5000')
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.connect(('8.8.8.8',80))
        lan_ip=s.getsockname()[0]
        s.close()
        print('Acesso pelos outros computadores da rede:')
        print(f'http://{lan_ip}:5000')
    except OSError:
        print('Nao foi possivel detectar o IPv4 automaticamente. Consulte ipconfig.')
    print('Mantenha esta janela aberta enquanto o sistema estiver em uso.')
    print('Para abrir pelo VS Code: segure CTRL e clique em um dos enderecos acima.')
    print()
    serve(app, host=host, port=port, threads=8)
'''
APP.write_text(source[:start] + new_block, encoding="utf-8")

requirements = REQ.read_text(encoding="utf-8") if REQ.exists() else ""
if not re.search(r"(?im)^\s*waitress\s*[<=>~!]", requirements):
    requirements = requirements.rstrip() + "\nwaitress>=3.0,<4.0\n"
REQ.write_text(requirements, encoding="utf-8")

bat = r'''@echo off
setlocal
cd /d "%~dp0"
echo Preparando o MasterKey...
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m pip install -r requirements.txt
    if errorlevel 1 goto erro
    py -3 app.py
) else (
    python -m pip install -r requirements.txt
    if errorlevel 1 goto erro
    python app.py
)
goto fim
:erro
echo.
echo Nao foi possivel instalar as dependencias.
echo Verifique a conexao com a internet e tente novamente.
:fim
echo.
echo O servidor foi encerrado. Pressione qualquer tecla para fechar.
pause >nul
endlocal
'''
BAT.write_text(bat, encoding="utf-8")

print("Configuração aplicada.")
print("Backups criados em:", backup_dir)
print("Não altere nem substitua masterkey.db.")
