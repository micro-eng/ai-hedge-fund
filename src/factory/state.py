"""Shared state for the Alpha Factory graph."""

from typing import Annotated, Any, TypedDict

from src.factory.config import FactoryConfig, GateStatus


def merge_dicts(left: dict, right: dict) -> dict:
    return {**left, **right}


def merge_lists(left: list, right: list) -> list:
    return list(left or []) + list(right or [])


class StageResult(TypedDict, total=False):
    stage_id: str
    name: str
    status: str
    findings: list[str]
    required_actions: list[str]
    metrics: dict[str, Any]


class FactoryState(TypedDict, total=False):
    config: FactoryConfig
    current_stage: str
    halted: bool
    halt_reason: str
    stage_results: Annotated[dict[str, StageResult], merge_dicts]
    evidence: dict[str, Any]
    report: dict[str, Any]
    critic_reviews: Annotated[list, merge_lists]
    playbook: list
    critic_verdict: str
    open_feedback: list
    stage_retries: dict
    pending_next: str
    retry_stage: bool
    cycles_this_tick: int
    ralph_status: str
    spawn: int
    # Unified system graph (Fable): one graph, mode-routed, IBKR stays a locked node.
    mode: str
    session_date: str
    session_result: dict[str, Any]
    session_work: dict[str, Any]
    heartbeat: dict[str, Any]
    trade_allowed: bool
    paper_sessions: int
    paper_nav: float
    benchmark_nav: float
    live_gate: dict[str, Any]
    probe_result: dict[str, Any]
    tick_budget: int
    follow_research_tick: bool
    price_fn: Any
    signal_fn: Any
    fleet_probe: Any
    fleet_hosts: list
    ibkr_client: Any
    ibkr_transmit: bool | None
    option_quotes: dict


def result(
    stage_id: str,
    name: str,
    status: GateStatus | str,
    findings: list[str],
    required_actions: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
) -> StageResult:
    status_value = status.value if isinstance(status, GateStatus) else status
    return {
        "stage_id": stage_id,
        "name": name,
        "status": status_value,
        "findings": findings,
        "required_actions": required_actions or [],
        "metrics": metrics or {},
    }
