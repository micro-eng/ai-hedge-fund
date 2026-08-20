# Local-first operator

The Alpha Factory is a **LAN process**, not a Cursor Cloud Agent.

Cloud VMs cannot see `memory/`, the paper ledger, or Ollama on your MacBooks.
Those files are gitignored on purpose. A cloud chat that "keeps working" on
this graph is writing into a throwaway disk.

Do **not** add `.cursor/environment.json` to pull this repo back into Cloud Agents.

## What does not migrate from the cloud

| Thing | Why |
| --- | --- |
| `memory/STATE.json`, `HANDOVER.md`, `heartbeat.json` | Gitignored. Each cloud VM is a new disk. |
| `data/factory/paper_broker.json` and `paper_ledger.jsonl` | Gitignored. S6 evidence only counts on the operator. |
| `.env` / API keys | Never committed. |
| `OLLAMA_FLEET` hosts (`*.local:11434`) | Private LAN. Cloud egress cannot reach them. |
| This Cloud Agent's conversation | Not project memory. Ralph reads `memory/`, not the chat. |

The **code** is already on GitHub. Migration is: check it out on a machine that can talk to Ollama, then stop using Cloud Agents for ticks.

## Checkout (one operator Mac)

```bash
git clone https://github.com/micro-eng/ai-hedge-fund.git
cd ai-hedge-fund
git fetch origin cursor/alpha-factory-pipeline-e1cb
git checkout cursor/alpha-factory-pipeline-e1cb
```

After the PR merges, use `main` instead of the feature branch.

```bash
# Python 3.11+
curl -sSL https://install.python-poetry.org | python3 -
poetry install
cp .env.example .env
```

Edit `.env` on that machine (values never go in git):

```bash
FINANCIAL_DATASETS_API_KEY=...
OLLAMA_FLEET=http://127.0.0.1:11434,http://mbp2.local:11434,http://mbp3.local:11434,http://mbp4.local:11434
OLLAMA_BASE_URL=http://127.0.0.1:11434
FUNDAMENTALS_EMBARGO_DAYS=45
```

On every Ollama host: install Ollama, pull the model, bind it on the LAN.

```bash
ollama pull qwen3:14b
# Ollama must listen on 0.0.0.0:11434 on fleet machines, not only 127.0.0.1
```

Bootstrap dirs and run the doctor **on the operator**, not in Cloud:

```bash
poetry run python -m src.factory.local --bootstrap
```

Exit `0` means local and healthy. Exit `3` means you are still in a Cloud Agent — that is intentional.

## Cursor Desktop (local agent)

1. Open the cloned folder in **Cursor Desktop** on the operator Mac.
2. Use a **local** agent / Composer. Do not start a Cloud Agent / Background Agent on this repo.
3. Fresh agents still follow `AGENTS.md`: one `research_tick`, then stop. Memory is now on this disk.
4. Secrets stay in `.env`. Do not paste keys into the cloud chat.

Local Agent is useful for code. The **scheduled graph** is still a shell/cron/launchd job, not a chat.

## First local ticks

```bash
# pulse: vendor + fleet
poetry run python -m src.factory.system --mode heartbeat --tickers AAPL,MSFT,NVDA

# ops rehearsal (no LLM)
poetry run python -m src.factory.system --mode paper_session --neutral --offline --no-follow-research-tick

# real paper session on the fleet (costs electricity, not API)
poetry run python -m src.factory.system --mode paper_session --local --local-model qwen3:14b --offline --follow-research-tick

# one research tick (writes memory/)
poetry run python -m src.factory.system --mode research_tick --offline
```

Confirm files exist on **this** machine:

- `memory/STATE.json`
- `memory/HANDOVER.md`
- `memory/heartbeat.json`
- `data/factory/paper_ledger.jsonl`

## Schedule (operator, not cloud)

Linux/cron: `ops/crontab.example` (edit the `cd` path).

macOS launchd: copy `ops/com.alphafactory.paper.plist.example` to `~/Library/LaunchAgents/`, fix the paths, then:

```bash
launchctl load ~/Library/LaunchAgents/com.alphafactory.paper.plist
```

## After you are local

- Do not keep asking the Cloud Agent to Ralph-tick. It cannot accumulate S6.
- Merge/pull on the operator; run the doctor after pulls.
- Back up `memory/` and `data/factory/` like any other ledger (Time Machine is enough at paper scale).
- IBKR stays a locked node until S6 + written loss acceptance + $1,000 cap + reviewed adapter PR. TWS would also run on this LAN, not in the cloud.
