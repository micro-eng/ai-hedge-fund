# Agent protocol for Alpha Factory

This graph **cannot be one-shotted**. Critic feedback is injected back into
evidence via `REVISE`, then the spawn writes handover notes and stops.

**Run it locally.** Cursor Cloud Agents cannot see the Ollama fleet, cannot
keep `memory/` or the paper ledger (gitignored, VM dies with the chat), and
have no benefit for this repo. Migration: [docs/LOCAL.md](docs/LOCAL.md).
Open the clone in Cursor Desktop (local agent). Do not start another Cloud
Agent to "keep going."

The thing you keep working on is the **unified system graph**
(`python -m src.factory.system`). It is one LangGraph with four modes:
`research_tick`, `heartbeat`, `paper_session`, `live_probe`. Interactive Brokers
is a node on that graph (`LIVE_BROKER`) and it stays locked until S6 evidence,
written loss acceptance, a $1,000 notional cap in code, and a reviewed adapter
PR. Do not wire a live account from a chat.

## Fresh agent checklist

1. Read `memory/PROJECT.md`, `memory/HANDOVER.md`, and `memory/STATE.json`.
2. Run one tick only:

```bash
python -m src.factory.system --mode research_tick --offline
```

3. Do not pass `--oneshot`.
4. Stop. Update nothing except by running the tick (it writes memory).
5. Spawn a **new** agent / process. Ralph loop:

```bash
python -m src.factory.ralph --max-spawns 12 --offline
```

Daily paper (accumulates the S6 ledger; still not live):

```bash
python -m src.factory.system --mode paper_session --neutral --offline --no-follow-research-tick
```

IBKR probe (read-only, always locked today):

```bash
python -m src.factory.system --mode live_probe
```

## Why

The harsh critic must send alternatives back into the graph. A single chat that
walks S0–S9 will skip that loop and hallucinate a finished hedge fund.
