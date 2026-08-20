# North star: real AUD, Australian venue, local metal

This repository is no longer an educational US-sim hedge fund. The operator
runs a **proprietary micro book** in Australia to earn **AUD** that can pay for
intelligence-product subscriptions and growth. Project HIVE sits on the same
M5 MacBooks and exchanges research with this fund. They do not share brokerage
logins.

## What is true

| Item | Decision |
| --- | --- |
| Legal form | Proprietary trading of the operator's own money. Not a registered MIS. Do not take external investors. |
| Venue | Interactive Brokers Australia Pty Ltd, AFSL 453554, ABN 98 166 929 568 |
| Currency | AUD NAV. USD names are allowed via IBKR; risk caps are converted to AUD. |
| Hardware | M5 MacBook(s) running Ollama + IB Gateway + this graph + HIVE |
| Inference | Local only (`ollama` / MLX / llama.cpp). No OpenRouter on the fund process. |
| Execution | IB Gateway on localhost. Paper port 4002. Live port 4001. |
| Strategies | Cash equity, covered calls (US 100-share), long calls (premium cap), short equity (notional cap) |
| ASX options | Off. ASX ETO multiplier is 1,000 shares — too large for a micro book. |
| Human job | Open the IBKR AU account, fund it, sign `LIVE_APPROVAL.md`, keep Gateway logged in. |

## Graph

```bash
python -m src.factory.system --show-graph
python -m src.factory.system --mode ibkr_paper --neutral --offline
python -m src.factory.system --mode ibkr_live --neutral --offline   # needs LIVE_APPROVAL.md
```

`live_probe` still exists and still cannot place orders. That is the inspection
mode. Income is `ibkr_paper` then `ibkr_live`.

## Cross-pollination with HIVE

`src/hive/bus.py` writes JSON events to `HIVE_BUS_PATH` (default `data/hive/outbound`)
and reads hypotheses from `data/hive/inbound`. HIVE can drop per-ticker `features`
that this fund treats as another analyst column. Quantity is still rules + `BookRisk`.
