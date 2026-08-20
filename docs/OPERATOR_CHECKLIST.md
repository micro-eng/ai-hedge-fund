# Operator checklist — what you do, what the agent never gets

This cloud agent **cannot** hold your brokerage password, cannot receive a
wire, and cannot sit next to IB Gateway. You run the fund on an M5 MacBook
alongside HIVE. Below is every login, permission, and the only place seed
capital should go.

## 1. Do not send money or passwords here

| Send to this agent? | Item |
| --- | --- |
| No | IBKR username / password / 2FA |
| No | Bank login |
| No | Seed capital, BSB, or AUD |
| No | OpenRouter / OpenAI keys for the trading path |
| Optional, later | GitHub access to the HIVE repo, if you want code-level merge |

Tell the agent the **IBKR account number** (DUxxxx paper / Uxxxx live) once
the account exists. That is an identifier, not a credential.

## 2. Brokerage login (you create this)

1. Open an account at [Interactive Brokers Australia](https://www.interactivebrokers.com.au/)
   (Interactive Brokers Australia Pty Ltd, **AFSL 453554**).
2. Complete KYC with an Australian ID, TFN, and residential address.
3. Sign a **W-8BEN** in Client Portal so US-listed names withhold at treaty rates.
4. In Client Portal → Settings → Account Settings, request:
   - Stocks (ASX + US)
   - **Margin** (required for shorts)
   - **Options** — US covered calls need the covered-call / level that lets you **sell calls against stock**; long calls need a long-options permission
   - Short stock / locate
5. A **paper trading** account is created automatically. Use it first.
6. On the M5 MacBook install **IB Gateway** (or TWS) from IBKR. Log into Gateway
   yourself. Enable API:
   - Gateway paper: `127.0.0.1:4002`
   - Gateway live: `127.0.0.1:4001`
   - Check “Allow connections from localhost”
7. Put the account id in the Mac environment, never in git:

```bash
export IBKR_ACCOUNT="Uxxxxxxx"          # or DUxxxxxxx for paper
export IBKR_TRANSMIT=0                   # preview; set to 1 when you want real tickets
export OLLAMA_FLEET="http://127.0.0.1:11434"
export HIVE_BUS_PATH="$HOME/hive-bus"
export FUND_INFERENCE_PROVIDER=ollama
```

## 3. Where to deposit seed capital

**Only here:** IBKR Client Portal → **Transfer & Pay** → **Transfer Funds** →
deposit **AUD** by **EFT or BPAY**.

IBA does not take cash or cheques. The BSB, account number, and payment
reference are generated **after** you create a deposit notification in the
portal. Use an Australian bank account **in your own name**. Third-party
deposits are rejected.

Recommended first live seed: **AUD 5,000**. That fits the code cap
(`live_micro_max_notional` default AUD 5,000, hard ceiling AUD 10,000).

What that seed can actually do:

- ASX cash equity in `VAS` / `BHP` in small size
- One US **covered call** on a cheap name (e.g. 100 shares of `F` or `INTC`) — about AUD 1.5–4k of stock
- **Long calls** with premium capped at AUD 250
- **Shorts** capped at AUD 2,000 notional

Do **not** deposit into this GitHub repo, a cloud agent, a crypto wallet, or a
third-party “fund.” If you later want other people’s money, that is an AFSL /
ASIC registered MIS problem and out of scope.

## 4. Local inference on the M5 (alongside HIVE)

```bash
brew install ollama
ollama pull qwen2.5:14b
# or a smaller 7B if this Mac also runs HIVE
export OLLAMA_FLEET="http://127.0.0.1:11434"
```

Do not set `OPENROUTER_API_KEY` on the fund process. The graph refuses
OpenRouter / OpenAI / Anthropic / Groq as the trading-path provider.

## 5. HIVE cross-pollination

On the same Mac:

```text
~/hive-bus/handshake.json
~/hive-bus/inbound/     # HIVE writes hypotheses / features
~/hive-bus/outbound/    # this fund writes fills, NAV AUD, critic notes
```

```bash
export HIVE_BUS_PATH="$HOME/hive-bus"
```

If HIVE is a private git repo, grant this GitHub user read access (or clone it
next to `ai-hedge-fund` on the Mac). The agent does not need your IBKR login
to share learning with HIVE.

## 6. Arm live AUD

Copy and edit:

```bash
cp memory/LIVE_APPROVAL.example.md memory/LIVE_APPROVAL.md
```

The file must contain `I accept total loss` and `AUD` or `notional`. Then:

```bash
# IB Gateway logged in, paper first
poetry run python -m src.factory.system --mode ibkr_paper --neutral --offline --no-follow-research-tick

# Live cash — preview (IBKR_TRANSMIT=0)
poetry run python -m src.factory.system --mode ibkr_live --neutral --offline --no-follow-research-tick

# Live cash — actually send tickets
export IBKR_TRANSMIT=1
poetry run python -m src.factory.system --mode ibkr_live --neutral --offline --no-follow-research-tick
```

Daily / weekly kills are −2% / −5% NAV. Naked short calls are rejected in code.

## 7. launchd on the Mac (Sydney)

See `ops/macos/au.intrepid.microfund.plist`. ASX cash around 16:10 Australia/Sydney;
US options after 07:00 Australia/Sydney the next morning (US close).

## 8. Tax / compliance (you, not the agent)

- CGT on Australian and foreign shares
- W-8BEN for US withholding
- This software does not file BAS or tax returns
- Do not advertise this as a hedge fund to the public
