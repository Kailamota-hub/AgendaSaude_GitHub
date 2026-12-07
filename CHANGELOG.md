# Changelog

## 2.0.1 - Robustez e segurança (sobre o MVP 2.0)

- conexões com o SQLite passam a ser sempre fechadas após cada operação;
- horários do dia atual que já passaram não são mais exibidos nem aceitos;
- datas devem estar exatamente no formato `AAAA-MM-DD`;
- validação do cabeçalho `Content-Length` e limite de 64 KB para o corpo;
- limites de tamanho para nome (120), e-mail (254) e senha (128), também no frontend;
- validação de e-mail mais rigorosa no cadastro;
- login com tempo de resposta equivalente para e-mail inexistente e senha errada;
- cabeçalhos de segurança (CSP, nosniff, X-Frame-Options, Referrer-Policy);
- testes de integração HTTP cobrindo as mudanças acima.
- frontend: botões de envio ficam desabilitados durante a requisição, evitando
  cadastro, login, agendamento ou cancelamento duplicados por clique duplo;
- frontend: sessão recusada pelo servidor (ex.: após reiniciar) leva de volta
  à tela de login com o aviso "Sua sessão expirou. Entre novamente.";
- frontend: sair durante um reagendamento não deixa mais o formulário em modo
  de reagendamento no próximo login.
- painel de gestão: botões de status e "Salvar disponibilidade" não enviam em
  duplicidade, e sessão expirada leva de volta à tela de login;
- CSP permite estilos inline, usados pelos gráficos do painel (scripts seguem
  restritos ao próprio servidor).
- painel de gestão: mensagens aparecem como aviso flutuante, visível em qualquer
  ponto da página (erros de carregamento ficam fixos);
- painel de gestão: tabela mostra primeiro as próximas consultas e depois as
  anteriores, em grupos com contagem;
- painel de gestão: filtros de período, profissional e especialidade passam a
  valer também para a tabela de consultas;
- painel de gestão: aviso antes de descartar alterações de disponibilidade não
  salvas (troca de profissional, "Sair" ou recarregar a página).

## 1.0.0 - Prova de conceito

- autenticação e cadastro de paciente;
- listagem de profissionais e especialidades;
- horários disponíveis por data;
- agendamento de consulta;
- histórico de consultas;
- cancelamento e reagendamento;
- persistência em SQLite;
- documentação para execução e apresentação.
