from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    PROFILE_FIELDS,
    CompactMemoryManager,
    MemoryDecayController,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates_with_confidence,
)
from model_provider import build_chat_model
from vi_text import normalize_text


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


def _requested_fields(question: str) -> list[str]:
    """Identify which profile fields a recall question is asking about."""

    lower = normalize_text(question).casefold()
    requested: list[str] = []

    if any(k in lower for k in ("tên", "là ai", "tóm tắt")):
        requested.append("name")
    if any(k in lower for k in ("ở đâu", "nơi ở", "nơi mình đang sống", "còn ở", "đang sống")):
        requested.append("location")
    if any(k in lower for k in ("nghề", "làm nghề", "công việc")):
        requested.append("profession")
    if any(k in lower for k in ("style", "kiểu trả lời", "phong cách", "trả lời như thế nào")):
        requested.append("response_style")
    if any(k in lower for k in ("mối quan tâm", "quan tâm", "kỹ thuật", "là ai")):
        requested.append("interests")
    if any(k in lower for k in ("đồ uống", "uống gì")):
        requested.append("favorite_drink")
    if any(k in lower for k in ("món ăn", "ăn gì")):
        requested.append("favorite_food")
    if any(k in lower for k in ("nuôi con gì", "thú cưng", "corgi", "nuôi")):
        requested.append("pet")

    seen: set[str] = set()
    ordered: list[str] = []
    for key in requested:
        if key not in seen:
            seen.add(key)
            ordered.append(key)
    return ordered


def _looks_like_recall_query(message: str) -> bool:
    lower = normalize_text(message).casefold()
    if "?" in lower:
        return True
    return any(
        cue in lower
        for cue in (
            "nhắc lại",
            "tóm tắt",
            "tên gì",
            "ở đâu",
            "nghề gì",
            "là gì",
            "nuôi con gì",
            "đâu mới là",
        )
    )


class AdvancedAgent:
    """Agent B / Advanced Agent with 3 memory layers:
    1. within-session recent messages
    2. persistent `User.md` profile on disk
    3. compact memory summary for long threads
    """

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._thread_scoped_keys: dict[str, set[str]] = {}
        self.decay_controller = MemoryDecayController()
        self._user_steps: dict[str, int] = {}
        self.langchain_agent = None

    def _scoped_thread_key(self, user_id: str, thread_id: str) -> str:
        scoped = f"{user_id}::{thread_id}"
        self._thread_scoped_keys.setdefault(thread_id, set()).add(scoped)
        return scoped

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Route between offline mode and optional live mode."""

        if self.langchain_agent is not None and not self.force_offline:
            return self._reply_live(user_id, thread_id, message)
        return self._reply_offline(user_id, thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        return self.thread_tokens.get(thread_id, 0)

    def prompt_token_usage(self, thread_id: str) -> int:
        return self.thread_prompt_tokens.get(thread_id, 0)

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        keys = self._thread_scoped_keys.get(thread_id)
        if not keys:
            return 0
        return sum(self.compact_memory.compaction_count(key) for key in keys)

    def apply_memory_decay(
        self,
        user_id: str,
        current_step: int | None = None,
        protected_fields: set[str] | None = None,
    ) -> list[str]:
        """Bonus B2: prune decayed facts below min_weight from User.md at a deterministic step."""

        step = self._user_steps.get(user_id, 0) if current_step is None else current_step
        return self.decay_controller.prune_profile(
            self.profile_store,
            user_id,
            current_step=step,
            protected_fields=protected_fields,
        )

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Deterministic advanced path combining profile, summary, and recent messages."""

        step = self._user_steps.get(user_id, 0) + 1
        self._user_steps[user_id] = step

        # 1-2. Extract stable profile facts with confidence filtering (Bonus B1) and persist to User.md
        scored = extract_profile_updates_with_confidence(message)
        threshold = self.config.confidence_threshold
        updates = {key: value for key, (value, score) in scored.items() if score >= threshold}
        filtered = {key: (value, score) for key, (value, score) in scored.items() if score < threshold}
        if updates:
            self.profile_store.upsert_facts(user_id, updates)
            self.decay_controller.touch(user_id, list(updates.keys()), step)

        # 3. Append user message to compact memory (scoped by user_id + thread_id)
        scoped_key = self._scoped_thread_key(user_id, thread_id)
        self.compact_memory.append(scoped_key, "user", message)

        # 4. Estimate prompt-context tokens (User.md + summary + recent messages)
        turn_prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        self.thread_prompt_tokens[thread_id] = self.thread_prompt_tokens.get(thread_id, 0) + turn_prompt_tokens

        # 5. Generate deterministic response using persisted profile + compact context
        response_text = self._offline_response(user_id, thread_id, message)

        # 6. Append assistant reply and update conversation token counter
        self.compact_memory.append(scoped_key, "assistant", response_text)
        turn_tokens = estimate_tokens(message) + estimate_tokens(response_text)
        self.thread_tokens[thread_id] = self.thread_tokens.get(thread_id, 0) + turn_tokens

        return {
            "response": response_text,
            "prompt_tokens": turn_prompt_tokens,
            "mode": "offline",
            "filtered_low_confidence": filtered,
        }

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """Estimate context carried into one turn: User.md + summary + recent messages."""

        profile_text = self.profile_store.read_text(user_id)
        scoped_key = self._scoped_thread_key(user_id, thread_id)
        ctx = self.compact_memory.context(scoped_key)
        summary = str(ctx.get("summary", ""))
        messages: list[dict[str, str]] = ctx.get("messages", [])  # type: ignore[assignment]

        total = estimate_tokens(profile_text) + estimate_tokens(summary)
        total += sum(estimate_tokens(m.get("content", "")) for m in messages)
        return total

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """Return a deterministic answer using persisted User.md profile and session context."""

        facts = self.profile_store.read_facts(user_id)

        if _looks_like_recall_query(message):
            wanted = _requested_fields(message)
            if not wanted:
                wanted = list(facts.keys())

            answers = [
                f"{PROFILE_FIELDS[key]}: {facts[key]}"
                for key in wanted
                if key in facts and facts[key]
            ]
            if answers:
                return "Theo hồ sơ đã lưu: " + "; ".join(answers) + "."

            # Fallback to current thread summary if no structured profile fact matches
            scoped_key = self._scoped_thread_key(user_id, thread_id)
            summary = str(self.compact_memory.context(scoped_key).get("summary", "")).strip()
            if summary:
                return f"Tóm tắt ngữ cảnh hiện có: {summary}"
            return "Mình chưa có thông tin đó trong hồ sơ."

        return "Đã ghi nhận và cập nhật ngữ cảnh."

    def _reply_live(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        return self._reply_offline(user_id, thread_id, message)

    def _maybe_build_langchain_agent(self):
        """Optional bonus live mode hook."""

        return build_chat_model(self.config.model)
