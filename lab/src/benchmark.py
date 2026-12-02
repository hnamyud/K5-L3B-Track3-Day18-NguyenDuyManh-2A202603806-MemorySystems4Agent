from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path
import tempfile
from typing import Any
import unicodedata

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").casefold()


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Read JSON conversations from disk."""

    with Path(path).open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected a list of conversations in {path}")
    return data


def recall_points(answer: str, expected: list[str]) -> float:
    """Return 1.0 if all expected facts appear, 0.5 if partial, 0.0 if none or empty expected."""

    expected_clean = [_norm(item).strip() for item in (expected or []) if _norm(item).strip()]
    if not expected_clean:
        return 0.0

    answer_norm = _norm(answer)
    hits = sum(1 for item in expected_clean if item in answer_norm)
    if hits == len(expected_clean):
        return 1.0
    if hits > 0:
        return 0.5
    return 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Deterministic offline heuristic quality score in [0.0, 5.0].

    Formula:
    - Empty answer -> 0.0
    - Fact coverage: 3.5 * recall_points(answer, expected)        (0.0 .. 3.5)
    - Conciseness/length: 1.0 if 12 <= len(answer) <= 350 else 0.5 (0.5 .. 1.0)
    - Sentence completion: 0.5 if ending with . ! ? else 0.25      (0.25 .. 0.5)
    """

    stripped = (answer or "").strip()
    if not stripped:
        return 0.0

    recall = recall_points(stripped, expected)
    coverage_score = 3.5 * recall
    length_score = 1.0 if 12 <= len(stripped) <= 350 else 0.5
    punctuation_score = 0.5 if stripped.endswith((".", "!", "?")) else 0.25
    total = min(5.0, max(0.0, coverage_score + length_score + punctuation_score))
    return round(total, 2)


def run_agent_benchmark(
    agent_name: str,
    agent,
    conversations: list[dict[str, Any]],
    config,
) -> BenchmarkRow:
    """Evaluate one agent over a list of conversations under the unified benchmark protocol."""

    user_ids = sorted({str(conv["user_id"]) for conv in conversations})
    initial_memory_bytes = sum(agent.memory_file_size(uid) for uid in user_ids)

    used_threads: list[str] = []
    seen_threads: set[str] = set()
    recall_scores: list[float] = []
    quality_scores: list[float] = []

    def _track_thread(thread_id: str) -> None:
        if thread_id not in seen_threads:
            seen_threads.add(thread_id)
            used_threads.append(thread_id)

    for conv_idx, conv in enumerate(conversations):
        conv_id = str(conv.get("id", f"conv-{conv_idx + 1}"))
        user_id = str(conv["user_id"])
        train_thread = f"{conv_id}-train-{conv_idx}"
        _track_thread(train_thread)

        for turn in conv.get("turns", []):
            agent.reply(user_id, train_thread, str(turn))

        for q_idx, item in enumerate(conv.get("recall_questions", [])):
            recall_thread = f"{conv_id}-recall-{conv_idx}-{q_idx}"
            _track_thread(recall_thread)
            result = agent.reply(user_id, recall_thread, str(item["question"]))
            answer = str(result.get("response", ""))
            expected = [str(x) for x in item.get("expected_contains", [])]
            recall_scores.append(recall_points(answer, expected))
            quality_scores.append(heuristic_quality(answer, expected))

    agent_tokens_only = sum(agent.token_usage(tid) for tid in used_threads)
    prompt_tokens_processed = sum(agent.prompt_token_usage(tid) for tid in used_threads)
    compactions = sum(agent.compaction_count(tid) for tid in used_threads)
    final_memory_bytes = sum(agent.memory_file_size(uid) for uid in user_ids)
    memory_growth_bytes = final_memory_bytes - initial_memory_bytes

    avg_recall = round(sum(recall_scores) / len(recall_scores), 4) if recall_scores else 0.0
    avg_quality = round(sum(quality_scores) / len(quality_scores), 2) if quality_scores else 0.0

    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=agent_tokens_only,
        prompt_tokens_processed=prompt_tokens_processed,
        recall_score=avg_recall,
        response_quality=avg_quality,
        memory_growth_bytes=memory_growth_bytes,
        compactions=compactions,
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    """Format benchmark rows as a GitHub-flavored Markdown table."""

    headers = [
        "Agent",
        "Agent tokens only",
        "Prompt tokens processed",
        "Cross-session recall",
        "Response quality",
        "Memory growth (bytes)",
        "Compactions",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        lines.append(
            f"| {row.agent_name} "
            f"| {row.agent_tokens_only} "
            f"| {row.prompt_tokens_processed} "
            f"| {row.recall_score:.2f} "
            f"| {row.response_quality:.2f} "
            f"| {row.memory_growth_bytes} "
            f"| {row.compactions} |"
        )
    return "\n".join(lines)


def _run_suite(title: str, dataset_path: Path, base_config) -> str:
    conversations = load_conversations(dataset_path)
    total_turns = sum(len(c.get("turns", [])) for c in conversations)
    total_recalls = sum(len(c.get("recall_questions", [])) for c in conversations)

    with tempfile.TemporaryDirectory(prefix="day18_bench_") as tmp_dir:
        suite_config = replace(base_config, state_dir=Path(tmp_dir))
        baseline = BaselineAgent(suite_config, force_offline=True)
        advanced = AdvancedAgent(suite_config, force_offline=True)

        rows = [
            run_agent_benchmark("Baseline", baseline, conversations, suite_config),
            run_agent_benchmark("Advanced", advanced, conversations, suite_config),
        ]

    header = f"## {title} ({len(conversations)} conversations, {total_turns} turns, {total_recalls} recall questions)"
    return f"{header}\n\n{format_rows(rows)}"


def main() -> None:
    """Run both Standard and Long-Context Stress benchmark suites in isolated temporary state."""

    config = load_config(Path(__file__).resolve().parents[2])
    standard_path = config.data_dir / "conversations.json"
    stress_path = config.data_dir / "advanced_long_context.json"

    print(_run_suite("Standard Benchmark", standard_path, config))
    print()
    print(_run_suite("Long-Context Stress Benchmark", stress_path, config))


if __name__ == "__main__":
    main()
