# API REST - AgendaSaúde

Base local: `http://127.0.0.1:8000` (porta em `AGENDA_PORT`; banco em `AGENDA_DB_PATH`, padrão `database/agendasaude.db`)

| Método | Rota | Autenticação | Finalidade |
|---|---|---|---|
| GET | `/api/health` | Não | Verifica se o backend está ativo. |
| POST | `/api/register` | Não | Cria um paciente. |
| POST | `/api/login` | Não | Autentica e retorna token de sessão. |
| POST | `/api/logout` | Sim | Encerra a sessão. |
| GET | `/api/me` | Sim | Retorna o usuário autenticado (perfil e profissional vinculado). |
| GET | `/api/doctors` | Não | Lista profissionais e especialidades. |
| GET | `/api/slots?doctor_id=1&date=AAAA-MM-DD` | Não | Lista horários livres dentro da disponibilidade semanal. |
| GET | `/api/appointments` | Paciente | Lista histórico do paciente. |
| POST | `/api/appointments` | Paciente | Agenda nova consulta. |
| PUT | `/api/appointments/{id}` | Paciente | Reagenda consulta ativa (409 se já realizada). |
| DELETE | `/api/appointments/{id}` | Paciente | Cancela consulta ativa (409 se já realizada). |
| GET | `/api/doctor/agenda?start=AAAA-MM-DD` | Profissional | Atendimentos da semana (segunda a domingo). |
| GET | `/api/doctor/appointments/{id}/record` | Profissional | Consulta, prontuário e histórico clínico do paciente. |
| PUT | `/api/doctor/appointments/{id}/record` | Profissional | Salva rascunho ou finaliza o prontuário. |
| GET/POST | `/api/manage/*` | Profissional ou admin | Painel de gestão (ver abaixo). |

Qualquer outra rota `/api/*` responde `404` em JSON. Erros seguem o envelope `{"error": "<mensagem>"}`.

## Perfis de acesso

Todos os usuários entram por `POST /api/login`. A resposta de login, de `POST /api/register` e
de `GET /api/me` (que inclui também `created_at`) traz o usuário no formato:

```json
{
  "id": 3,
  "name": "Profissional Demo",
  "email": "profissional@agendasaude.demo",
  "role": "professional",
  "doctor": { "id": 1, "name": "Dra. Ana Martins", "specialty": "Clínica Geral" }
}
```

| `role` | Como é criado | `doctor` | Acesso |
|---|---|---|---|
| `patient` | `POST /api/register` (cadastro público) e `maria@agendasaude.demo` | `null` | Rotas `/api/appointments*` |
| `professional` | Inicialização do sistema; vínculo por `doctors.user_id` | Profissional vinculado | Área do profissional (`/api/doctor/*`) e gestão do próprio profissional (`/api/manage/*`) |
| `admin` | Inicialização do sistema (`admin@agendasaude.demo`) | `null` | Gestão de todos os profissionais (`/api/manage/*`); **sem acesso ao prontuário** |

Contas profissionais de demonstração (senha `Demo2026!`): `profissional@agendasaude.demo`
(Dra. Ana Martins), `beatriz.oliveira@`, `carlos.souza@`, `fernanda.lima@` e
`rafael.santos@agendasaude.demo`. A inicialização cria uma conta para cada profissional ainda
sem vínculo e é idempotente.

Rotas `/api/doctor/*` respondem `401` sem sessão, `403` ("Acesso restrito a profissionais.")
para qualquer perfil que não seja `professional` com vínculo — inclusive `admin`, pois o
prontuário não faz parte da gestão administrativa (LGPD) — e `404` para consultas de outro
profissional. Rotas do paciente respondem `403` ("Área exclusiva do paciente.") para os demais perfis.

## Área do profissional

O contrato completo (OpenAPI 3, v1.2) está em
[`misiones/2026-12-07-eb5c10f024164214879026872c370dfe/entregables/profissional-api-contract/openapi-area-profissional.yaml`](misiones/2026-12-07-eb5c10f024164214879026872c370dfe/entregables/profissional-api-contract/openapi-area-profissional.yaml).

Status da consulta: `AGENDADA`, `CONFIRMADA`, `REALIZADA` e `CANCELADA`.

### Agenda semanal

`GET /api/doctor/agenda?start=2026-12-09` normaliza `start` para a segunda-feira (sem `start`,
usa a semana atual; formato inválido → `400`). Sempre devolve 7 dias em `days`, cada um com as
consultas `AGENDADA`, `CONFIRMADA` ou `REALIZADA` do profissional ordenadas por horário
(canceladas não aparecem), o `status` da consulta e o `record_status` de cada uma
(`PENDENTE` = sem prontuário, `RASCUNHO` ou `FINALIZADO`). `summary` traz `total`,
`finalized` e `pending` da semana.

### Prontuário

`GET /api/doctor/appointments/{id}/record` devolve `{appointment, record, editable, history}`:
`record` é `null` enquanto não houver registro; `history` lista até 10 prontuários
`FINALIZADO` anteriores do mesmo paciente (qualquer profissional), do mais recente ao mais
antigo, sem incluir a consulta atual.

`PUT` substitui todos os campos clínicos pelo corpo enviado (omitidos ficam `null`):

```json
{
  "chief_complaint": "Dor de cabeça há 3 dias",
  "anamnesis": null,
  "physical_exam": null,
  "diagnosis": "Cefaleia tensional",
  "prescription": "Analgésico se dor",
  "notes": null,
  "blood_pressure": "130/85",
  "heart_rate": 78,
  "temperature": 36.8,
  "weight": 70.5,
  "height": 170,
  "finalize": true
}
```

Validação (`400`): textos com até 4000 caracteres (espaços nas pontas removidos; vazio vira
`null`); `blood_pressure` no formato `SIS/DIA` (ex.: `120/80`); `heart_rate` inteiro 20–250;
`temperature` 30–45; `weight` 0,5–400; `height` inteiro 30–250 (campos numéricos aceitam
`null`; string vazia é tratada como `null`); `finalize` booleano.
Com `finalize: true`, `chief_complaint` e `diagnosis` são obrigatórios. Finalizar também
marca a consulta como `REALIZADA` (se estava `AGENDADA` ou `CONFIRMADA`) na mesma transação.

Regras de estado (`409`):

- a consulta está `CANCELADA` ("Consulta cancelada não pode receber prontuário.");
- a data da consulta é posterior a hoje ("A consulta ainda não ocorreu...");
- o prontuário já está `FINALIZADO` ("Prontuário já finalizado não pode ser alterado.").

`editable` é verdadeiro quando a consulta não está `CANCELADA`, a data é hoje ou anterior e o
prontuário não foi finalizado. Uma consulta com prontuário `FINALIZADO` também não pode mais
ser cancelada nem reagendada pelo paciente (`409` "Consulta já realizada não pode ser
cancelada/reagendada.").

## Gestão (`/api/manage/*`)

Rotas do painel `gestao.html`, para `professional` (escopo do próprio profissional) e `admin`
(todos). Detalhes em [`MVP_5_SEMESTRE.md`](MVP_5_SEMESTRE.md):

- `GET /api/manage/overview`: consultas e profissionais no escopo do usuário;
- `GET /api/manage/availability?doctor_id=1`: horários semanais;
- `POST /api/manage/availability`: `{"doctor_id":1,"slots":[{"weekday":0,"time":"08:00"}]}`
  (segunda=0, domingo=6; substitui a semana inteira e limita apenas novos agendamentos);
- `POST /api/manage/status`: `{"id":1,"status":"CONFIRMADA"}`.

## Exemplo de agendamento

```json
{
  "doctor_id": 1,
  "date": "2026-09-10",
  "time": "09:00"
}
```

## Regras de validação

| Regra | Resposta |
|---|---|
| Corpo JSON acima de 64 KB | `413` — "Corpo da requisição muito grande." |
| `Content-Length` não numérico | `400` — "Cabeçalho Content-Length inválido." |
| Nome com mais de 120 caracteres | `400` |
| E-mail fora do formato `nome@dominio.tld` (até 254 caracteres) | `400` — "Informe um e-mail válido." |
| Senha com menos de 6 ou mais de 128 caracteres | `400` |
| Data fora do formato exato `AAAA-MM-DD` ou anterior a hoje | `400` |
| Horário do dia atual que já passou | `400` — "Este horário já passou. Escolha outro horário." |

Em `/api/slots`, quando a data é o dia atual, só são listados os horários
posteriores à hora do servidor.

## Cabeçalhos de segurança

Todas as respostas (API e arquivos do frontend) incluem
`Content-Security-Policy`, `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY` e `Referrer-Policy: no-referrer`.

## Observação de segurança

A senha é armazenada com hash PBKDF2-HMAC-SHA256 e salt individual. No login, um hash é calculado mesmo quando o e-mail não existe, reduzindo o risco de identificação de usuários cadastrados pelo tempo de resposta.

Para simplificar a prova de conceito, os tokens de sessão são mantidos apenas em memória e expiram em oito horas. Em produção, a autenticação deve usar uma estratégia persistente, com expiração de sessão, HTTPS e controles adicionais de segurança.
