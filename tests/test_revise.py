"""Critic feedback must be injectable back into evidence."""

from src.factory.critic import critique_stage
from src.factory.config import FactoryConfig
from src.factory.revise import merge_feedback_into_evidence


def test_merge_feedback_adds_unresolved_alternatives():
    review = critique_stage(
        stage_id="S4",
        stage_result={"status": "blocked"},
        config=FactoryConfig(),
        evidence={},
    )
    merged, open_items = merge_feedback_into_evidence({}, review)
    assert len(merged["alternatives"]) >= 3
    assert all(item.get("source") == "critic" for item in merged["alternatives"])
    assert open_items
    assert merged["open_critic_items"] == open_items
