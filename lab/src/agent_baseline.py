from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from config import LabConfig, load_config
from memory_store import PROFILE_FIELDS, estimate_tokens, extract_profile_updates
from model_provider import build_chat_model
from vi_text import normalize_text


@dataclass
class SessionState:
    messages: list[dict[str, str]] = field(default_factory=list)
    token_usage: int = 0
    prompt_tokens_processed: int = 0


def _requested_fields(question: str) -> list[str]:
    """Identify which profile fields a recall question is asking about."""

    lower = normalize_text(question).casefold()
    requested: list[str] = []

    if any(k in lower for k in ("tên gì", "tên mình", "tên của mình", "nhắc lại tên", "là ai", "tóm tắt", "nhắc lại giúp mình")):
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

    # Preserve order without duplicates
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


class BaselineAgent:
    """Agent A: within-session memory only (no persistent `User.md`, no compaction)."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.sessions: dict[str, SessionState] = {}
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Return the agent response and token accounting for a single turn."""

        if self.langchain_agent is not None and not self.force_offline:
            return self._reply_live(thread_id, message)
        return self._reply_offline(thread_id, message)

    def token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.token_usage if session else 0

    def prompt_token_usage(self, thread_id: str) -> int:
        session = self.sessions.get(thread_id)
        return session.prompt_tokens_processed if session else 0

    def compaction_count(self, thread_id: str) -> int:
        # Baseline has no compact memory.
        return 0

    def memory_file_size(self, user_id: str) -> int:
        # Baseline has no persistent memory file, so memory growth is always 0.
        return 0

    def _session_facts(self, session: SessionState) -> dict[str, str]:
        """Reconstruct facts mentioned only within this thread's message history."""

        facts: dict[str, str] = {}
        for msg in session.messages:
            if msg.get("role") != "user":
                continue
            updates = extract_profile_updates(msg.get("content", ""))
            for key, value in updates.items():
                facts[key] = value
        return facts

    def _reply_offline(self, thread_id: str, message: str) -> dict[str, Any]:
        """Deterministic within-session offline path."""

        session = self.sessions.setdefault(thread_id, SessionState())
        session.messages.append({"role": "user", "content": message})

        # Baseline replays the entire thread history on every turn.
        turn_prompt_tokens = sum(estimate_tokens(m["content"]) for m in session.messages)
        session.prompt_tokens_processed += turn_prompt_tokens

        response_text = self._generate_offline_response(session, message)
        session.messages.append({"role": "assistant", "content": response_text})
        session.token_usage += estimate_tokens(message) + estimate_tokens(response_text)

        return {
            "response": response_text,
            "prompt_tokens": turn_prompt_tokens,
            "mode": "offline",
        }

    def _generate_offline_response(self, session: SessionState, message: str) -> str:
        if _looks_like_recall_query(message):
            facts = self._session_facts(session)
            wanted = _requested_fields(message)
            if not wanted:
                wanted = list(facts.keys())

            answers = [
                f"{PROFILE_FIELDS[key]}: {facts[key]}"
                for key in wanted
                if key in facts and facts[key]
            ]
            if answers:
                return "Trong phiên này mình ghi nhận: " + "; ".join(answers) + "."
            return "Mình chưa có thông tin đó trong phiên hội thoại này."

        return "Đã ghi nhận thông tin trong phiên hội thoại hiện tại."

    def _reply_live(self, thread_id: str, message: str) -> dict[str, Any]:
        return self._reply_offline(thread_id, message)

    def _maybe_build_langchain_agent(self):
        """Optional bonus live mode hook."""

        return build_chat_model(self.config.model)
