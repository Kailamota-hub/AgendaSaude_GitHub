# API REST - AgendaSaúde

Base local: `http://127.0.0.1:8000`

| Método | Rota | Autenticação | Finalidade |
|---|---|---|---|
| GET | `/api/health` | Não | Verifica se o backend está ativo. |
| POST | `/api/register` | Não | Cria um paciente. |
| POST | `/api/login` | Não | Autentica e retorna token de sessão. |
| POST | `/api/logout` | Sim | Encerra a sessão. |
| GET | `/api/me` | Sim | Retorna o paciente autenticado. |
| GET | `/api/doctors` | Não | Lista profissionais e especialidades. |
| GET | `/api/slots?doctor_id=1&date=AAAA-MM-DD` | Não | Lista horários ainda livres. |
| GET | `/api/appointments` | Sim | Lista histórico do paciente. |
| POST | `/api/appointments` | Sim | Agenda nova consulta. |
| PUT | `/api/appointments/{id}` | Sim | Reagenda consulta ativa. |
| DELETE | `/api/appointments/{id}` | Sim | Cancela consulta ativa. |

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

A senha é armazenada com hash PBKDF2-HMAC-SHA256 e salt individual. No login, um hash é calculado mesmo quando o e-mail não existe, para que o tempo de resposta não revele quais e-mails estão cadastrados. Para simplificar a prova de conceito, os tokens de sessão são mantidos apenas em memória; em produção, a autenticação deve usar uma estratégia persistente, com expiração de sessão, HTTPS e controles adicionais de segurança.
