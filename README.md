# Inversio

Sistema personal d'inversió automàtica amb agents de Claude. Analitza accions, ETF i
criptomonedes, decideix amb horitzó de dies a setmanes (swing trading) i opera sol dins de límits
de risc fixats en codi. Comença sempre en **paper trading**.

> ⚠️ Projecte personal experimental. No és assessorament financer ni fiscal.

## Arquitectura

```
Dades (yfinance, ccxt, Finnhub)
  → 3 agents analistes (tècnic, notícies/sentiment, fonaments; cripto sense fonaments)
  → agent decisor
  → MÒDUL DE RISC (codi determinista, sense IA)
  → broker (IBKR paper / broker simulat)
  → diari de decisions + mòdul fiscal (PostgreSQL)
  → API FastAPI → app iOS (Fase 2)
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
- **Fase 2 (aquesta):** app iOS amb Expo, notificacions push, backtesting.
- **Fase 3:** mode live amb capital petit (només quan l'usuari ho demani), conciliació diària i autoavaluació.
