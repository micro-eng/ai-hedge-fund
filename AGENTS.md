# Agent protocol — AUD micro fund (IBKR Australia + HIVE)

North star: **earn real AUD** in Australia, at Interactive Brokers Australia,
on local M5 MacBooks next to project HIVE. This is a proprietary book of the
operator's own money. It is not a registered fund and must not take client money.

The graph (`python -m src.factory.system`) has six modes:

- `research_tick` — S0–S9 + critic + Ralph
- `heartbeat` — vendor + local Ollama fleet
- `paper_session` — internal next-open paper ledger
- `live_probe` — read-only IBKR inspection, **never orders**
- `ibkr_paper` — real IBKR **paper** account via Gateway on the M5
- `ibkr_live` — real AUD after `memory/LIVE_APPROVAL.md` and `IBKR_TRANSMIT=1`

LLMs never size orders. Covered calls, long calls, and shorts go through `BookRisk`.

## Fresh agent checklist

1. Read `docs/OPERATOR_CHECKLIST.md`, `docs/NORTH_STAR.md`, `memory/PROJECT.md`.
2. Do not ask the human for IBKR passwords. Gateway stays on the Mac.
3. Do not call OpenRouter on the fund path.
4. One research tick unless asked to implement:

```bash
python -m src.factory.system --mode research_tick --offline
```

IBKR paper (inject a client in tests; on the Mac, IB Gateway paper port 4002):

```bash
python -m src.factory.system --mode ibkr_paper --neutral --offline --no-follow-research-tick
```

## HIVE

Publish fills and critic notes to `HIVE_BUS_PATH` (default `data/hive`).
Consume hypotheses from `data/hive/inbound/`. Never execute HIVE's orders.
