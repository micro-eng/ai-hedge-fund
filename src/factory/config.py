"""Charter, stage catalog, and kill-gate thresholds for the Alpha Factory."""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class GateStatus(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    BLOCKED = "blocked"
    KILL = "kill"


class CostModel(BaseModel):
    """Conservative round-trip friction. Tune down only with broker evidence."""

    half_spread_bps: float = 5.0
    slippage_bps: float = 5.0
    commission_per_share: float = 0.005
    min_commission: float = 1.0
    borrow_fee_bps_per_day: float = 5.0  # applied to short notional


class GateThresholds(BaseModel):
    """Minimum evidence required to leave a stage. These are not promises of profit."""

    min_trading_days: int = 252
    min_out_of_sample_days: int = 126
    min_paper_days: int = 90
    min_live_micro_days: int = 90
    max_position_weight: float = 0.20
    max_gross_exposure: float = 1.20
    max_names: int = 20
    min_excess_return_vs_benchmark: float = 0.0  # after costs, annualized
    min_sharpe_after_costs: float = 0.5
    min_deflated_sharpe: float = 0.0
    max_drawdown_pct: float = 25.0
    max_daily_loss_pct: float = 2.0
    max_weekly_loss_pct: float = 5.0
    walk_forward_pass_ratio: float = 0.60
    live_micro_max_notional: float = 5_000.0
    shorts_enabled: bool = False
    min_alternatives: int = 3
    max_option_premium_aud: float = 250.0
    max_short_notional_aud: float = 2_000.0
    covered_calls_enabled: bool = True
    long_calls_enabled: bool = True


class StageSpec(BaseModel):
    stage_id: str
    name: str
    purpose: str
    kill_if: str
    next_stage: str | None = None


FACTORY_CHARTER = {
    "title": "AUD Micro Fund Charter",
    "live_trading_default": False,
    "jurisdiction": "Australia",
    "legal_entity_venue": "Interactive Brokers Australia Pty Ltd (AFSL 453554)",
    "base_currency": "AUD",
    "inference": "Local Ollama/MLX on M5 MacBooks. No OpenRouter on the fund path.",
    "premise": (
        "This is a proprietary Australian book. It exists to earn real AUD after costs, "
        "inside Australian law, at IBKR Australia, on local hardware shared with project HIVE. "
        "It is not a registered managed fund and must not take other people's money. "
        "LLMs never size orders. Covered calls, long calls, and shorts are defined-risk only."
    ),
    "non_goals": [
        "Guaranteed profit or 'set and forget' automation",
        "Using celebrity-investor prompts as an edge",
        "Metered OpenRouter / cloud LLM calls on the trading path",
        "A registered MIS or AFSL fund for external investors",
        "Naked short calls or unbounded shorts",
        "A single causal story for any S4+ PASS",
    ],
    "benchmark": "STW",
    "decision_authority": "Rules engine proposes; critic red-teams; IBKR Gateway on the M5 executes; human signs live cash",
    "critic": (
        "A harsh red-team node reviews every stage, injects feedback back through REVISE, "
        "and when idle researches papers. HIVE may write hypotheses onto the bus; this fund "
        "writes fills and PnL. Neither side places the other's orders."
    ),
}


STAGE_SPECS: list[StageSpec] = [
    StageSpec(
        stage_id="S0",
        name="Charter and constraints",
        purpose="Freeze the AUD proprietary charter: IBKR AU, local inference, HIVE bus, no external clients.",
        kill_if="Research tick requests live capital, LLM sizing, or a cloud LLM provider.",
        next_stage="S1",
    ),
    StageSpec(
        stage_id="S1",
        name="Point-in-time data",
        purpose="Every feature, price, filing, and headline is dated as-of the decision timestamp. No restatement leak, no future news.",
        kill_if="Any feature can see information published after the decision time.",
        next_stage="S2",
    ),
    StageSpec(
        stage_id="S2",
        name="Signal hygiene",
        purpose="Convert persona agents into auditable features. LLMs explain; they do not size positions.",
        kill_if="Orders are generated directly from a free-form LLM without a deterministic mapping.",
        next_stage="S3",
    ),
    StageSpec(
        stage_id="S3",
        name="Portfolio construction",
        purpose="Map cleaned signals to orders with cash, position, exposure, and turnover caps.",
        kill_if="Position weight, gross exposure, or name count can exceed hard limits.",
        next_stage="S4",
    ),
    StageSpec(
        stage_id="S4",
        name="Realistic simulation",
        purpose="Backtest with next-bar fills, spreads, commissions, and a benchmark overlay.",
        kill_if="After costs the book does not beat cash and does not beat the benchmark on a risk-adjusted basis.",
        next_stage="S5",
    ),
    StageSpec(
        stage_id="S5",
        name="Walk-forward validation",
        purpose="Rolling train/test folds. Majority of out-of-sample folds must clear S4 gates.",
        kill_if="Edge exists only in-sample or in one lucky window.",
        next_stage="S6",
    ),
    StageSpec(
        stage_id="S6",
        name="Paper trading",
        purpose="Run the frozen policy against live data for 90+ sessions with a fill ledger.",
        kill_if="Paper results diverge materially from the last walk-forward fold.",
        next_stage="S7",
    ),
    StageSpec(
        stage_id="S7",
        name="Live micro capital",
        purpose="IBKR Australia live AUD book, hard notional cap, daily/weekly kills, human LIVE_APPROVAL.md.",
        kill_if="Any daily loss beyond 2%, weekly beyond 5%, missing approval, or transmit without Gateway on the M5.",
        next_stage="S8",
    ),
    StageSpec(
        stage_id="S8",
        name="Capacity and scale",
        purpose="Increase size only if live micro survives 90 days and capacity analysis still shows room.",
        kill_if="Slippage rises with size or live Sharpe collapses.",
        next_stage="S9",
    ),
    StageSpec(
        stage_id="S9",
        name="Monitor and recycle",
        purpose="Continuous drift, cost, and exposure monitoring. Failed monitors recycle to S2 or kill the book.",
        kill_if="Unexplained drift, data outage, or gate breach with no human response.",
        next_stage=None,
    ),
]


class FactoryConfig(BaseModel):
    tickers: list[str] = Field(default_factory=lambda: ["VAS", "BHP", "F", "INTC"])
    benchmark: str = "STW"
    initial_capital: float = 5_000.0
    currency: str = "AUD"
    venue: str = "IBKR_AU"
    live_trading: bool = False
    accept_loss: bool = False
    shorts_enabled: bool = False
    portfolio_mode: Literal["rules", "llm"] = "rules"
    fill_model: Literal["same_bar_close", "next_open"] = "next_open"
    inference_provider: str = "ollama"
    hive_bus_path: str = "data/hive"
    cost_model: CostModel = Field(default_factory=CostModel)
    gates: GateThresholds = Field(default_factory=GateThresholds)
    evidence_path: str | None = None
    paper_ledger_path: str = "data/factory/paper_ledger.jsonl"
    playbook_path: str = "data/factory/playbook.jsonl"
    broker_state_path: str = "data/factory/paper_broker.json"
    heartbeat_path: str = "memory/heartbeat.json"
    research_online: bool = False
    memory_dir: str = "memory"
    persist_memory: bool = False
    max_cycles_per_tick: int = 1
    max_stage_retries: int = 1
    require_heartbeat: bool = True
    follow_research_tick: bool = False


DEFAULT_CONFIG = FactoryConfig()
