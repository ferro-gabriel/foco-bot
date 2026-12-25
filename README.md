# Bot da Foco Radical 📸

Roda sozinho no GitHub (grátis, na nuvem), 24h por dia, e te manda no Telegram:

| Quando | O quê |
|---|---|
| A cada 3 min | 💰 **Venda nova**, um aviso por pedido: fotos vendidas **sem marca d'água**, evento, Premium/Alta/vídeo, hora do pagamento, Pix/cartão, sua parte, quanto o cliente pagou, horário em que as fotos foram tiradas, total do evento × média dos fotógrafos e quanto você já vendeu hoje |
| A cada 3 min | 🆕 **Evento novo**, 🔔 vaga ou lista de espera que abriu (até 300 km de Blumenau). Cada aviso traz o botão que abre a página do evento na Foco, onde você confirma a inscrição. Das 22h às 7h chega sem som |
| De hora em hora | Varredura completa de SC, PR e RS + ⏰ cadastros fechando |
| 7h | ☀️ Melhores eventos abertos |
| 9h | 📊 Relatório diário + relatório detalhado do **evento em foco**, se houver (horários que mais vendem, Premium x Alta, você x média dos fotógrafos, fotos vendidas) |
| Segunda 9h | 🗓 Resumo da semana + você × média dos fotógrafos em cada evento |

## Comandos no Telegram (resposta na hora)
`/relatorio` · `/vendas` · `/agenda` · `/eventos` · `/semana` · `/status` · `/ajuda`

`/status` mostra se cada tarefa está funcionando, quando rodou por último e o último erro.

Os eventos recomendados já vêm comparados com a sua agenda: o que você já está inscrito ou na lista de espera não aparece de novo, e eventos no mesmo dia de um compromisso seu vêm com ⚠️. A exceção é o 🔔 de vaga ou lista de espera que reabriu: ele chega mesmo nos eventos em que você já está, para você avisar os colegas (no máximo 1 por dia por evento). Quando você é aprovado numa lista de espera, chega 🎉. No `/agenda`, cada evento confirmado vem com a sua classificação nele (🏆 27º de 63 fotógrafos), a mesma do Painel do Evento.

## De onde vêm os dados
O painel da Foco foi refeito em out/2026 (vendas) e em 17/11/2026 (eventos, lista de espera e Minha Agenda). Tudo vem da API nova do painel (`/next-api/...`, a mesma que as telas usam). Os detalhes de cada evento (fotógrafos, preços, comissão) ficam guardados por 6 h para não pedir tudo toda hora. Se o painel mudar de novo e uma leitura vier vazia, o bot avisa no Telegram em vez de ficar quieto.

## Privacidade
O código é público; senhas ficam nos *Secrets* do GitHub e a memória do bot (vendas, agenda) fica em `state/state.enc`, criptografada com a chave `STATE_KEY`.

## Filtros (edite em `foco/config.py`)
- **SC**: tudo até 300 km de Blumenau
- **PR e RS**: só eventos grandes (8+ fotógrafos ou lista de espera)
- Acima de 300 km: só eventos enormes (20+ fotógrafos)
- Sempre avisa sobre: Oktoberfest, Vila Germânica, Sommerfest, Marejada, Fenarreco, Schützenfest, Fenachopp

## Nota de 0 a 10
Tipo de evento (calibrado com suas vendas de 2026: corridas e festas vendem mais) + tamanho (nº de fotógrafos) + Parceria Foco + distância + fim de semana + venda Premium.

## Configuração (uma vez só)
Em **Settings → Secrets and variables → Actions → New repository secret** crie:

| Nome | Valor |
|---|---|
| `FOCO_COOKIE` | sua sessão do FocoMarket (veja "Renovar a sessão") |
| `TELEGRAM_TOKEN` | token que o @BotFather te deu |
| `STATE_KEY` | chave da memória criptografada (já criada; cópia local em `.env`) |
| `PAINEL_KEY` | opcional: chave criada em Ajustes no painel (goaspekto.com.br/focoradical) |
| `FOCO_COOKIE_2` | opcional: sessão da segunda conta, cadastrada pela própria dona |
| `TELEGRAM_CHAT_ID_2` | opcional: conversa que recebe os avisos da segunda conta |

Depois mande um "oi" para o seu bot no Telegram e rode **Actions → foco-bot → Run workflow → test**.
O chat é descoberto sozinho.

## Arquitetura
- `foco/client.py`: acesso à Foco, com intervalo de 1,1 s entre pedidos e espera quando o site responde 429.
- `foco/events.py` (eventos), `foco/sales.py` (vendas), `foco/telegram.py` (envio com fila: aviso que falha é reenviado).
- `foco/saude.py`: situação das tarefas e registro de erros. `foco/pesquisa.py`: redes, percurso e distâncias lidos no site oficial da prova.
- `foco/painel.py`: envia eventos, vendas e saúde ao painel. Não envia dados de compradores nem bancários.
- `main.py`: vigia (3 min), vendas (3 min), varredura (1 h), painel (15 min). Se o painel cair, o bot segue normal.
- O bot nunca se inscreve sozinho: há termos a aceitar e pontos a perder em caso de desistência.
- `tools/ligar-painel.sh`: guarda a chave do painel no GitHub e leva a conta antiga (pessoal, até 19/11/2026) ao painel.

## Rodar no Mac (opcional)
```bash
pip3 install -r requirements.txt
FOCO_COOKIE="$(pbpaste)" python3 main.py test      # testa a sessão (com o cookie copiado)
FOCO_COOKIE="$(pbpaste)" DRY_RUN=1 python3 main.py events   # mostra no terminal em vez do Telegram
python3 -m unittest discover tests                          # testes
```

## Renovar a sessão
O login da Foco exige captcha, então o bot usa a sessão que você abre no navegador. Quando ela vence, chega um aviso 🔑 no Telegram.
1. Entre no painel da Foco no Chrome, marcando "lembrar de mim", e deixe uma página do painel aberta.
2. Abra `Cmd+Option+I` → aba **Network**, recarregue a página e clique na primeira linha da lista.
3. Em **Request Headers**, copie o valor inteiro de `cookie`.
4. No terminal, dentro da pasta do projeto: `pbpaste | gh secret set FOCO_COOKIE`
5. Rode **Actions → foco-bot → Run workflow → test**.

Esse cookie dá acesso à sua conta, como uma senha: guarde só no Secret e não cole em conversas.

## Trocar o evento em foco
Em `main.py`, `FOCUS_EVENTS` começa vazio (nenhum evento em foco). Para colocar um: `FOCUS_EVENTS = {"269944": "Vila Germânica – Oktoberfest 2026"}`. O número é o ID do evento no painel (aparece no relatório "Vendas por Evento").
