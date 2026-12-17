# MasterKey Gestão Escolar

Aplicação web local simples para controle de turmas, alunos, matrículas e frequência. Os dados ficam no arquivo `masterkey.db`, nesta mesma pasta.

## Instalação e abertura

1. Instale o Python 3 no computador, marcando a opção para adicionar Python ao PATH.
2. Dê dois cliques em `iniciar.bat`. Na primeira abertura, o computador precisa ter internet para instalar Flask, ReportLab e XlsxWriter.
3. Quando a janela indicar que o servidor está ativo, abra `http://127.0.0.1:5000` no navegador.
4. Para encerrar, feche a janela do servidor.

O sistema escuta somente no próprio computador. Outros dispositivos da rede não conseguem acessá-lo.

## Uso rápido

1. Cadastre os cursos e os professores que a escola oferece.
2. Em **Cursos**, cadastre o curso e as disciplinas, informando quantas aulas cada uma possui. Depois, em **Professores**, cadastre a equipe docente.
3. Cadastre a turma, escolhendo o curso e, se desejar, o professor. Abra a turma e matricule os alunos, informando data e módulo de entrada.
4. Em **Chamadas**, registre data, disciplina e número da aula. Marque presença ou falta; também é possível planejar aulas futuras e depois marcá-las como realizadas ou canceladas.
5. Em **Relatórios**, acompanhe frequência, situação da matrícula e aulas concluídas. Exporte o resumo para Excel/PDF e baixe a lista de frequência da turma em PDF.
6. No histórico individual do aluno, use **Lançar / editar notas das matérias** quando uma disciplina estiver concluída. As notas vão de 0 a 10; a média mínima é 7.
7. A foto do aluno é opcional e pode ser incluída no cadastro ou depois em **Editar**. Use JPG ou PNG de até 3 MB; as fotos ficam na pasta local `student_photos`.

## Acesso da equipe

O primeiro acesso exige usuário e senha. Contas iniciais: `debora`, `wesley`, `jackeline`, `clovis` e `murilo`. A senha inicial é `master`; cada pessoa precisa trocá-la no primeiro acesso por uma senha pessoal com pelo menos 8 caracteres. Todas as contas têm acesso completo.

Não publique a aplicação na internet enquanto essas senhas iniciais ainda estiverem ativas. Antes da publicação, configure HTTPS, uma chave secreta própria no servidor (`MASTERKEY_SECRET_KEY`), `MASTERKEY_HTTPS_ONLY=1` e backups externos. O banco e as fotos locais estão no `.gitignore` para não serem enviados junto com o código.

## Correções, busca e alertas

- Em **Alunos**, busque por nome ou turma e use **Editar** para corrigir nome, telefone e observações.
- Em **Turmas**, filtre pelo nome e edite horário ou professor.
- Em **Turmas**, indique o módulo em que o aluno iniciou a matrícula e acompanhe o progresso do conteúdo em aulas e percentual sobre a grade do curso. A situação da matrícula pode ser ativa, pausada, transferida, desistente ou concluída. O histórico preserva as datas de cada mudança; períodos inativos não contam na frequência.
- Em **Cursos**, crie cursos com suas disciplinas e quantidades de aulas. Cada turma mantém a grade escolhida quando foi criada; cadastre uma nova turma se quiser usar uma grade diferente, para preservar o histórico.
- Em **Cursos**, use **Editar curso e grade** para alterar o nome, acrescentar disciplinas e ajustar aulas. A grade atualizada vale para todas as turmas ligadas ao curso. O sistema impede remover/renomear disciplinas com chamadas, notas ou progresso registrados, e protege reduções de aulas que afetem o histórico.
- Em **Professores**, cadastre nomes e telefones e selecione o professor ao criar ou editar uma turma. Esse cadastro não cria senha; contas de acesso são gerenciadas em **Usuários**. O navegador mantém a sessão ativa até sair ou a sessão expirar.
- As notas finais das disciplinas são lançadas no histórico do aluno depois de concluída a matéria. Nota igual ou superior a 7 aparece como **Aprovado** naquela matéria. Isso não muda a aprovação geral do curso, que continua baseada na frequência. A opção **Emitir certificado** fica disponível quando todas as aulas da grade foram ministradas (a falta não impede a conclusão do conteúdo), todas as matérias têm nota mínima 7 e a aprovação por frequência (70%, sem três faltas seguidas) foi atingida. Uma reposição pode ser registrada como nova chamada da mesma matéria e aula em outra data. O PDF tem a frente no estilo do modelo da escola e o verso com as matérias e notas.
- Em **Chamadas**, filtre por turma, módulo, situação e período. Aulas previstas vencidas aparecem na página inicial como lembretes. Abra uma chamada para registrar presença ou falta, alterar a situação para realizada/cancelada ou corrigir seus dados; use **Limpar** para desfazer um registro.
- Em **Usuários**, crie e desative contas, ou redefina a senha inicial. A equipe tem acesso completo; cada conta nova deve trocar `master` no primeiro acesso. **Alterações** mostra os registros recentes de cadastros, matrículas, aulas e chamadas.
- Em **Backup**, crie e baixe cópias manuais ou restaure um arquivo `.db` do MasterKey. Com o aplicativo aberto, uma cópia automática é criada diariamente às 02:00 e as 30 cópias automáticas mais recentes são mantidas. Ao restaurar, o banco atual é copiado antes da substituição.
- A página inicial mostra alunos com duas faltas consecutivas e alunos cuja frequência está abaixo de 70% ou próxima desse limite (depois de pelo menos quatro aulas registradas). **Alertas** mostra a lista completa.
- Relatórios e exportações incluem professor, horário e alertas. Se filtrar por aluno ou turma no relatório, os botões de Excel e PDF exportam o mesmo filtro.
- A **Lista de chamada PDF** é uma folha simples em A4 paisagem, com a turma, professor, horário, alunos e as aulas agrupadas pelas disciplinas do curso. P/F aparecem onde já há frequência registrada; os demais espaços ficam vazios para preenchimento.

O curso padrão preserva a grade original: Windows (2), E-mail (1), Word (6), Segurança Digital (1), PowerPoint (6), Computação em Nuvem (1), Inteligência Artificial (2) e Excel (8), totalizando 27 aulas. Novos cursos podem ter suas próprias disciplinas e quantidades de aulas. O módulo de entrada define as aulas consideradas para conclusão; as chamadas podem ser lançadas em qualquer ordem. A frequência começa na matrícula. A aprovação requer 70% de presença nas aulas registradas e chamadas, e três faltas consecutivas reprovam mesmo em disciplinas diferentes. A conclusão das aulas, as notas e a aprovação por frequência são acompanhadas separadamente.

Os backups automáticos ficam no próprio computador; baixe uma cópia manual de tempos em tempos e guarde-a em outro local. Não apague `masterkey.db` se quiser preservar os cadastros.
