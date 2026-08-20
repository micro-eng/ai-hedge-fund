"""Playbook researcher: when the critic is not blocking a stage, it hunts other paths.

Sources, in order:
1. Seed library of canonical papers and practitioner notes (always available).
2. arXiv API.
3. Hugging Face papers search API.
4. Semantic Scholar graph API.

Network failures are not a pass. They just mean the seed library still applies.
Nothing here is investment advice; it is a reading list the critic will throw at you.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

SEED_PLAYBOOK: list[dict] = [
    {
        "title": "The Deflated Sharpe Ratio: Correcting for Selection Bias, Backtest Overfitting and Non-Normality",
        "authors": "Bailey, López de Prado",
        "year": 2014,
        "url": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551",
        "source": "seed",
        "kind": "paper",
        "use": "Replace raw Sharpe with DSR. Count trials. If DSR <= 0, the backtest is a souvenir.",
        "queries": ["S4", "sharpe", "overfit"],
    },
    {
        "title": "...and the Cross-Section of Expected Returns",
        "authors": "Harvey, Liu, Zhu",
        "year": 2016,
        "url": "https://doi.org/10.1093/rfs/hhv059",
        "source": "seed",
        "kind": "paper",
        "use": "Haircut discoveries for multiple testing. t>3, not t>2.",
        "queries": ["S4", "S5", "multiple testing"],
    },
    {
        "title": "The Probability of Backtest Overfitting",
        "authors": "Bailey, Borwein, López de Prado, Zhu",
        "year": 2015,
        "url": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2326253",
        "source": "seed",
        "kind": "paper",
        "use": "If you selected the best window, you owe a CSCV/PBO number.",
        "queries": ["S5", "overfit"],
    },
    {
        "title": "Advances in Financial Machine Learning (combinatorial purged CV, embargo)",
        "authors": "López de Prado",
        "year": 2018,
        "url": "https://www.wiley.com/en-us/Advances+in+Financial+Machine+Learning-p-9781119482086",
        "source": "seed",
        "kind": "book",
        "use": "Purge and embargo. Walk-forward without leakage. Do not use K-fold on prices.",
        "queries": ["S5", "S1"],
    },
    {
        "title": "The Virtue of Complexity in Return Prediction",
        "authors": "Kelly, Malamud, Zhou",
        "year": 2024,
        "url": "https://doi.org/10.1111/jofi.13316",
        "source": "seed",
        "kind": "paper",
        "use": "If you insist on ML, complexity is not automatically overfitting — but you still need true OOS.",
        "queries": ["S2", "S5", "ml"],
    },
    {
        "title": "Empirical Asset Pricing via Machine Learning",
        "authors": "Gu, Kelly, Xiu",
        "year": 2020,
        "url": "https://doi.org/10.1093/rfs/hhaa009",
        "source": "seed",
        "kind": "paper",
        "use": "Compare any LLM persona soup to a boring ML factor model. If you cannot beat this, stop.",
        "queries": ["S2", "S4"],
    },
    {
        "title": "Can ChatGPT Forecast Stock Price Movements? Return Predictability and Large Language Models",
        "authors": "Lopez-Lira, Tang",
        "year": 2023,
        "url": "https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4412788",
        "source": "seed",
        "kind": "paper",
        "use": "Headline-level LLM signals decay. Assume your persona agents are a worse version of this.",
        "queries": ["S2", "llm", "sentiment"],
    },
    {
        "title": "Financial Modeling Using GPT Models",
        "authors": "various; treat as a warning label",
        "year": 2024,
        "url": "https://arxiv.org/abs/2303.17564",
        "source": "seed",
        "kind": "paper",
        "use": "BloombergGPT et al. are language tools. They are not a P&L.",
        "queries": ["S2", "llm"],
    },
    {
        "title": "Transaction Costs of Factor Investing",
        "authors": "AQR / practitioner literature",
        "year": 2019,
        "url": "https://www.aqr.com/Insights/Research",
        "source": "seed",
        "kind": "blog",
        "use": "Factor nets after cost are a fraction of gross. Stress costs before celebrating S4.",
        "queries": ["S4", "S8", "costs"],
    },
    {
        "title": "Almgren–Chriss optimal execution",
        "authors": "Almgren, Chriss",
        "year": 2000,
        "url": "https://doi.org/10.21314/JOR.2001.041",
        "source": "seed",
        "kind": "paper",
        "use": "Linear bps slippage is a toy. Impact grows with size. S8 depends on this.",
        "queries": ["S7", "S8", "impact"],
    },
    {
        "title": "PIT vs PIT-pretend: why vendor as-of dates lie",
        "authors": "Point-in-time data vendors (review, don't trust marketing)",
        "year": 2020,
        "url": "https://www.nber.org/papers/w23432",
        "source": "seed",
        "kind": "paper",
        "use": "If you cannot buy true PIT, drop the feature. NBER/CRSP discussions of look-ahead remain the standard.",
        "queries": ["S1"],
    },
    {
        "title": "Your Capacity for Suffering Determines Your Returns (capacity and implementation shortfall)",
        "authors": "practitioner blogs, AQR Implementation Shortfall notes",
        "year": 2018,
        "url": "https://www.aqr.com/Insights/Research",
        "source": "seed",
        "kind": "blog",
        "use": "Paper trading that ignores shortfall is a video game.",
        "queries": ["S6", "S8"],
    },
]


def _match_seed(stage_id: str, halt_reason: str) -> list[dict]:
    blob = f"{stage_id} {halt_reason}".lower()
    hits = []
    for item in SEED_PLAYBOOK:
        if any(token.lower() in blob or token.lower() in " ".join(item.get("queries", [])).lower() for token in [stage_id, *item.get("queries", [])]):
            hits.append(dict(item))
    if not hits:
        hits = [dict(item) for item in SEED_PLAYBOOK[:4]]
    return hits


def _get(url: str, timeout: float = 8.0) -> bytes | None:
    request = urllib.request.Request(url, headers={"User-Agent": "ai-hedge-fund-alpha-factory/critic"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def search_arxiv(query: str, limit: int = 3) -> list[dict]:
    params = urllib.parse.urlencode(
        {"search_query": f"all:{query}", "start": 0, "max_results": limit, "sortBy": "relevance", "sortOrder": "descending"}
    )
    raw = _get(f"https://export.arxiv.org/api/query?{params}")
    if not raw:
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []
    items = []
    for entry in root.findall("a:entry", ns)[:limit]:
        title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip().replace("\n", " ")
        link = ""
        for node in entry.findall("a:id", ns):
            link = (node.text or "").strip()
        summary = (entry.findtext("a:summary", default="", namespaces=ns) or "").strip().replace("\n", " ")
        items.append(
            {
                "title": re.sub(r"\s+", " ", title),
                "authors": "arXiv",
                "url": link,
                "source": "arxiv",
                "kind": "paper",
                "use": summary[:280],
                "queries": [query],
            }
        )
    return items


def search_hf_papers(query: str, limit: int = 3) -> list[dict]:
    params = urllib.parse.urlencode({"q": query})
    raw = _get(f"https://huggingface.co/api/papers/search?{params}")
    if not raw:
        return []
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    rows = payload if isinstance(payload, list) else payload.get("papers") or payload.get("results") or []
    items = []
    for row in rows[:limit]:
        if not isinstance(row, dict):
            continue
        paper = row.get("paper") if isinstance(row.get("paper"), dict) else row
        title = paper.get("title") or row.get("title") or ""
        arxiv_id = paper.get("id") or paper.get("arxiv_id") or row.get("id") or ""
        url = f"https://huggingface.co/papers/{arxiv_id}" if arxiv_id else paper.get("url") or ""
        items.append(
            {
                "title": title,
                "authors": "huggingface-papers",
                "url": url,
                "source": "huggingface",
                "kind": "paper",
                "use": (paper.get("summary") or row.get("summary") or "")[:280],
                "queries": [query],
            }
        )
    return items


def search_semantic_scholar(query: str, limit: int = 3) -> list[dict]:
    params = urllib.parse.urlencode({"query": query, "limit": limit, "fields": "title,url,year,abstract,externalIds"})
    raw = _get(f"https://api.semanticscholar.org/graph/v1/paper/search?{params}")
    if not raw:
        return []
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return []
    items = []
    for row in payload.get("data") or []:
        items.append(
            {
                "title": row.get("title") or "",
                "authors": "semantic-scholar",
                "url": row.get("url") or "",
                "source": "semantic_scholar",
                "kind": "paper",
                "use": (row.get("abstract") or "")[:280],
                "year": row.get("year"),
                "queries": [query],
            }
        )
    return items


QUERY_FOR_STAGE = {
    "S0": "algorithmic trading capacity constraints retail",
    "S1": "point in time survivorship bias financial data",
    "S2": "large language models stock return predictability",
    "S3": "portfolio construction turnover transaction costs",
    "S4": "deflated Sharpe ratio backtest overfitting",
    "S5": "walk forward combinatorial purged cross validation finance",
    "S6": "paper trading implementation shortfall",
    "S7": "live trading kill switches risk limits",
    "S8": "Almgren Chriss market impact capacity",
    "S9": "quantitative strategy decay monitoring",
}


def harvest_playbook(
    *,
    stage_id: str,
    halt_reason: str,
    online: bool,
    limit: int = 4,
) -> dict:
    """Expand the playbook. Online harvest is best-effort; seed always ships."""
    entries = _match_seed(stage_id, halt_reason)
    errors: list[str] = []
    if online:
        query = QUERY_FOR_STAGE.get(stage_id) or "backtest overfitting transaction costs"
        for searcher, label in (
            (search_arxiv, "arxiv"),
            (search_hf_papers, "huggingface"),
            (search_semantic_scholar, "semantic_scholar"),
        ):
            try:
                found = searcher(query, limit=2)
                entries.extend(found)
                if not found:
                    errors.append(f"{label}: no hits")
            except Exception as exc:  # noqa: BLE001 - research must never crash the factory
                errors.append(f"{label}: {exc}")
    # De-duplicate by URL then title.
    unique: list[dict] = []
    seen: set[str] = set()
    for item in entries:
        key = (item.get("url") or item.get("title") or "").strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= limit + 6:
            break
    return {
        "mode": "research",
        "query": QUERY_FOR_STAGE.get(stage_id, ""),
        "entries": unique,
        "errors": errors,
        "online": online,
        "stage_id": stage_id,
    }


def persist_playbook(entries: list[dict], path: str) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as handle:
        for item in entries:
            handle.write(json.dumps(item, default=str) + "\n")
