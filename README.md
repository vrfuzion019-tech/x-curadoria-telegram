# X Curadoria Telegram

Bot privado de coleta sob demanda. Envie @usuario ou URL de perfil público próprio/autorizado; escolha 24h, 7 dias, 30 dias até 100 posts recentes ou todas as publicações disponíveis (sem filtro de data, até MAX_PAGES). Receba CSV com data em Brasília, autor da publicação, legenda, link original e ID. Não publica, não baixa mídia, não usa IA. Use as funções nativas do X para curadoria e respeite consentimento, direitos autorais e regras contra spam.

## Instalação
1. Crie um bot no @BotFather com /newbot e guarde o token.
2. Obtenha seu ID numérico do Telegram. Você pode iniciar o bot e consultar getUpdates da Bot API localmente antes de executar o worker; o campo message.from.id é o ID. Não exponha o token. Não execute outro consumidor simultaneamente.
3. Crie uma aplicação em https://developer.x.com/ e obtenha o Bearer Token com acesso de leitura a user lookup e user posts timeline. Verifique créditos e limites.
4. Envie os arquivos deste diretório para um repositório privado no GitHub.
5. No Render crie Background Worker (pago). Build: `pip install -r requirements.txt`; Start: `python bot.py`. Alternativamente, use o Blueprint render.yaml.
6. Configure TELEGRAM_BOT_TOKEN, TELEGRAM_OWNER_ID, X_BEARER_TOKEN. MAX_PAGES opcional (1–10, padrão 3). Não grave segredos no repositório.
7. Inicie o serviço; no Telegram envie /start, um link de perfil e escolha o período.

Local: Python 3.10+, instale requirements.txt, configure as variáveis no ambiente do terminal e execute `python bot.py`. Testes: `python -m unittest -v`.

## Limites
- A API pode cobrar consultas, inclusive posts sem vídeo. Cada página tem até 100 posts. O modo 100 consulta uma única página; demais modos usam até MAX_PAGES. O modo Todas percorre as páginas disponíveis sem data inicial, até MAX_PAGES. Para um perfil com 750 posts, configure MAX_PAGES=10 (até 1.000 posts consultados; podem existir páginas com menos de 100 resultados). O limite da linha do tempo e os filtros da API continuam aplicáveis. Não garante todos os posts do período; sinaliza paginação restante quando detectada. Não há histórico permanente entre coletas.
- A coleta exclui respostas e retweets; identifica anexos de vídeo e referências de mídia de outra publicação quando a API fornece dados. Referências /video/ ou IDs de mídia de origem sem tipo confirmado são marcados para revisão. GIFs e incorporações sem sinais detectáveis podem ficar de fora. O link da fonte é opcional e não garante autoria ou disponibilidade. O autor da publicação não é necessariamente o criador da mídia.
- CSV UTF-8 BOM com separador ponto e vírgula; campos que podem ser interpretados como fórmula recebem apóstrofo de segurança. IDs longos: ao importar no Excel, selecione tipo texto para preservar precisão. Relatório vazio tem cabeçalho.
- O bot funciona sob demanda enquanto o worker estiver ativo, um pedido por vez. Não há agendamento automático ou publicação. Reinício pode interromper pedidos. Use uma única instância.
- Dados são mantidos em memória durante a coleta; arquivo enviado ao Telegram. Não há download de vídeos nem URL de MP4.
- Testes locais com dados simulados; o acesso real e o custo dependem de credenciais e permissões da API.

Documentação: https://docs.x.com/x-api/users/get-posts ; https://docs.x.com/x-api/users/get-user-by-username ; https://core.telegram.org/bots/api ; https://render.com/docs/background-workers
