# Alpha Factory

There is no money printer in this repository. Markets pay for scarce, repeatable edge after costs. Celebrity-investor prompts do not create that edge.

This document is the operating graph for turning the educational multi-agent demo into a **research desk with kill gates**. The thing you keep iterating until Interactive Brokers is actually justified is **one function graph**:

```bash
poetry run python -m src.factory.system --show-graph
poetry run python -m src.factory.system --mode research_tick --offline
poetry run python -m src.factory.system --mode paper_session --neutral --offline --no-follow-research-tick
poetry run python -m src.factory.system --mode live_probe
poetry run python src/backtester.py --ticker AAPL,MSFT,NVDA --realistic
```

Modes: `research_tick` (S0–S9 + critic + Ralph), `heartbeat` (vendor/fleet pulse), `paper_session` (S6 ledger), `live_probe` (read-only IBKR node that raises). Cron only chooses a mode. `LIVE_BROKER` is the wiring point; it does not send orders.

A default research tick is supposed to **pass S0 and hand over**. A oneshot walk is supposed to **halt at S4 (blocked)**. Later stages stay locked until evidence exists.

**Runtime is local.** See [docs/LOCAL.md](LOCAL.md). Cloud Agents do not keep `memory/` and cannot reach `OLLAMA_FLEET`.

## Unified system graph

```mermaid
flowchart TD
    ENTRY{mode?} -->|research_tick| BOOT
    ENTRY -->|heartbeat| HEARTBEAT
    ENTRY -->|paper_session| HEARTBEAT
    ENTRY -->|live_probe| HEARTBEAT

    subgraph RESEARCH["Research desk — one Ralph tick"]
      BOOT[BOOT / checkpoint]
      S0[S0 Charter]
      S1[S1 Point-in-time data]
      S2[S2 Signal hygiene]
      S3[S3 Portfolio construction]
      S4[S4 Realistic simulation]
      S5[S5 Walk-forward]
      S6[S6 Paper trading]
      S7[S7 Live micro]
      S8[S8 Scale]
      S9[S9 Monitor]
      CRITIC[Harsh critic]
      REVISE[Inject alternatives]
      RESEARCH_NODE[Idle research playbook]
      HANDOVER[HANDOVER + project memory]
      BOOT --> S0
      S0 & S1 & S2 & S3 & S4 & S5 & S6 & S7 & S8 & S9 --> CRITIC
      CRITIC --> REVISE
      REVISE -->|retry once| S0
      REVISE -->|continue| RESEARCH_NODE --> HANDOVER
    end

    subgraph PAPER["Paper session"]
      PAPER_FILL_OPEN[Fill pending at next open]
      SIGNALS[Persona features]
      RULES_PM[Rules PM]
      QUEUE_ORDERS[Queue for T+1]
      MARK_NAV[Mark NAV]
      PAPER_LEDGER[Append S6 ledger]
    end

    HEARTBEAT[Vendor + fleet heartbeat]
    LIVE_BROKER[IBKR wiring point — locked]
    RALPH_TICK[Optional research tick]
    EMIT_REPORT[emit_report]

    HEARTBEAT -->|red| EMIT_REPORT
    HEARTBEAT -->|green + heartbeat| EMIT_REPORT
    HEARTBEAT -->|green + paper_session| PAPER_FILL_OPEN
    HEARTBEAT -->|green + live_probe| LIVE_BROKER
    PAPER_FILL_OPEN --> SIGNALS --> RULES_PM --> QUEUE_ORDERS --> MARK_NAV --> PAPER_LEDGER --> RALPH_TICK
    LIVE_BROKER --> EMIT_REPORT
    RALPH_TICK -->|follow_research_tick| BOOT
    RALPH_TICK -->|ops only| EMIT_REPORT
    HANDOVER -->|tick budget spent / kill| EMIT_REPORT
    EMIT_REPORT --> END_((END))
```

Code: `src/factory/system.py` (`build_system_graph`). The research-only subgraph remains in `src/factory/graph.py` for tests and `src.factory.run`.

## Master research graph (S0–S9 detail)

```mermaid
flowchart TD
    subgraph S0["S0 Charter"]
      S0A[Live trading OFF]
      S0B[Universe + SPY benchmark]
      S0C[Rules PM + next-open fills]
    end

    subgraph S1["S1 Point-in-time data"]
      S1A[As-of prices]
      S1B[Filings lte decision date]
      S1C[No future news]
    end

    subgraph S2["S2 Signal hygiene"]
      S2A[Personas → features]
      S2B[Score in -1 to 1]
      S2C[LLM never sizes]
    end

    subgraph S3["S3 Portfolio construction"]
      S3A[20% name cap]
      S3B[Cash + exposure caps]
      S3C[Shorts off by default]
    end

    subgraph S4["S4 Realistic simulation"]
      S4A[Next-bar open fill]
      S4B[Spread + slip + commission]
      S4C[After-cost vs SPY]
    end

    subgraph S5["S5 Walk-forward"]
      S5A[Train 24m / test 6m]
      S5B[Freeze params]
      S5C[Majority folds pass]
    end

    subgraph S6["S6 Paper trading"]
      S6A[Frozen policy]
      S6B[90 session ledger]
      S6C[Fill quality vs model]
    end

    subgraph S7["S7 Live micro"]
      S7A["$1000 notional max"]
      S7B[Daily -2% / weekly -5% kill]
      S7C[Human confirm]
    end

    subgraph S8["S8 Scale"]
      S8A[90 live sessions]
      S8B[Capacity / slippage]
    end

    subgraph S9["S9 Monitor"]
      S9A[Drift + costs + outages]
      S9B[Recycle to S2 or kill]
    end

    KILL[[KILL / recycle]]

    S0 --> CRITIC
    S1 --> CRITIC
    S2 --> CRITIC
    S3 --> CRITIC
    S4 --> CRITIC
    S5 --> CRITIC
    S6 --> CRITIC
    S7 --> CRITIC
    S8 --> CRITIC
    S9 --> CRITIC

    subgraph CRITIC["Harsh critic"]
      C1[Attack the plan]
      C2[Attack the execution]
      C3[Force alternative hypotheses]
      C4{Blocking a false PASS?}
    end

    subgraph RESEARCH["Idle research"]
      R1[arXiv]
      R2[HF papers]
      R3[Semantic Scholar]
      R4[Seed blogs / AQR / SSRN]
      R5[(Playbook)]
    end

    CRITIC --> C4
    C4 -->|yes: reject single-story PASS| KILL
    C4 -->|no: dissent recorded| S1
    C4 -->|no: dissent recorded| S2
    C4 -->|no: dissent recorded| S3
    C4 -->|no: dissent recorded| S4
    C4 -->|no: dissent recorded| S5
    C4 -->|no: dissent recorded| S6
    C4 -->|no: dissent recorded| S7
    C4 -->|no: dissent recorded| S8
    C4 -->|no: dissent recorded| S9
    C4 -->|idle: not blocking| RESEARCH
    RESEARCH --> R5
    S0 -->|live requested| KILL
    S1 -->|look-ahead| KILL
    S2 -->|LLM sizes orders| KILL
    S3 -->|limit breach| KILL
    S4 -->|no edge after costs| KILL
    S5 -->|in-sample only| KILL
    S6 -->|paper diverges| KILL
    S7 -->|loss cap / no human| KILL
    S8 -->|slippage grows| KILL
    S9 -->|unexplained drift| KILL
```

Each pipeline node writes `pass`, `fail`, `blocked`, or `kill`. After every stage, **CRITIC** red-teams the work. A pretty S4 PASS with no competing tests is rejected. When the critic is not blocking, **RESEARCH** harvests arXiv, Hugging Face papers, Semantic Scholar, and a seed library of practitioner notes into the playbook.

Fail/block/kill still stop promotion. They never skip forward.

## Daily execution graph

This is what a single session looks like once S4+ is in use. It replaces “ask an LLM for a quantity and fill at today’s close.”

```mermaid
sequenceDiagram
    participant Data as Point-in-time data
    participant Agents as Persona agents
    participant Feat as aggregate_signals
    participant Rules as rules_portfolio_decide
    participant Book as Pending book
    participant Mkt as Next open
    participant Risk as Kill limits

    Data->>Agents: prices, filings, news as-of T close
    Agents->>Feat: bullish/bearish/neutral + confidence
    Feat->>Rules: score in [-1, 1]
    Rules->>Book: order for T+1 (quantity from cash/caps)
    Note over Book: No broker call on day T
    Book->>Mkt: fill at T+1 open ± spread/slip + commission
    Mkt->>Risk: mark-to-market at T+1 close
    Risk-->>Book: flatten or halt if a kill trips
```

Demo mode (`src/backtester.py` without `--realistic`) still fills at the decision-day close with zero costs. That path is for teaching the UI. It is not allowed to leave S0.

---

## Harsh critic and idle research

The critic is a first-class graph node, not a comment in the README.

**When a stage just ran**, the critic attacks planning and execution in writing, then forces at least three alternative hypotheses with tests. That packet is sent **back into the graph** through `REVISE`: alternatives are merged into `evidence`, the stage may retry once, then the spawn writes handover notes and **stops**. The rest of the graph is walked by fresh Ralph spawns, not by this chat.

Plumbing PASSes (S0–S3) are allowed through with dissent. S4+ PASSes without competing explanations, a trial count / deflated Sharpe, cost stress, and (for a tiny mega-cap book) SPY residualization are **rejected**, injected, retried once, then handed over. You do not get to keep a single story, and you do not get to one-shot S0–S9.

**When the critic is not blocking** — the stage already failed/blocked honestly, or dissent was recorded and the run may advance — it switches to research mode and widens the playbook from:

| Source | What it is for |
| --- | --- |
| Seed library | Bailey DSR, Harvey/Liu/Zhu, López de Prado PBO/AFML, Gu-Kelly-Xiu, Lopez-Lira/Tang LLM headlines, Almgren–Chriss, AQR cost notes |
| arXiv API | Live papers matching the halted stage |
| Hugging Face papers | Same queries via `huggingface.co/api/papers/search` |
| Semantic Scholar | Title/abstract harvest |

Entries append to `data/factory/playbook.jsonl`. CLI defaults to online harvest; `--offline` uses the seed library only.

The critic will not add more celebrity-investor agents. Typical forced alternatives: mega-cap beta, restatement leak, LLM confidence as prose, unstressed costs, walk-forward that saw the answer.

---

## S0 — Charter and constraints

**Purpose.** Freeze the rules of the game before anyone looks at a backtest.

| Item | Factory default |
| --- | --- |
| Live trading | `false` (killed if set true) |
| Benchmark | SPY |
| Portfolio | `rules` (LLM sizing fails S0) |
| Fills | `next_open` (same-bar close fails S0) |
| Shorts | off |
| Name cap | 20% of book |
| Gross exposure | 120% |
| Decision authority | Rules propose; critic red-teams; a human would have to approve any future live ticket |

**Inputs.** Universe list, cash, cost model.

**Process.** Refuse guaranteed-profit framing. Record the benchmark. Lock execution mode.

**Outputs.** A charter object stored on factory state.

**Gate.** PASS only if live trading is off, fills are next-open, and the portfolio engine is rules-based.

**Kill.** Any request to “just turn on a broker” from S0.

**Code.** `src/factory/config.py`, `stage_s0_charter`.

---

## S1 — Point-in-time data

**Purpose.** Every number the agents see must have been knowable at the decision timestamp.

```mermaid
flowchart LR
    subgraph allowed [Knowable at T]
      P[T close and earlier bars]
      F[Filings with report_period <= T]
      N[Headlines timestamped <= T]
    end
    subgraph forbidden [Look-ahead]
      X1[T+1 open used as a feature]
      X2[Restated financials]
      X3[News from after T]
      X4[Warming cache with backtest end date]
    end
    allowed --> Decision[Score at T]
    Decision --> NextOpen[Fill at T+1 open]
    forbidden --> Kill[Kill the study]
```

**What changed in this repo.** `Backtester.prefetch_data` no longer warms fundamentals, news, or insiders using the backtest end date. Agents already request those series with `end_date = current session`. `--realistic` fills at the next open, not the signal close.

**Gate.** PASS if the factory run is locked to next-open and fundamentals queries constrain `report_period_lte`.

**Kill.** Any feature that can see the future. If a vendor cannot serve true point-in-time fundamentals, treat that series as tainted and drop it.

**Required later, not faked here.** Corporate actions, dividend handling, surviving-name bias, and a delay for filings that were not readable at 4pm on the print date.

---

## S2 — Signal hygiene

**Purpose.** Keep the persona agents as *research features*, not as portfolio managers.

Mapping:

1. Each agent emits `signal ∈ {bullish, bearish, neutral}` and `confidence ∈ [0, 100]`.
2. `aggregate_signals` ignores the risk node, clips confidence, and produces a score in `[-1, 1]`.
3. The score is an input to S3. The LLM text is stored as `reasoning` only.

**Gate.** PASS if quantity cannot come from an LLM.

**Kill.** Free-form “buy 350 shares because Buffett would.”

**How to actually get better from here.** Stop adding more celebrity names. Add numeric columns the market might still misprice: quality, residual momentum after factor residualization, filing-surprise, borrow tightness. If a feature is just “the model read last year’s 10-K,” assume it is already priced.

---

## S3 — Portfolio construction

**Purpose.** Turn a score into an order with boring arithmetic.

| Score | Empty book | Already long |
| --- | --- | --- |
| `>= 0.25` | Buy up to cash and 20% cap | Hold / add only if under cap |
| `-0.10` to `0.25` | Hold | Hold |
| `<= -0.10` | Hold (no auto-short) | Sell half, or all if `<= -0.35` |
| `<= -0.60` and shorts on | Short under the same cap | Cover first, do not flip in one ticket |

**Gate.** Toy book: max-bullish cannot spend more than cash or the name cap. Max-bearish cannot short while shorts are disabled.

**Kill.** Any path that lets gross exposure, name count, or a single weight exceed the charter.

**Code.** `src/factory/engine.py` `rules_portfolio_decide`, used by `src/agents/portfolio_manager.py` when `portfolio_mode=rules`.

---

## S4 — Realistic simulation

**Purpose.** Ask a question that can be false: after friction, versus SPY, over a year of sessions, is there anything left?

Default friction (conservative, not a prediction of your broker):

- half-spread 5 bps
- slippage 5 bps
- $0.005/share commission, $1 minimum
- 5 bps/day borrow if shorts are ever enabled

**Fill rule.** Decide on session T close. Fill at session T+1 open, pushed adversely by spread + slippage. Commission comes out of cash. The last backtest day does not get a magical same-day fill.

**Gates (all required).**

- at least 252 trading days
- Sharpe after costs `>= 0.5`
- max drawdown `<= 25%`
- annualized excess versus SPY `>= 0`
- no shorts unless explicitly enabled

Missing equity/benchmark data is **blocked**, not passed. The factory will not hallucinate a Sharpe.

Supply evidence as JSON:

```json
{
  "research": {
    "equity_curve": [100000, 100100],
    "daily_returns": [0.001],
    "benchmark_returns": [0.0004],
    "trading_days": 252,
    "shorts_used": false
  }
}
```

```bash
poetry run python -m src.factory.system --mode research_tick --evidence path/to/report.json
```

**Kill.** A pretty demo curve on three mega-caps with zero costs. That is the old backtester. It is not evidence.

Most honest studies die here. That is the point.

---

## S5 — Walk-forward validation

**Purpose.** Stop fitting the story to one window.

```mermaid
gantt
    title Rolling 24-month train / 6-month test
    dateFormat YYYY-MM
    section Fold1
    Train :t1, 2018-01, 24M
    Test  :s1, after t1, 6M
    section Fold2
    Train :t2, 2018-07, 24M
    Test  :s2, after t2, 6M
    section Fold3
    Train :t3, 2019-01, 24M
    Test  :s3, after t3, 6M
```

**Rules.** Parameters freeze before each test fold. You may not retune on the test. At least 60% of folds must clear S4 gates.

**Kill.** One lucky 2023 NVDA window.

This stage is blocked until `evidence.walk_forward_folds` is provided. Do not generate fake folds.

---

## S6 — Paper trading

**Purpose.** The only out-of-sample that matters is the next 90 sessions, live, with the policy frozen.

Ledger: one JSON line per session in `data/factory/paper_ledger.jsonl`:

```json
{"date":"2026-04-02","decisions":{"AAPL":{"action":"hold","quantity":0}},"fills":[],"nav":100000,"spy":1.0}
```

**Gate.** `>= 90` sessions, same universe, same cost model, next-open fills.

**Deployable loop.** `python -m src.factory.daily` runs one session end-to-end: fill yesterday's queue at today's open through the persistent `PaperBroker`, compute signals, queue tomorrow's orders, mark NAV, append the ledger line above. Idempotent per date; cron it after the close. See `docs/ARCHITECTURE_REVIEW.md`.

**Kill.** Paper NAV diverges from the last walk-forward fold in a way that says the sim was a toy (fill quality, borrow, halted names).

No broker is attached. Paper is a ledger, not a hope.

---

## S7 — Live micro capital

**Purpose.** If — and only if — S6 passed, you may risk a trivial amount of real money to test operations, not to get rich.

| Limit | Value |
| --- | --- |
| Max notional | $1,000 |
| Daily loss kill | 2% |
| Weekly loss kill | 5% |
| Attendance | Human must confirm every ticket |
| Broker | Not in this repo |

`--live-trading` is killed at S0. `--accept-loss` still leaves S7 **blocked**. `src/factory/broker.py` now contains the door itself: `LiveBroker` raises `LiveBrokerLocked` with the full requirements list (S6 pass, written loss acceptance in `memory/LIVE_APPROVAL.md`, notional cap in code, reviewed adapter PR). Adding a broker before S6 pass is how people donate money to market makers.

**Kill.** Unattended live orders, loss-cap breach, or “I’ll size up because the paper looked good this week.”

---

## S8 — Capacity and scale

**Purpose.** Size is a different strategy. Slippage rises, borrow disappears, fills gap.

Scale only after 90 live micro sessions with no kill, and only while estimated slippage remains inside the S4 cost model.

**Kill.** Live Sharpe collapse or capacity-driven cost blow-up. Return to S2. Do not add capital to a dying book.

---

## S9 — Monitor and recycle

Continuous checks, not a dashboard vanity panel:

- signal-score distribution vs the research window (drift)
- realized spread/slip vs the cost model
- data outages and vendor revisions
- exposure, name count, and kill-switch wiring

Breach with no human response kills the book. Explained decay recycles to S2.

---

## What this repo implements now vs later

| Stage | Now | Later |
| --- | --- | --- |
| S0 | Executable charter, live killed | Legal/compliance review if you ever go live |
| S1 | Prefetch no longer end-date leaks; next-open path | True PIT vendor, corp actions |
| S2 | Deterministic aggregator | Residual factors, unique data |
| S3 | Rules PM + 20% cap | Turnover penalty, sector caps |
| S4 | Cost model, next-open fills, gate math, **critic rejects single-story PASSes** | Full realistic backtest report writer vs SPY |
| S6 | **Deployable daily paper loop** (`daily.py`, `PaperBroker`, ledger) | Second data vendor, corp actions, DB-backed state |
| S7 | `LIVE_BROKER` node + `IbkrProbe` (no orders); `LiveBroker` locked with 4-condition gate | Reviewed `ibkr_live.py` adapter PR after S6 pass |
| S5, S8–S9 | Nodes that **block** until evidence exists | Fold runner, capacity model, monitors |
| CRITIC | Deterministic red-team + forced alternatives | Optional LLM prose on top of the same attacks |
| REVISE | Injects critic tests back into evidence; one in-graph retry | Human-authored responses to each test |
| HANDOVER / Ralph | One tick per spawn, PROJECT.md + HANDOVER.md | Cursor/cloud agent orchestrator |
| RESEARCH | Seed library + arXiv/HF/S2 harvest | Firecrawl blog crawl, SSRN bulk |

That split is the product. A graph that “plans and executes a money printer” would be a lie. This graph plans honestly and executes only the stages that can be proven.

## Runbook

1. Read the charter and `AGENTS.md`. If you need guaranteed profit, stop.
2. `poetry run python -m src.factory.system --mode research_tick --offline` — one stage + critic + REVISE + research + handover. Expect Ralph `continue`.
3. Read `memory/HANDOVER.md`. Spawn a **fresh** agent or run `poetry run python -m src.factory.ralph --max-spawns 12 --offline`.
4. Do not use `--oneshot` except in tests. A one-shot walk skips the point of critic feedback loops.
5. `poetry run python src/backtester.py --ticker AAPL,MSFT,NVDA --realistic` — research sim, still not live.
6. Evidence JSON must include `alternatives` and deflated Sharpe before S4 can honestly pass. The critic will inject tests if you omit them, then retry once, then hand over.
7. Paper evidence: `poetry run python -m src.factory.system --mode paper_session --neutral --offline --no-follow-research-tick`.
8. IBKR probe (always locked today): `poetry run python -m src.factory.system --mode live_probe`.
9. Only after S5 and S6 pass across many Ralph spawns should anyone even discuss a $1,000 live micro account.

## Tests

```bash
poetry run pytest tests -q
```
