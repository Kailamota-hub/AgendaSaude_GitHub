# Testes unitários — AgendaSaúde

Testes das regras de negócio do backend, escritos com o módulo `unittest`
da biblioteca padrão (sem dependências externas, seguindo a filosofia do projeto).

## Como executar

A partir da raiz do repositório:

```bash
python -m unittest discover -s tests -v
```

Os testes **não** exigem o servidor no ar nem criam o banco `agendasaude.db`:
usam SQLite em memória, funções puras isoladas e, nos testes de integração,
um servidor HTTP próprio em porta livre com banco em diretório temporário.

## Cobertura atual

| Arquivo | O que cobre |
|---------|-------------|
| `test_password.py` | `password_hash` / `verify_password` — determinismo do salt, verificação de senha correta/incorreta |
| `test_validation.py` | `_parse_positive_int`, `_valid_date`, `_validate_appointment_fields`, `row_to_dict` |
| `test_slots.py` | `_slot_is_booked` — conflito de horário, `status = CANCELADA` ignorado, `ignore_id` no reagendamento |
| `test_database_constraints.py` | Restrição do SQLite contra dois agendamentos ativos no mesmo horário e liberação após cancelamento |
| `test_input_rules.py` | Validação de e-mail, formato exato `AAAA-MM-DD`, horários já passados no dia atual, credenciais fictícias do login |
| `test_api_http.py` | Integração via HTTP: fechamento de todas as conexões com o banco, fluxo completo (agendar → reagendar → cancelar), horários passados, limites de `Content-Length`/corpo/campos, login com tempo constante, cabeçalhos de segurança |
