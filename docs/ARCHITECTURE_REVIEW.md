# Architecture review: from demo to deployable

Scope: review of this repository as a candidate "AI trading system for making money," and the steer applied. Verdict up front: **deployable is achievable and now partially built; "for making money" remains an empirical claim the system must earn through the S4–S6 gates.** Any architecture that promises the second part before the first is fraud with extra YAML.

## Review of what exists

### What is real

| Component | State |
| --- | --- |
| Persona/analyst agents (`src/agents/`) | Real LLM calls, usable as *features* |
| Rules portfolio manager | Deterministic sizing, 20% cap, cash-checked |
| Cost model + next-open fills | In backtester (`--realistic`) and paper broker |
| Factory gates S0–S9 | Executable, halt/kill semantics, critic + REVISE loop |
| Ralph ticks + memory | One tick per spawn, handover notes, checkpoint resume |
| Paper trading loop (`src/factory/daily.py`) | **New**: cron-able daily session, persistent broker, S6 ledger |
| Web app (`app/`) | Visualization only; not in the trading path |

### Critique: weaknesses that block "practical" (and the fixes now in place)

1. **Data vendor single point of failure.** ~~A silent outage looks like a quiet market.~~ **Fixed operationally:** `python -m src.factory.heartbeat` checks vendor prices per ticker and the local LLM fleet, writes `memory/heartbeat.json`, and exits nonzero on red. The daily session refuses to trade with `--require-heartbeat` when the pulse is missing, stale, or red. `ops/crontab.example` chains heartbeat → session → Ralph tick so the graph moves every trading day without a human babysitting a chat. Still open: a second vendor and an on-disk price store.

2. **LLM cost and nondeterminism in the signal path.** **Fixed for cost:** `src/factory/fleet.py` round-robins analyst calls across local Ollama hosts (`OLLAMA_FLEET="http://mbp1.local:11434,..."`), pinning each analyst to the next healthy machine. Four MacBooks share the load; zero API spend. `python -m src.factory.daily --local --local-model qwen3:14b`. Still open: nondeterminism — pin one model version per S5 fold and log it.

3. **No true point-in-time fundamentals.** **Mitigated:** `apply_publication_embargo` in `src/tools/api.py` shifts every fundamentals request back by `FUNDAMENTALS_EMBARGO_DAYS` (factory daily defaults to 45), so decisions cannot read a filing before it plausibly existed. S1 now fails if the embargo is removed. **Not fixed and cannot be fixed here:** restatements — vendors overwrite history; only a true PIT snapshot vendor closes that hole. Until then, treat fundamental signals as suspect at S4.

4. **Universe is a trophy cabinet.** AAPL/MSFT/NVDA measures mega-cap beta. Deployment must run a wider, boring universe before any performance claim survives the critic.

5. **Single-machine, single-process state.** Broker state and ledgers are JSON files. Fine for one operator at paper scale; a live system needs a real database, idempotent writes, and backup. Do not build that until S6 has a reason to exist.

6. **No corporate actions.** Splits and dividends will corrupt both the backtest and the paper NAV. Must be fixed before the 90-session S6 clock starts counting for real.

## The steer: deployment architecture

The honest deployable system is a **paper evidence machine** with a locked live door:

```mermaid
flowchart LR
    subgraph SCHED["Scheduler (cron/systemd, post-close)"]
      T[daily.py --date today]
    end
    subgraph DATA["Data layer"]
      V[financialdatasets.ai]
      C[(price cache)]
      HB[freshness check]
    end
    subgraph SIGNAL["Signal layer"]
      A[3 cheap analysts default]
      AG[aggregate_signals → score]
    end
    subgraph PM["Rules PM"]
      R[rules_portfolio_decide]
      K[caps: 20% name, cash, long-only]
    end
    subgraph EXEC["Execution"]
      Q[queue for T+1 open]
      PB[(PaperBroker state)]
      L[(S6 ledger jsonl)]
    end
    subgraph GATE["Factory gates"]
      S6{90+ sessions?}
      S7[LiveBroker: raises until approved]
    end

    T --> HB --> V --> C --> A --> AG --> R --> K --> Q --> PB --> L --> S6
    S6 -->|pass + human loss acceptance + reviewed adapter PR| S7
    S6 -->|fail/divergence| RECYCLE[back to S2 features]
```

### Deployment runbook

```bash
# install the schedule (edit paths/hosts first)
cat ops/crontab.example

# manual sequence for one day
poetry run python -m src.factory.heartbeat --tickers AAPL,MSFT,NVDA
poetry run python -m src.factory.daily --tickers AAPL,MSFT,NVDA --local --require-heartbeat
poetry run python -m src.factory.run --tick --offline

# local fleet definition (however many machines run Ollama on your LAN)
export OLLAMA_FLEET="http://mbp1.local:11434,http://mbp2.local:11434,http://mbp3.local:11434,http://mbp4.local:11434"

# ops rehearsal without any LLM
poetry run python -m src.factory.daily --neutral
```

Properties that make this deployable rather than a demo:

- **Idempotent**: re-running the same date is a no-op.
- **Next-open discipline**: today's decision fills tomorrow, adversely priced, commission out of cash.
- **Cash-safe**: the broker clamps fills to available cash; it cannot leverage by accident.
- **Evidence-native**: every session appends the exact ledger line S6 counts.
- **Live door locked in code**: `LiveBroker` raises with the requirements list. There is no flag that opens it.

### What "making money" would actually require, in order

1. Wider universe + corporate actions + PIT data (S1 hardening).
2. A signal that survives S4 after 2x costs with deflated Sharpe reported.
3. Walk-forward folds including at least one crisis regime (S5).
4. 90+ honest paper sessions whose fill quality matches the model (S6).
5. A human who signs `memory/LIVE_APPROVAL.md` accepting total loss, a reviewed broker adapter with the $1,000 cap in code, and daily/weekly kill switches (S7).

Most systems die at step 2. That outcome is cheaper here than anywhere else in the pipeline, which is the point of the architecture.

## Critic's standing objections (kept on the record)

- A deployable pipeline is an amplifier: it makes a good signal investable and a bad signal expensive. Nothing in this document creates a signal.
- Paper fills, even adversely priced, are kinder than real books during gaps, halts, and fast tape.
- The three-analyst default was chosen for cost, not for alpha. Treat its output as scaffolding until S4 says otherwise.
