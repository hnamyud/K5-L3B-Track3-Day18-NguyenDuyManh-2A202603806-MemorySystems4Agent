from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import unicodedata

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from benchmark import recall_points
from config import load_config
from memory_store import CompactMemoryManager, UserProfileStore


def make_config(tmp_path: Path):
    """Build an isolated offline LabConfig backed by tmp_path."""

    base = load_config(Path(__file__).resolve().parents[3])
    return replace(
        base,
        state_dir=tmp_path / "state",
        compact_threshold_tokens=120,
        compact_keep_messages=2,
        live_mode=False,
    )


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    """Verify `User.md` can be created, updated, edited once, and isolated per user."""

    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("sv_01") == ""
    assert store.file_size("sv_01") == 0

    written_path = store.write_text("sv_01", "# Profile\n- Nơi ở: Quy Nhơn\n- Ghi chú: Quy Nhơn rất đẹp\n")
    assert written_path == store.path_for("sv_01")
    assert written_path.exists()
    assert store.file_size("sv_01") > 0

    assert store.edit_text("sv_01", "Quy Nhơn", "Đà Lạt") is True
    updated = store.read_text("sv_01")
    assert "- Nơi ở: Đà Lạt" in updated
    assert "Quy Nhơn rất đẹp" in updated  # only first occurrence replaced
    assert store.edit_text("sv_01", "chuỗi không có", "X") is False

    # User isolation
    store.write_text("sv_02", "# Profile\n- Nơi ở: Hải Phòng\n")
    assert "Hải Phòng" not in store.read_text("sv_01")
    assert "Đà Lạt" not in store.read_text("sv_02")


def test_compact_trigger(tmp_path: Path) -> None:
    """Verify long threads trigger compaction while preserving recent messages and early facts."""

    manager = CompactMemoryManager(threshold_tokens=80, keep_messages=2)
    manager.append("t1", "user", "Mình tên là Trần Minh Huy.")
    for idx in range(10):
        manager.append("t1", "user", f"Bối cảnh hệ thống phân tán và ghi chú nhật ký chi tiết phần {idx}. " * 6)
    manager.append("t1", "user", "Tin nhắn gần nhất số 1")
    manager.append("t1", "user", "Tin nhắn gần nhất số 2")

    ctx = manager.context("t1")
    assert manager.compaction_count("t1") >= 2
    assert ctx["compactions"] == manager.compaction_count("t1")
    assert isinstance(ctx["summary"], str) and ctx["summary"].strip()
    assert "trần minh huy" in ctx["summary"].casefold()
    assert ctx["messages"] == [
        {"role": "user", "content": "Tin nhắn gần nhất số 1"},
        {"role": "user", "content": "Tin nhắn gần nhất số 2"},
    ]
    assert manager.compaction_count("t2") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    """Verify Advanced recalls across new threads and restarted instances while Baseline forgets."""

    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    advanced = AdvancedAgent(cfg, force_offline=True)

    intro = "Mình tên là Lê Thảo Vy. Hiện tại mình đang sống ở Cần Thơ và làm data engineer."
    baseline.reply("vy", "thread-learn", intro)
    advanced.reply("vy", "thread-learn", intro)

    # Same thread: Baseline still remembers
    base_same = baseline.reply("vy", "thread-learn", "Mình tên gì và ở đâu?")["response"].casefold()
    assert "lê thảo vy" in base_same and "cần thơ" in base_same

    # Fresh thread: Baseline forgets
    base_fresh = baseline.reply("vy", "thread-new", "Mình tên gì và ở đâu?")["response"].casefold()
    assert "lê thảo vy" not in base_fresh and "cần thơ" not in base_fresh
    assert baseline.memory_file_size("vy") == 0

    # Restarted Advanced instance + fresh thread: recalls persisted User.md
    restarted_advanced = AdvancedAgent(cfg, force_offline=True)
    adv_fresh = restarted_advanced.reply("vy", "thread-new", "Mình tên gì, ở đâu và làm nghề gì?")["response"].casefold()
    assert "lê thảo vy" in adv_fresh
    assert "cần thơ" in adv_fresh
    assert "data engineer" in adv_fresh
    assert restarted_advanced.memory_file_size("vy") > 0


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    """Compare prompt token load of Baseline vs Advanced on a long thread."""

    cfg = make_config(tmp_path)
    baseline = BaselineAgent(cfg, force_offline=True)
    advanced = AdvancedAgent(cfg, force_offline=True)

    for idx in range(24):
        msg = f"Lượt hội thoại dài số {idx}: phân tích kiến trúc bộ nhớ và chi phí prompt cho AI agent. " * 6
        baseline.reply("long_user", "long-thread", msg)
        advanced.reply("long_user", "long-thread", msg)

    assert baseline.compaction_count("long-thread") == 0
    assert advanced.compaction_count("long-thread") > 0
    assert 0 < advanced.prompt_token_usage("long-thread") < baseline.prompt_token_usage("long-thread")


def test_off_dataset_correction_and_noise_isolation(tmp_path: Path) -> None:
    """Off-dataset case: verify correction overwrites old facts, ignores noise/questions, and isolates users."""

    cfg = make_config(tmp_path)
    agent = AdvancedAgent(cfg, force_offline=True)

    agent.reply("user_x", "t1", "Mình tên là Trần Minh Huy. Mình sống ở Cần Thơ và làm data analyst.")
    agent.reply("user_x", "t1", "À, mình đính chính: giờ mình đang ở Đà Lạt chứ không còn ở Cần Thơ nữa.")
    agent.reply("user_x", "t1", "Mình không còn làm data analyst nữa, giờ chuyển sang data engineer.")
    agent.reply("user_x", "t1", "Singapore chỉ là nơi đi họp, mình không sống ở đó.")
    agent.reply("user_x", "t1", "Scrum master chỉ là câu đùa, nghề của mình vẫn là data engineer.")
    agent.reply("user_x", "t2", "Mình có sống ở Cần Thơ không?")

    agent.reply("user_y", "t1", "Mình tên là Phạm Gia Bảo. Mình sống ở Quy Nhơn.")

    ans_x = agent.reply("user_x", "t-fresh", "Hiện tại mình tên gì, ở đâu và làm nghề gì?")["response"].casefold()
    assert "trần minh huy" in ans_x
    assert "đà lạt" in ans_x
    assert "data engineer" in ans_x
    assert "cần thơ" not in ans_x
    assert "singapore" not in ans_x
    assert "data analyst" not in ans_x
    assert "scrum master" not in ans_x
    assert "phạm gia bảo" not in ans_x and "quy nhơn" not in ans_x


def test_path_traversal_rejected_and_unicode_nfd_recall(tmp_path: Path) -> None:
    """Verify path traversal protection and NFD/NFC Unicode normalization in recall scoring."""

    store = UserProfileStore(tmp_path / "profiles")
    for bad_id in ("../escape", "..\\escape", "C:/Windows/win.ini", "   "):
        with pytest.raises(ValueError):
            store.path_for(bad_id)

    nfd_answer = unicodedata.normalize("NFD", "Nơi ở hiện tại: Đà Lạt; Nghề nghiệp: Data Engineer.")
    assert recall_points(nfd_answer, ["Đà Lạt", "data engineer"]) == 1.0
    assert recall_points(nfd_answer, ["Đà Lạt", "Hà Nội"]) == 0.5
    assert recall_points(nfd_answer, []) == 0.0
