# Agenda Saúde 2.0 — quinto semestre

## Executar localmente
Python 3.10+; na raiz, `python backend/app.py`. Abra http://127.0.0.1:8000. Não há dependências externas. Windows: iniciar.bat. Use apenas dados fictícios.

| Perfil | E-mail | Senha |
|---|---|---|
| Paciente | maria@agendasaude.demo | 123456 |
| Profissional | profissional@agendasaude.demo | Demo2026! |
| Administrador | admin@agendasaude.demo | Demo2026! |

O profissional demo está vinculado à primeira profissional cadastrada (Dra. Ana Martins). O administrador visualiza todos. Cadastro público cria somente pacientes. Sessões expiram em oito horas ou ao reiniciar o servidor.

## Atualizar o GitHub
1. Faça backup de `database/agendasaude.db` se existir (servidor desligado).
2. Clone o repositório original e crie uma branch `mvp-5-semestre`.
3. Extraia o pacote de atualização sobre a raiz do clone, mantendo arquivos antigos. Não publique o banco local.
4. Execute `python -m unittest discover -s tests` e `python backend/app.py`.
5. Faça commits reais por funcionalidade, envie a branch e abra um pull request.

## Banco e regras
`backend/management.py` aplica migração automaticamente ao iniciar: acrescenta perfis e vínculo profissional, amplia estados da consulta, preserva IDs e histórico e cria disponibilidade semanal. A disponibilidade inicial mantém todos os horários da versão anterior, inclusive fins de semana; ajuste no painel. Alterações de disponibilidade não cancelam reservas existentes. Reagendamento volta a AGENDADA. Consultas realizadas não podem ser alteradas. Índice único protege horários ocupados.

## API adicional
Todas as rotas exigem token Bearer e perfil autorizado.
- GET /api/manage/overview: consultas e profissionais no escopo do usuário.
- GET /api/manage/availability?doctor_id=1: horários semanais.
- POST /api/manage/availability: {"doctor_id":1,"slots":[{"weekday":0,"time":"08:00"}]} (segunda=0, domingo=6; substitui a semana inteira).
- POST /api/manage/status: {"id":1,"status":"CONFIRMADA"}.

## Limitações
MVP local acadêmico, não pronto para produção: contas demo públicas, HTTP local, sessões em memória, sem recuperação de senha, sem notificações externas, sem CRUD de profissionais/usuários, sem deploy público, sem integração SUS. Não utilizar dados reais. Dashboard usa registros reais do banco local, sem dados inventados; taxa de realização = realizadas / total de consultas. Testes de API e unitários executados; validação visual e de acessibilidade em navegador ainda necessária.

## Divisão sugerida
Paciente e regressão; autenticação/perfis; migração e disponibilidade; painel profissional; painel administrativo e indicadores; testes/documentação. Cada integrante deve revisar e contribuir de fato.
