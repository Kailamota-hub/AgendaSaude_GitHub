# Entrega do quinto semestre
O Word e PDF ABNT são a proposta acadêmica anterior, preservada integralmente. Conferir professor, integrantes e ano antes da entrega. O guia PDF anterior descreve o pacote inicial; as instruções atualizadas estão abaixo.

## Melhorias desta revisão
Quatro gráficos SVG/CSS sem dependências externas: evolução mensal, rosca por status, especialidade e profissional. Filtros por período, profissional e especialidade afetam gráficos e indicadores; a tabela mantém seu filtro de status independente. Os dados vêm da API e do SQLite. O BAT insere uma amostra fictícia uma única vez e abre o navegador após iniciar o servidor. Use apenas dados fictícios.

## Executar
Extraia o ZIP, execute iniciar.bat e entre como admin@agendasaude.demo / Demo2026!. Se necessário, abra http://127.0.0.1:8000. Python 3.10+ necessário. Para iniciar sem amostra: python backend/app.py. Para inserir amostra manualmente: python backend/demo_data.py.

## GitHub
Clone o repositório existente, crie branch mvp-5-semestre e copie o conteúdo deste ZIP para a raiz do clone, substituindo arquivos correspondentes. Não copie o ZIP em si nem apague .git. Não publique o banco local. Revise a publicação de nomes nos documentos com o grupo. Execute python -m unittest discover -s tests, valide os três perfis, faça commit, push e pull request. Envie o PDF acadêmico e link do repositório ao professor. A proposta não equivale a relatório final de validação.
