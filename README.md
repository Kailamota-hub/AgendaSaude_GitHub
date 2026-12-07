# Agenda Saúde 2.0 — MVP

Evolução do Projeto Integrador do quarto semestre para o quinto semestre.

**[Guia da versão 2.0: execução, contas, atualização e limitações](docs/MVP_5_SEMESTRE.md)**

Execute `python backend/app.py` e acesse http://127.0.0.1:8000. Testes: `python -m unittest discover -s tests`.

[Documentação original da prova de conceito](docs/README_V1.md).

# AgendaSaúde

Prova de conceito desenvolvida para o **Projeto Integrador – Segunda Etapa** do curso de Tecnologia em Análise e Desenvolvimento de Sistemas / TSI do SENAC.

O projeto dá continuidade à primeira entrega, na qual foram definidos a visão do produto, o problema, o público-alvo, os stakeholders, as personas e a jornada do usuário. Nesta etapa, a jornada da paciente **Maria Aparecida Santos** foi transformada em uma aplicação funcional.

---

## Objetivo do projeto

O **AgendaSaúde** tem como objetivo facilitar o gerenciamento e o agendamento de consultas em unidades de saúde, reduzindo filas, retrabalho, conflitos de horários e dificuldades de comunicação entre pacientes e profissionais.

A prova de conceito implementa o seguinte fluxo:

**Acesso → cadastro/login → escolha do profissional → escolha de data e horário → confirmação → acompanhamento → reagendamento/cancelamento**

---

## Funcionalidades implementadas

- Cadastro de usuários;
- Login e logout;
- Autenticação por token;
- Listagem de profissionais;
- Exibição de especialidades;
- Consulta de horários disponíveis;
- Agendamento de consultas;
- Prevenção de conflito de horários;
- Histórico de consultas;
- Reagendamento de consultas;
- Cancelamento de consultas;
- Persistência de dados em banco SQLite;
- Interface web integrada ao backend;
- **Perfis** `patient`, `professional` e `admin`, com painel de gestão (`gestao.html`): disponibilidade semanal, confirmação/realização de consultas e indicadores;
- **Área do profissional**: após o login com perfil profissional, agenda de atendimentos da semana e registro do prontuário (dados clínicos) durante a consulta, com rascunho, finalização (a consulta passa a `REALIZADA`) e histórico do paciente, além de link para o painel de disponibilidade.

---

## Tecnologias utilizadas

### Frontend

- HTML5
- CSS3
- JavaScript

### Backend

- Python 3

### Banco de dados

- SQLite

### Comunicação

- API HTTP/REST
- JSON

### Versionamento

- Git
- GitHub

O backend principal foi desenvolvido utilizando bibliotecas nativas do Python.

---

## Estrutura do repositório

```text
AgendaSaude_GitHub/
│
├── .github/
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
│
├── backend/
│   ├── app.py
│   ├── clinical.py
│   ├── demo_data.py
│   └── management.py
│
├── database/
│   ├── README.md
│   ├── schema.sql
│   └── seed.sql
│
├── docs/
│   ├── entrega_5_semestre/
│   ├── primeira-etapa/
│   │   └── Projeto_Integrador_PARTE_1_2026.docx
│   ├── API.md
│   ├── ARQUITETURA.md
│   ├── ENTREGA_SEGUNDA_ETAPA.md
│   ├── MVP_5_SEMESTRE.md
│   ├── README_V1.md
│   └── Projeto_Integrador_SEGUNDA_ETAPA.docx
│
├── frontend/
│   ├── app.js
│   ├── charts.js
│   ├── doctor.js
│   ├── gestao.css
│   ├── gestao.html
│   ├── gestao.js
│   ├── index.html
│   └── styles.css
│
├── scripts/
│   ├── check_integration.py
│   └── smoke_test.py
│
├── tests/
│   ├── testes_automatizados/
│   │   ├── AgendarConsulta.py
│   │   ├── Login.py
│   │   └── ReagendarConsulta.py
│   ├── README.md
│   ├── __init__.py
│   ├── test_clinical.py
│   ├── test_database_constraints.py
│   ├── test_mvp.py
│   ├── test_parse_positive_int.py
│   ├── test_password.py
│   ├── test_slots.py
│   └── test_validation.py
│
├── video/
│   └── video_PI_2026.mp4
│
├── .gitignore
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE
├── README.md
├── iniciar.bat
├── iniciar.sh
└── requirements.txt
```

---

## Pré-requisitos

Para executar o projeto é necessário ter instalado:

- **Python 3.10 ou superior**
- **Git** (opcional, apenas para clonar o repositório)

Verifique a instalação do Python:

```bash
python --version
```

---

## Como clonar o projeto

Abra o terminal e execute:

```bash
git clone https://github.com/Kailamota-hub/AgendaSaude_GitHub.git
```

Depois entre na pasta:

```bash
cd AgendaSaude_GitHub
```

---

## Criando um ambiente virtual

É recomendado utilizar um ambiente virtual.

### Windows

```bash
python -m venv .venv
```

Ativação pelo Prompt de Comando:

```bash
.venv\Scripts\activate
```

Ativação pelo PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

### Linux/macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
```

---

## Instalando os requisitos

Com o ambiente virtual ativado:

```bash
python -m pip install -r requirements.txt
```

O projeto principal utiliza somente bibliotecas nativas do Python, portanto é normal que não sejam instalados pacotes externos para a execução da aplicação principal.

---

## Executando o projeto

Na raiz do projeto, execute:

```bash
python backend/app.py
```

O terminal deverá exibir:

```text
AgendaSaúde disponível em http://127.0.0.1:8000
Para encerrar, pressione Ctrl+C.
```

Abra o navegador e acesse:

```text
http://127.0.0.1:8000
```

---

## Execução rápida no Windows

Também é possível iniciar o sistema com dois cliques no arquivo:

```text
iniciar.bat
```

Depois acesse:

```text
http://127.0.0.1:8000
```

---

## Contas de demonstração

Criadas automaticamente na inicialização (somente dados fictícios):

| Perfil | E-mail | Senha | Observação |
|---|---|---|---|
| Paciente | `maria@agendasaude.demo` | `123456` | Agenda, reagenda e cancela consultas |
| Profissional | `profissional@agendasaude.demo` | `Demo2026!` | Dra. Ana Martins — Clínica Geral |
| Profissional | `beatriz.oliveira@agendasaude.demo` | `Demo2026!` | Dra. Beatriz Oliveira — Pediatria |
| Profissional | `carlos.souza@agendasaude.demo` | `Demo2026!` | Dr. Carlos Souza — Cardiologia |
| Profissional | `fernanda.lima@agendasaude.demo` | `Demo2026!` | Dra. Fernanda Lima — Ginecologia |
| Profissional | `rafael.santos@agendasaude.demo` | `Demo2026!` | Dr. Rafael Santos — Ortopedia |
| Administrador | `admin@agendasaude.demo` | `Demo2026!` | Painel de gestão de todos os profissionais |

Também é possível criar um novo cadastro diretamente pela aplicação (cadastros são sempre de pacientes).

### Área do profissional

Ao entrar com uma conta profissional, a tela inicial mostra a **agenda semanal** (consultas
agendadas, confirmadas e realizadas da semana, com o status do prontuário) e permite abrir o
**prontuário** de cada consulta a partir do dia do atendimento: salvar rascunho, finalizar
(queixa principal e diagnóstico obrigatórios) e consultar o histórico clínico do paciente.
Ao finalizar, o prontuário não pode mais ser alterado, a consulta passa a `REALIZADA` e não
pode mais ser cancelada nem reagendada pelo paciente. A área traz um link para o painel de
disponibilidade e gestão (`gestao.html`). O administrador usa apenas o painel de gestão e
não acessa prontuários.

---

## Fluxo recomendado para testes

Após iniciar o sistema:

1. Acessar a tela inicial;
2. Fazer login com o usuário de demonstração;
3. Visualizar os profissionais disponíveis;
4. Selecionar um profissional;
5. Escolher uma data;
6. Escolher um horário disponível;
7. Confirmar o agendamento;
8. Consultar o histórico;
9. Reagendar a consulta;
10. Cancelar a consulta;
11. Verificar a atualização do status.

---

## Banco de dados

O sistema utiliza **SQLite**.

Na primeira execução, o backend cria automaticamente o banco local utilizando:

```text
database/schema.sql
database/seed.sql
```

O arquivo `database/agendasaude.db` é criado localmente e não precisa ser versionado no GitHub. Outro caminho pode ser definido pela variável de ambiente `AGENDA_DB_PATH`.

O sistema também cria automaticamente as contas de demonstração caso ainda não existam. Bancos criados por versões anteriores são atualizados na inicialização por `backend/management.py` (perfis em `users.role`, vínculo `doctors.user_id`, novos status de consulta, disponibilidade semanal) e pela tabela `clinical_records`, sem perda de dados e preservando as chaves estrangeiras do prontuário.

---

## API

Principais rotas utilizadas pelo sistema:

```text
GET    /api/health
GET    /api/me
GET    /api/doctors
GET    /api/slots
GET    /api/appointments
GET    /api/doctor/agenda?start=AAAA-MM-DD
GET    /api/doctor/appointments/{id}/record
GET    /api/manage/overview
GET    /api/manage/availability?doctor_id=1

POST   /api/register
POST   /api/login
POST   /api/logout
POST   /api/appointments
POST   /api/manage/availability
POST   /api/manage/status

PUT    /api/appointments/{id}
PUT    /api/doctor/appointments/{id}/record

DELETE /api/appointments/{id}
```

As rotas `/api/appointments*` são do perfil paciente; `/api/doctor/*` exigem perfil `professional` vinculado a um profissional (o administrador recebe `403`); `/api/manage/*` atendem profissional e administrador.

A documentação detalhada está disponível em:

```text
docs/API.md
```

---

## Testes

### Teste rápido da API

Com o backend em execução, abra outro terminal e execute:

```bash
python scripts/smoke_test.py
```

### Testes unitários

Os testes unitários do backend podem ser executados com:

```bash
python -m unittest discover -s tests -v
```

Eles verificam regras como validação de dados, senhas, disponibilidade de horários, o fluxo do MVP (`test_mvp.py`) e as regras da área do profissional (agenda semanal, prontuário, perfis, contas profissionais e migração segura do banco).

### Verificação de integração (área do profissional)

Sobe o servidor real na porta `8765` (variável `CHECK_PORT`) com um banco isolado na pasta temporária do sistema e percorre pela API o fluxo paciente → profissional, as restrições do administrador e a disponibilidade semanal:

```bash
python scripts/check_integration.py
```

Ao final imprime `Integração OK` e deixa o servidor ativo em `http://127.0.0.1:8765` para conferência no navegador. Para encerrá-lo:

```bash
python scripts/check_integration.py --stop
```

### Testes automatizados de interface

A pasta:

```text
tests/testes_automatizados/
```

contém testes de interface para login, agendamento e reagendamento.

Esses scripts utilizam **Selenium** e abrem o Microsoft Edge para interagir com a aplicação. Para executá-los, o servidor do AgendaSaúde deve estar em funcionamento e o Selenium deve estar instalado no ambiente.

---

## Encerrando o servidor

No terminal onde o sistema está sendo executado, pressione:

```text
Ctrl + C
```

---

## Integrantes

- Adriano Vinicius Leite Dutra
- Danielle Guimaraes Albuquerque
- Kaila Mota Silva
- Lucas Ribeiro da Silva Moraes
- Mônica Fontalva Silva
- Sergio Lopes Moraes

---

## Vídeo de apresentação

O vídeo de apresentação está disponível em:

```text
video/video_PI_2026.mp4
```

O vídeo apresenta brevemente o funcionamento da prova de conceito.

---

## Documentação

A documentação complementar está disponível na pasta:

```text
docs/
```

Ela inclui:

- documentação da API;
- arquitetura da solução;
- documentação da primeira etapa;
- documentação da segunda etapa;
- relatório da segunda entrega em Word.

---

## Licença

Consulte o arquivo:

```text
LICENSE
```

para informações sobre a licença do projeto.

---

## Observação

Este repositório é uma prova de conceito acadêmica. Para produção, seria necessário reforçar autenticação, autorização, proteção de dados pessoais, logs, testes automatizados, observabilidade, política de backup e implantação segura.

## Revisão do dashboard 2.0
No Windows, execute `iniciar.bat` para carregar dados fictícios e abrir o navegador. Login administrativo: `admin@agendasaude.demo` / `Demo2026!` (demais contas na tabela de [contas de demonstração](#contas-de-demonstração)). O painel inclui quatro gráficos e filtros. Documentação acadêmica em `docs/entrega_5_semestre/`. Para iniciar sem amostra, use `python backend/app.py`.

Revisão pontual no mvp-5-semestre.
