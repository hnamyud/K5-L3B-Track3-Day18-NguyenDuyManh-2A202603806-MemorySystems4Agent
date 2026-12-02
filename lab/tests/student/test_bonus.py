from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from agent_advanced import AdvancedAgent
from config import load_config
from memory_store import extract_profile_updates_with_confidence


def _make_bonus_config(tmp_path: Path, confidence_threshold: float):
    base = load_config(Path(__file__).resolve().parents[3])
    return replace(
        base,
        state_dir=tmp_path / f"state_{str(confidence_threshold).replace('.', '_')}",
        compact_threshold_tokens=200,
        compact_keep_messages=2,
        confidence_threshold=confidence_threshold,
        live_mode=False,
    )


def test_bonus_b1_confidence_threshold_before_after(tmp_path: Path) -> None:
    """B1: compare threshold=0.0 (before) vs threshold=0.7 (after) on high/low confidence inputs."""

    certain_msg = "Mình tên là Bảo Ngọc. Hiện tại mình đang sống ở Huế và làm backend engineer."
    uncertain_loc = "Có lẽ mình sẽ chuyển sang sống ở Nha Trang."
    uncertain_job = "Mình đang tính chuyển sang làm product manager."
    certain_correction = "Mình đính chính: giờ mình chuyển sang sống ở Đà Lạt."

    # Verify confidence scoring separates certain vs speculative statements
    high_scored = extract_profile_updates_with_confidence(certain_msg)
    low_scored = extract_profile_updates_with_confidence(uncertain_loc)
    assert high_scored["location"][1] >= 0.9
    assert low_scored["location"][1] < 0.7

    # BEFORE: confidence_threshold = 0.0 accepts speculative statements and pollutes User.md
    before_agent = AdvancedAgent(_make_bonus_config(tmp_path, 0.0), force_offline=True)
    before_agent.reply("u_b1", "t1", certain_msg)
    before_agent.reply("u_b1", "t1", uncertain_loc)
    before_agent.reply("u_b1", "t1", uncertain_job)
    before_answer = before_agent.reply("u_b1", "t-recall", "Hiện tại mình ở đâu và làm nghề gì?")["response"].casefold()
    assert "nha trang" in before_answer and "product manager" in before_answer

    # AFTER: confidence_threshold = 0.7 filters speculative updates, keeps true facts
    after_agent = AdvancedAgent(_make_bonus_config(tmp_path, 0.7), force_offline=True)
    after_agent.reply("u_b1", "t1", certain_msg)
    r_loc = after_agent.reply("u_b1", "t1", uncertain_loc)
    r_job = after_agent.reply("u_b1", "t1", uncertain_job)
    assert "location" in r_loc["filtered_low_confidence"]
    assert "profession" in r_job["filtered_low_confidence"]

    after_answer = after_agent.reply("u_b1", "t-recall", "Hiện tại mình ở đâu và làm nghề gì?")["response"].casefold()
    assert "huế" in after_answer and "backend engineer" in after_answer
    assert "nha trang" not in after_answer and "product manager" not in after_answer

    # High-confidence explicit correction still updates User.md cleanly
    after_agent.reply("u_b1", "t2", certain_correction)
    updated_answer = after_agent.reply("u_b1", "t-recall-2", "Hiện tại mình ở đâu?")["response"].casefold()
    assert "đà lạt" in updated_answer and "huế" not in updated_answer


def test_bonus_b2_controlled_memory_decay_recency_and_protection(tmp_path: Path) -> None:
    """B2: deterministic step-based decay prunes stale facts, preserves refreshed/protected facts, and shows forgetting risk."""

    cfg = _make_bonus_config(tmp_path, 0.7)
    agent = AdvancedAgent(cfg, force_offline=True)
    agent.decay_controller.half_life_steps = 10.0
    agent.decay_controller.min_weight = 0.25

    # Step 1: learn name, location, favorite_drink
    agent.reply("u1", "t1", "Mình tên là Bảo Ngọc. Mình đang sống ở Huế. Đồ uống yêu thích là cà phê sữa đá.")
    size_before = agent.memory_file_size("u1")

    # Step 12: refresh location only (hits=2, last_seen=12)
    agent._user_steps["u1"] = 11
    agent.reply("u1", "t2", "Mình vẫn đang sống ở Huế.")

    # Check deterministic weights at step 25
    assert agent.decay_controller.weight("u1", "favorite_drink", 25) < 0.25
    assert agent.decay_controller.weight("u1", "location", 25) >= 0.25

    # Controlled decay with protected_fields={"name"}
    pruned = agent.apply_memory_decay("u1", current_step=25, protected_fields={"name"})
    assert pruned == ["favorite_drink"]
    assert agent.memory_file_size("u1") < size_before

    ans = agent.reply("u1", "t-recall", "Mình tên gì, ở đâu và đồ uống yêu thích là gì?")["response"].casefold()
    assert "bảo ngọc" in ans and "huế" in ans
    assert "cà phê sữa đá" not in ans

    # Unprotected decay risk: without protected_fields, even a still-valid core fact like `name` is forgotten
    agent.reply("u2", "t1", "Mình tên là Minh Khôi.")
    pruned_u2 = agent.apply_memory_decay("u2", current_step=25, protected_fields=None)
    assert "name" in pruned_u2
    ans_u2 = agent.reply("u2", "t-recall", "Mình tên gì?")["response"].casefold()
    assert "minh khôi" not in ans_u2
