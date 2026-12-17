# MasterKey Gestão Escolar — implantação do servidor local

## O que este pacote contém
- Aplicação MasterKey adaptada para aceitar conexões na rede local.
- Waitress como servidor WSGI, em vez do servidor de desenvolvimento do Flask.
- Banco `masterkey.db` e cópias existentes em `backups/` preservados.
- Scripts de inicialização, regra restrita de firewall e inicialização automática após login.

## Antes de instalar
1. Use um computador dedicado e confiável, conectado por cabo de rede ao roteador sempre que possível.
2. Copie esta pasta para um caminho permanente, por exemplo `C:\MasterKey`. Não execute a partir de Downloads ou de um ZIP.
3. Mantenha uma cópia original do ZIP em outro local seguro. Não apague o banco nem a pasta `backups`.
4. O arquivo `masterkey.db` contém registros da escola. Restrinja o acesso à pasta do servidor aos responsáveis autorizados.

## Primeira inicialização
1. Instale Python 3 de 64 bits pelo site oficial, se ainda não estiver instalado. Marque **Add Python to PATH**.
2. Dê dois cliques em `iniciar_servidor.bat`. Na primeira execução, o script cria `.venv` e instala as dependências; precisa de internet nessa etapa.
3. Quando aparecer `MasterKey Gestão Escolar iniciado`, abra no próprio servidor `http://127.0.0.1:5000`.
4. Faça login e confirme alunos, turmas, matrículas e chamadas antes de liberar o acesso aos demais computadores.

## Liberar acesso somente na rede privada
1. Confirme que o computador está na rede interna confiável da escola. No Windows, o perfil dessa rede deve ser **Privado**; não marque redes públicas como privadas.
2. Clique com o botão direito em `liberar_firewall.ps1` e escolha executar com PowerShell. O script solicita elevação administrativa e cria uma regra TCP 5000 limitada ao perfil Privado e à sub-rede local.
3. No servidor, abra CMD e execute `ipconfig`. Anote o **Endereço IPv4** do adaptador conectado à rede da escola.
4. Em outro computador da mesma rede, abra `http://IP-DO-SERVIDOR:5000` no navegador, substituindo pelo IPv4 real.

## Inicialização automática
Depois de validar o sistema manualmente, execute `configurar_inicializacao.ps1` com a conta Windows que manterá o servidor. Ele cria um atalho na pasta Inicializar dessa conta. O servidor inicia quando essa conta entrar no Windows. Para operação contínua, mantenha o computador ligado, sem suspensão automática, e conectado à rede.

## Segurança e operação
- Não encaminhe a porta 5000 no roteador e não exponha este servidor diretamente à internet.
- A regra de firewall permite somente conexões da sub-rede local no perfil Privado.
- O banco e os backups contêm dados pessoais de alunos; limite permissões e guarde cópias externas protegidas.
- O sistema cria backups automáticos diários enquanto o processo está em execução e mantém as 30 cópias automáticas mais recentes. Baixe também backups manuais para outro dispositivo/volume.
- O pacote não inclui chaves secretas antigas; o aplicativo gera uma nova chave local na primeira inicialização.
- O README original informa que a senha inicial das contas é `master` e que a troca é exigida no primeiro acesso. Antes de liberar a rede, confirme que todas as contas ativas usam senhas individuais fortes. Não compartilhe senhas pelo grupo ou em mensagens.
- O banco atual possui cinco contas ativas; quatro estão marcadas para trocar a senha no próximo acesso. Confirme as credenciais com os responsáveis e troque todas as senhas iniciais antes de liberar o sistema à equipe.
- Os usuários do aplicativo têm acesso completo conforme a configuração atual. Se for necessário separar permissões de professores e administração, isso deve ser implementado antes de ampliar o uso.
- SQLite é adequado para uma implantação pequena/média com um único processo da aplicação e banco armazenado localmente no servidor. Não compartilhe o arquivo `.db` diretamente pela pasta de rede; os clientes devem acessar apenas pelo navegador.

## Atualizações
Pare o servidor com `Ctrl+C`, faça um backup pelo próprio MasterKey e copie somente os arquivos de aplicação atualizados. Preserve `masterkey.db`, `backups/`, `student_photos/` e a chave local `.masterkey_secret`. Nunca substitua o banco por um banco vazio.

## Abrir o ambiente com Ctrl+clique no VS Code

Para manter o fluxo familiar: abra esta pasta no Visual Studio Code, abra **Terminal > Novo Terminal** e execute `iniciar_servidor.bat`. Quando o servidor iniciar, o terminal exibirá o endereço `http://127.0.0.1:5000` em uma linha própria. Segure **Ctrl** e clique nesse endereço para abrir o MasterKey no navegador. Mantenha o terminal aberto enquanto o sistema estiver em uso.

Se executar o arquivo BAT com duplo clique no Explorador de Arquivos, o servidor também funcionará, mas o recurso Ctrl+clique de links é próprio do terminal integrado do VS Code.
