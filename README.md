# Inversio

Sistema personal d'inversió automàtica amb agents de Claude. Analitza accions, ETF i
criptomonedes, decideix amb horitzó de dies a setmanes (swing trading) i opera sol dins de límits
de risc fixats en codi. Comença sempre en **paper trading**; el mode live (diners reals) només
s'activa amb una configuració explícita i amb capital petit (vegeu [Mode live](#mode-live-diners-reals)).

> ⚠️ Projecte personal experimental. No és assessorament financer ni fiscal.

## Arquitectura

```
Dades (yfinance, ccxt, Finnhub)
  → 3 agents analistes (tècnic, notícies/sentiment, fonaments; cripto sense fonaments)
  → agent decisor
  → MÒDUL DE RISC (codi determinista, sense IA)
  → broker (paper: IBKR paper / simulat · live: IBKR + Kraken)
  → diari de decisions + mòdul fiscal (PostgreSQL)
  → API FastAPI → app iOS
Cada nit: conciliació amb els brokers · cada dissabte: autoavaluació amb propostes que aproves a l'app
```

| Carpeta | Contingut |
|---|---|
| `backend/inversio/agents/` | Client de Claude (`beta.messages.parse`, thinking adaptatiu, fallbacks) i agents |
| `backend/inversio/risk.py` | Límits de risc i validació de cada ordre |
| `backend/inversio/tax/` | Lots FIFO, regla dels dos mesos, informe anual per a Renta Web |
| `backend/inversio/brokers/` | IBKR (`ib_async`), Kraken (`ccxt`, només live), broker simulat |
| `backend/inversio/engine.py` | Cicles, stops, aturada d'emergència, fotos del patrimoni |
| `backend/inversio/api/app.py` | API de control |
| `backend/inversio/scheduler.py` | Planificador |
| `backend/inversio/reconcile.py` | Conciliació diària amb els comptes reals (sense IA) |
| `backend/inversio/review.py` | Autoavaluació setmanal i propostes de canvi |
| `app/` | App iOS (Expo) |

## Límits de risc per defecte

Màx. 10 % per actiu · màx. 30 % en cripto · stop-loss obligatori (5 %, màx. 10 %) · pèrdua diària
màx. 2 % (bloqueja compres) · drawdown màx. 10 % (atura el bot i avisa) · màx. 5 operacions/dia ·
confiança mínima 0,6 · només ordres limitades · import mínim 50 € · evita recompres que bloquegin
pèrdues fiscals. Endurir és immediat; afluixar requereix `confirm: true`.

## Planificador (Europe/Madrid)

- Accions i ETF: dl-dv a les 16:00
- Cripto: cada 4 hores
- Stops i objectius: cada 15 minuts (també amb el bot en pausa)
- Foto del patrimoni: cada hora
- Conciliació amb els brokers reals: cada dia a les 23:30
- Autoavaluació setmanal: dissabte a les 10:00

## API

Totes les rutes (excepte `/health`) requereixen `Authorization: Bearer $API_TOKEN`.

| Mètode | Ruta | Descripció |
|---|---|---|
| GET | `/status` | Estat del bot, patrimoni, P&L del dia, drawdown |
| GET | `/portfolio` | Posicions amb P&L, stop i objectiu; efectiu per broker |
| GET | `/decisions` | Diari: raonament dels agents i veredicte de risc (`limit`, `symbol`, `before_id`) |
| GET | `/decisions/{id}` | Una decisió concreta |
| GET | `/orders` | Ordres (`limit`, `status`) |
| GET | `/equity` | Evolució del patrimoni (`days`) |
| GET | `/tax/{any}` | Informe fiscal anual |
| GET/PUT | `/risk-limits` | Límits de risc (afluixar requereix `confirm: true`) |
| GET/PUT | `/universe` | Univers d'actius (`{"assets": [{"symbol", "asset_class", "enabled"}]}`) |
| POST | `/bot/pause`, `/bot/resume` | Pausar / reprendre |
| POST | `/bot/kill` | Aturada d'emergència: cancel·la ordres i ven tot (`{"confirm": true}`) |
| POST | `/cycle/{stock\|crypto}` | Executa un cicle ara |
| POST | `/devices` | Registra un token d'Expo Push |
| POST | `/backtests` | Llança un backtest (amb agents cal `confirm: true`: sense, retorna 409 amb el cost estimat) |
| GET | `/backtests`, `/backtests/{id}` | Llista i resultat dels backtests |
| GET | `/reconciliations` | Historial de conciliacions |
| POST | `/reconcile` | Concilia ara amb els brokers reals |
| GET | `/reviews`, `/reviews/{id}` | Autoavaluacions setmanals i les seves propostes |
| POST | `/reviews/run` | Genera una autoavaluació ara (1 crida a Claude) |
| GET | `/proposals` | Propostes (`status`, per defecte `pending`) |
| POST | `/proposals/{id}/approve` | Aplica una proposta (si afluixa límits, cal `confirm: true`) |
| POST | `/proposals/{id}/reject`, `/proposals/{id}/revoke` | Rebutja una proposta / retira una lliçó aprovada |
| POST | `/chat` | Pregunta al tutor (`{"message", "conversation_id"?}`) |
| GET | `/chat/conversations`, `/chat/conversations/{id}` | Converses del xat i els seus missatges |
| DELETE | `/chat/conversations/{id}` | Esborra una conversa |

## Backtesting

Reprodueix una estratègia amb dades històriques (Yahoo Finance, valorades en euros amb el canvi
històric) i la compara amb comprar i mantenir l'S&P 500 (SPY). Passa pel mateix mòdul de risc.

- `strategy: "sma"`: referència determinista (creuament de mitjanes), sense cost.
- `strategy: "agents"`: el decisor amb només l'analista tècnic. Per evitar biaix d'anticipació, el
  model només veu barres fins al dia de la decisió, els actius s'anonimitzen (`ACTIU_A`, preus
  rebasats a 100, sense dates) i l'ordre s'executa a l'obertura de l'endemà.
- Les mètriques es separen abans i després de `MODEL_KNOWLEDGE_CUTOFF`: només el tram posterior és
  realment fora de mostra. Cada pas fa ~2 crides a Claude per actiu.

## Posada en marxa

1. Servidor amb Docker i [Tailscale](https://tailscale.com/) instal·lats.
2. `cp .env.example .env` i omple `API_TOKEN`, `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY` i, si fas
   servir IBKR, `TWS_USERID`/`TWS_PASSWORD` del compte **paper**. Posa `API_BIND` a la IP de
   Tailscale del servidor.
3. Amb IBKR: `docker compose --profile ibkr up -d --build`.
   Sense IBKR (broker simulat): posa `STOCK_BROKER=simulated` i `docker compose up -d --build`.
4. Prova: `curl -H "Authorization: Bearer $API_TOKEN" http://<ip-tailscale>:8000/status`.
5. Llança un cicle manual: `curl -X POST -H "Authorization: Bearer $API_TOKEN" http://<ip-tailscale>:8000/cycle/crypto`
   i revisa `/decisions`.

## Mode live (diners reals)

El mode live fa servir IBKR (accions i ETF) i, opcionalment, Kraken (cripto) amb diners reals. Només
s'activa si **totes** aquestes condicions es compleixen; si no, el servidor no arrenca:

- `TRADING_MODE=live` i `LIVE_CONFIRMATION=ENTENC_QUE_OPERO_AMB_DINERS_REALS`.
- `STOCK_BROKER=ibkr` i `IB_ACCOUNT` amb el teu compte real (no un `DU...` de paper).
- El capital assignat (`STOCK_STARTING_CASH_EUR` + `CRYPTO_STARTING_CASH_EUR` si hi ha Kraken) no supera
  `LIVE_MAX_CAPITAL_EUR`, que té un sostre de 10.000 € al codi.
- Una **base de dades separada** de la de paper: el motor es nega a arrencar si hi troba operacions de
  l'altre mode, perquè els lots fiscals han de ser només reals.

A més, en live cada compra es limita a `LIVE_MAX_ORDER_EUR`, i continuen vigents tots els límits de risc.

### Preparació

1. **IBKR:** compte de tipus *Cash* (no *Margin*): així no hi pot haver palanquejament. Per comprar accions
   dels EUA cal tenir dòlars al compte (converteix-los tu a IBKR); si no, l'ordre es rebutja o el saldo en
   USD queda negatiu, i la conciliació ho marca com a discrepància i posa el bot en pausa.
2. **Kraken (opcional):** crea una clau d'API amb només *Query Funds*, *Query Open/Closed Orders & Trades*,
   *Create & Modify Orders* i *Cancel/Close Orders*. **Mai** *Withdraw Funds*. A més, el codi bloqueja
   qualsevol mètode de retirada, transferència, marge o derivats.
3. Al `.env`:
   ```
   TRADING_MODE=live
   LIVE_CONFIRMATION=ENTENC_QUE_OPERO_AMB_DINERS_REALS
   LIVE_MAX_CAPITAL_EUR=1000
   LIVE_MAX_ORDER_EUR=250
   STOCK_STARTING_CASH_EUR=800
   CRYPTO_STARTING_CASH_EUR=200
   POSTGRES_DB=inversio_live
   IB_TRADING_MODE=live
   IB_PORT=4003
   IB_ACCOUNT=U1234567
   TWS_USERID=...          # usuari del compte real
   TWS_PASSWORD=...
   KRAKEN_API_KEY=...
   KRAKEN_API_SECRET=...
   ```
   El capital assignat és el que el bot pot fer servir; el compte pot tenir més diners teus, que el bot
   no tocarà. Amb poc capital, el màxim del 10 % per actiu pot no arribar per a una sola acció cara: el
   bot simplement no la comprarà.
4. `docker compose --profile ibkr up -d --build`. IB Gateway demanarà l'aprovació de l'accés (2FA)
   a l'app d'IBKR del mòbil.
5. A l'app, la pantalla d'Inici mostrarà **LIVE** en vermell.

### Conciliació diària

Cada nit (i amb **Concilia ara** a la pantalla Control) es compara el llibre intern del bot amb el compte
real: posicions, efectiu en euros i saldos negatius. Les posicions que el bot no gestiona només generen
un avís. Si falten posicions o efectiu, o hi ha algun saldo negatiu, el bot es posa en **pausa** (els
stops continuen actius) i rebs una notificació. Revisa-ho i reprèn-lo des de l'app amb Face ID.

### Autoavaluació setmanal

Cada dissabte Claude revisa la setmana (decisions, operacions, rebuigs del mòdul de risc i rendiment
contra l'S&P 500) i pot proposar fins a 5 canvis: límits de risc, univers d'actius o *lliçons* (criteris
breus que el decisor tindrà en compte a partir d'aleshores). Les propostes es validen amb codi i **mai
s'apliquen soles**: les aproves o rebutges a l'app, i afluixar un límit demana Face ID. No es pot
proposar desactivar la protecció de la regla dels dos mesos.

## Xat (tutor d'inversió)

La pestanya **Xat** de l'app és un tutor amb qui pots parlar per aprendre i resoldre dubtes. Coneix la
cartera, les últimes decisions i ordres, els límits de risc, l'informe fiscal de l'any i les propostes
pendents: li pots preguntar, per exemple, per què el bot va fer una operació o què vol dir un rebuig del
mòdul de risc.

- És **només de lectura**: no té eines ni accés al broker, i no pot fer ordres, canviar límits ni aprovar
  propostes.
- El context de la cartera li arriba dins d'etiquetes `<dades>`, com als altres agents.
- No és assessorament financer ni fiscal.
- Té un model propi (`CHAT_MODEL`, per defecte `claude-sonnet-5-5` amb esforç `low`) per abaratir-lo:
  cada missatge és una crida a Claude. Les converses es desen al servidor i es poden esborrar.

## Desenvolupament

```bash
cd backend
pip install -e ".[dev]"
pytest -q
```

Els tests fan servir SQLite en memòria i fakes: sense xarxa ni crides reals a Claude.

## App iOS

L'app és a [`app/`](app/README.md): instruccions de Tailscale, EAS Build i TestFlight.

## Fases

- **Fase 1:** backend complet en paper trading.
- **Fase 2:** app iOS amb Expo, notificacions push, backtesting.
- **Fase 3 (aquesta):** mode live amb capital petit, conciliació diària i autoavaluació setmanal.
