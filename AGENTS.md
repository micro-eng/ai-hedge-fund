# Agent protocol for Alpha Factory

This graph **cannot be one-shotted**. Critic feedback is injected back into
evidence via `REVISE`, then the spawn writes handover notes and stops.

## Fresh agent checklist

1. Read `memory/PROJECT.md`, `memory/HANDOVER.md`, and `memory/STATE.json`.
2. Run one tick only:

```bash
python -m src.factory.run --tick --offline
```

3. Do not pass `--oneshot`.
4. Stop. Update nothing except by running the tick (it writes memory).
5. Spawn a **new** agent / process. Ralph loop:

```bash
python -m src.factory.ralph --max-spawns 12 --offline
```

## Why

The harsh critic must send alternatives back into the graph. A single chat that
walks S0–S9 will skip that loop and hallucinate a finished hedge fund.
