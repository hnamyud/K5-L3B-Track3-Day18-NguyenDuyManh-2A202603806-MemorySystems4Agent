from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
from pathlib import Path
import re

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}

_LABEL_TO_FIELD = {label.casefold(): key for key, label in PROFILE_FIELDS.items()}

_QUESTION_CUES = (
    "phải không",
    "có phải",
    "không nhỉ",
    "là gì",
    "tên gì",
    "ở đâu",
    "làm nghề gì",
    "nuôi con gì",
    "bạn có biết",
    "bạn có thể nhắc lại",
    "nhắc lại giúp",
    "nhắc lại xem",
    "đâu mới là",
    "có sống ở",
    "có còn ở",
)

_LOCATION_NOISE_CUES = (
    "không còn ở",
    "không sống ở",
    "không ở",
    "chỉ là nơi",
    "đi họp",
    "bay ra",
    "công tác",
    "du lịch",
    "ví dụ cũ",
    "đừng lấy",
    "dù trước đó",
    "trước đó có nhắc",
)

_LOCATION_POSITIVE_CUES = (
    "sống ở",
    "đang ở",
    "hiện ở",
    "hiện tại",
    "nơi ở",
    "chuyển sang",
    "chuyển tới",
    "chuyển đến",
    "làm việc ở",
    "ở ",
)

_PROFESSION_NOISE_CUES = (
    "chỉ là câu đùa",
    "câu đùa",
    "đùa với",
    "không còn làm",
    "đừng nói",
    "thông tin cũ",
    "nghề cũ",
)

_UNCERTAIN_CUES = (
    "có lẽ",
    "chắc là",
    "hình như",
    "có thể sẽ",
    "đang tính",
    "dự định",
    "nghe nói",
    "chưa chắc",
    "khả năng là",
    "biết đâu",
)

_STRONG_ASSERTION_CUES = (
    "đính chính",
    "chuyển sang",
    "hiện tại",
    "vẫn là",
    "nhắc lại lần cuối",
)


def estimate_tokens(text: str) -> int:
    """Estimate token count deterministically from normalized text length."""

    cleaned = (text or "").strip()
    if not cleaned:
        return 0
    return max(1, math.ceil(len(cleaned) / 4))


def _sanitize_user_id(user_id: str) -> str:
    """Validate and sanitize a user_id to prevent path traversal and collisions."""

    if not isinstance(user_id, str):
        raise ValueError("user_id must be a string")
    raw = user_id.strip()
    if not raw:
        raise ValueError("user_id cannot be empty")
    if ".." in raw or "/" in raw or "\\" in raw or ":" in raw or "\x00" in raw:
        raise ValueError(f"Unsafe user_id: {user_id!r}")

    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._")
    if not safe:
        raise ValueError(f"Invalid user_id: {user_id!r}")
    if safe != raw:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        safe = f"{safe}_{digest}"
    return safe


@dataclass
class UserProfileStore:
    """Persistent storage for per-user `User.md` profiles."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        safe_id = _sanitize_user_id(user_id)
        root_resolved = self.root_dir.resolve()
        candidate = (self.root_dir / safe_id / "User.md")
        if not candidate.resolve().is_relative_to(root_resolved):
            raise ValueError(f"Resolved path escapes root_dir for user_id={user_id!r}")
        return candidate

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        if not search_text:
            return False
        current = self.read_text(user_id)
        if search_text not in current:
            return False
        updated = current.replace(search_text, replacement, 1)
        self.write_text(user_id, updated)
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        if not path.exists():
            return 0
        return path.stat().st_size

    def read_facts(self, user_id: str) -> dict[str, str]:
        """Parse structured key-value facts from `User.md`."""

        content = self.read_text(user_id)
        facts: dict[str, str] = {}
        for line in content.splitlines():
            stripped = line.strip()
            if not stripped.startswith("- ") or ":" not in stripped:
                continue
            label_part, value_part = stripped[2:].split(":", 1)
            field_key = _LABEL_TO_FIELD.get(label_part.strip().casefold())
            value = normalize_text(value_part)
            if field_key and value:
                facts[field_key] = value
        return facts

    def upsert_facts(self, user_id: str, updates: dict[str, str]) -> Path | None:
        """Merge extracted facts into `User.md`, overwriting updated fields cleanly."""

        cleaned = {k: normalize_text(v) for k, v in updates.items() if k in PROFILE_FIELDS and normalize_text(v)}
        if not cleaned:
            return None

        facts = self.read_facts(user_id)
        for key, value in cleaned.items():
            if key == "interests" and key in facts:
                existing_items = [item.strip() for item in facts[key].split(",") if item.strip()]
                existing_lower = {item.casefold() for item in existing_items}
                for item in [part.strip() for part in value.split(",") if part.strip()]:
                    if item.casefold() not in existing_lower:
                        existing_items.append(item)
                        existing_lower.add(item.casefold())
                facts[key] = ", ".join(existing_items)
            elif key == "response_style" and key in facts:
                existing_items = [item.strip() for item in facts[key].split(",") if item.strip()]
                existing_lower = {item.casefold() for item in existing_items}
                for item in [part.strip() for part in value.split(",") if part.strip()]:
                    if item.casefold() not in existing_lower:
                        existing_items.append(item)
                        existing_lower.add(item.casefold())
                facts[key] = ", ".join(existing_items)
            else:
                facts[key] = value

        lines = ["# User Profile", ""]
        for key, label in PROFILE_FIELDS.items():
            if key in facts:
                lines.append(f"- {label}: {facts[key]}")
        return self.write_text(user_id, "\n".join(lines) + "\n")


def _is_question(sentence: str) -> bool:
    s = normalize_text(sentence)
    if not s:
        return True
    if s.endswith("?"):
        return True
    lower = s.casefold()
    return any(cue in lower for cue in _QUESTION_CUES)


def _split_clauses(sentence: str) -> list[str]:
    parts = re.split(
        r"[,;]+|\s+(?:chứ|nhưng)\s+|(?<!không)(?<!chưa)\s+còn\s+",
        sentence,
        flags=re.IGNORECASE,
    )
    return [normalize_text(p) for p in parts if normalize_text(p)]


def _clean_entity(value: str) -> str:
    value = normalize_text(value)
    value = re.sub(r"[.!?,;:]+$", "", value).strip()
    return value


def _extract_name(sentence: str) -> str | None:
    patterns = [
        r"(?:mình|tôi|em|anh|chị)\s+tên\s+(?:là\s+)?([A-ZÀ-Ỹa-zà-ỹ0-9][A-ZÀ-Ỹa-zà-ỹ0-9\s._-]{1,40}?)(?=\s*(?:[,.;!?]|\bvà\b|\bhiện\b|\bđang\b|\bở\b|\blàm\b|$))",
        r"tên\s+(?:của\s+)?(?:mình|tôi)\s+là\s+([A-ZÀ-Ỹa-zà-ỹ0-9][A-ZÀ-Ỹa-zà-ỹ0-9\s._-]{1,40}?)(?=\s*(?:[,.;!?]|\bvà\b|\bhiện\b|\bđang\b|\bở\b|\blàm\b|$))",
        r"(?:nhắc lại lần cuối[^:]*:\s*)tên\s+([A-ZÀ-Ỹa-zà-ỹ0-9][A-ZÀ-Ỹa-zà-ỹ0-9\s._-]{1,40}?)(?=\s*(?:[,.;!?]|\bnghề\b|\bnơi\b|$))",
    ]
    for pattern in patterns:
        match = re.search(pattern, sentence, flags=re.IGNORECASE)
        if match:
            candidate = _clean_entity(match.group(1))
            if candidate and candidate.casefold() not in {"gì", "nào", "ai"}:
                return candidate
    return None


def _extract_location(sentence: str) -> str | None:
    lower_sentence = sentence.casefold()
    # Skip sentences that are purely warnings/hypotheticals about old examples
    if any(cue in lower_sentence for cue in ("ví dụ cũ", "đừng lấy")):
        return None

    # Explicit "từ <old> sang <new>" correction pattern
    transition = re.search(r"từ\s+(.+?)\s+sang\s+(.+)", sentence, flags=re.IGNORECASE)
    if transition:
        new_locs = find_known_locations(transition.group(2))
        if new_locs:
            return new_locs[0][0]

    chosen: str | None = None
    for clause in _split_clauses(sentence):
        clause_lower = clause.casefold()
        if any(cue in clause_lower for cue in _LOCATION_NOISE_CUES):
            continue
        locs = find_known_locations(clause)
        if not locs:
            continue
        if any(cue in clause_lower for cue in _LOCATION_POSITIVE_CUES):
            # If clause mentions "dù trước đó có nhắc <old>", pick the first location (before "dù")
            before_though = re.split(r"\bdù\b", clause, maxsplit=1, flags=re.IGNORECASE)[0]
            before_locs = find_known_locations(before_though)
            chosen = before_locs[-1][0] if before_locs else locs[-1][0]
    return chosen


def _extract_profession(sentence: str) -> str | None:
    # Handle explicit "từ <old> sang <new>" career correction
    chosen: str | None = None
    for clause in _split_clauses(sentence):
        clause_lower = clause.casefold()
        if any(cue in clause_lower for cue in _PROFESSION_NOISE_CUES):
            continue

        patterns = [
            r"(?:giờ\s+)?chuyển\s+sang\s+(?:làm\s+)?(?!sống\b|ở\b|nhà\b|thành\s+phố\b)([A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s/+-]{1,40}?)(?=\s*(?:[,.;!?]|\bcho\b|\btại\b|\bở\b|\bvì\b|\bnữa\b|\bnhé\b|$))",
            r"(?:đang\s+làm|vẫn\s+làm|mình\s+làm|và\s+làm)\s+([A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s/+-]{1,40}?)(?=\s*(?:[,.;!?]|\bcho\b|\btại\b|\bở\b|\bvì\b|\bnữa\b|\bnhé\b|\bchứ\b|$))",
            r"nghề(?:\s+nghiệp)?(?:\s+hiện\s+tại)?(?:\s+của\s+mình)?\s*(?:vẫn\s+là|là|thì\s+vẫn\s+là)\s+([A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s/+-]{1,40}?)(?=\s*(?:[,.;!?]|\bcho\b|\btại\b|\bở\b|\bvì\b|\bnữa\b|\bkhông\s+đổi\b|$))",
            r"\bnghề\s+(?!của\b|nghiệp\b|hiện\b|cũ\b|mới\b)([A-Za-zÀ-ỹ0-9][A-Za-zÀ-ỹ0-9\s/+-]{1,40}?)(?=\s*(?:[,.;!?]|\bnơi\b|\bvà\b|$))",
        ]
        for pattern in patterns:
            match = re.search(pattern, clause, flags=re.IGNORECASE)
            if not match:
                continue
            candidate = _clean_entity(match.group(1))
            cand_lower = candidate.casefold()
            # Filter out non-profession verbs/objects like "việc từ xa", "sạch benchmark data", "ở quán"
            if any(
                skip in cand_lower
                for skip in ("việc", "sạch", "benchmark", "quán", "gì", "thêm", "xong", "bài", "test")
            ):
                continue
            if len(candidate) >= 3:
                chosen = candidate
                break
    return chosen


def _extract_response_style(sentence: str) -> str | None:
    lower = sentence.casefold()
    if not any(
        cue in lower
        for cue in ("trả lời", "style", "giải thích", "bullet", "trình bày", "đừng lan man", "gọn")
    ):
        return None

    traits: list[str] = []
    if any(k in lower for k in ("ngắn gọn", "câu trả lời ngắn", "câu trả lời gọn", "gọn,", "đừng lan man")):
        traits.append("ngắn gọn")
    if "3 bullet" in lower:
        traits.append("3 bullet")
    elif "bullet" in lower:
        traits.append("bullet ngắn")
    if "rõ ý" in lower:
        traits.append("rõ ý")
    if "có cấu trúc" in lower:
        traits.append("có cấu trúc")
    if "ví dụ thực chiến" in lower:
        traits.append("có ví dụ thực chiến")
    elif "ví dụ thực tế" in lower:
        traits.append("có ví dụ thực tế")
    if "trade-off" in lower:
        traits.append("nhấn trade-off")

    if not traits:
        return None
    return ", ".join(traits)


def _extract_interests(sentence: str) -> str | None:
    lower = sentence.casefold()
    if not any(cue in lower for cue in ("thích", "quan tâm", "đang học", "đang ôn", "dài hạn")):
        return None

    tech_keywords = [
        ("Python", "python"),
        ("AI ứng dụng", "ai ứng dụng"),
        ("AI agent", "ai agent"),
        ("AI", " ai"),
        ("MLOps", "mlops"),
        ("RAG", "rag"),
        ("evaluation", "evaluation"),
        ("benchmark memory", "benchmark memory"),
    ]
    found: list[str] = []
    padded = f" {lower} "
    for canonical, needle in tech_keywords:
        if needle in padded:
            if canonical == "AI" and any(x in found for x in ("AI ứng dụng", "AI agent")):
                continue
            found.append(canonical)
    return ", ".join(found) if found else None


def _extract_favorite_drink(sentence: str) -> str | None:
    patterns = [
        r"đồ uống yêu thích(?:\s+của\s+mình)?\s+là\s+([^.,;!?]+)",
        r"(?:vẫn\s+uống|thích[^.,;!?]*?)\s+(cà phê[^.,;!?]*|trà[^.,;!?]*|matcha[^.,;!?]*|nước ép[^.,;!?]*)",
    ]
    for pattern in patterns:
        match = re.search(pattern, sentence, flags=re.IGNORECASE)
        if match:
            candidate = _clean_entity(match.group(1))
            candidate = re.split(r"\s+(?:như cũ|nhưng|mỗi ngày|rồi)\b", candidate, maxsplit=1, flags=re.IGNORECASE)[0]
            candidate = _clean_entity(candidate)
            if candidate and len(candidate) <= 50:
                return candidate
    return None


def _extract_favorite_food(sentence: str) -> str | None:
    patterns = [
        r"món ăn yêu thích(?:\s+của\s+mình)?\s+là\s+([^.,;!?]+)",
        r"ăn\s+([^.,;!?]{2,40}?)\s+và\s+thấy\s+đúng\s+là\s+món\s+ruột",
    ]
    for pattern in patterns:
        match = re.search(pattern, sentence, flags=re.IGNORECASE)
        if match:
            candidate = _clean_entity(match.group(1))
            if candidate:
                return candidate
    return None


def _extract_pet(sentence: str) -> str | None:
    match = re.search(
        r"nuôi\s+(?:một\s+)?(?:bé\s+|con\s+)?([^.,;!?]{2,50})",
        sentence,
        flags=re.IGNORECASE,
    )
    if match:
        return _clean_entity(match.group(1))
    return None


def _sentence_confidence(sentence: str) -> float:
    """Estimate extraction confidence in [0.0, 1.0] for a declarative sentence."""

    lower = normalize_text(sentence).casefold()
    if any(cue in lower for cue in _UNCERTAIN_CUES):
        return 0.45
    if any(cue in lower for cue in _STRONG_ASSERTION_CUES):
        return 0.95
    return 0.90


def extract_profile_updates_with_confidence(message: str) -> dict[str, tuple[str, float]]:
    """Extract profile facts paired with a deterministic confidence score in [0.0, 1.0]."""

    scored: dict[str, tuple[str, float]] = {}
    for sentence in split_sentences(message):
        if _is_question(sentence):
            continue

        conf = _sentence_confidence(sentence)

        def _put(key: str, value: str | None, merge_csv: bool = False) -> None:
            if not value:
                return
            if merge_csv and key in scored:
                prev_val, prev_conf = scored[key]
                parts = [p.strip() for p in prev_val.split(",") if p.strip()]
                for item in [p.strip() for p in value.split(",") if p.strip()]:
                    if item.casefold() not in {p.casefold() for p in parts}:
                        parts.append(item)
                scored[key] = (", ".join(parts), max(prev_conf, conf))
            else:
                scored[key] = (value, conf)

        _put("name", _extract_name(sentence))
        _put("location", _extract_location(sentence))
        _put("profession", _extract_profession(sentence))
        _put("response_style", _extract_response_style(sentence), merge_csv=True)
        _put("interests", _extract_interests(sentence), merge_csv=True)
        _put("favorite_drink", _extract_favorite_drink(sentence))
        _put("favorite_food", _extract_favorite_food(sentence))
        _put("pet", _extract_pet(sentence))

    return scored


def extract_profile_updates(message: str, min_confidence: float = 0.0) -> dict[str, str]:
    """Convert raw user text into stable profile facts while ignoring questions and noise."""

    scored = extract_profile_updates_with_confidence(message)
    return {key: value for key, (value, score) in scored.items() if score >= min_confidence}


def _truncate_item(text: str, max_chars: int = 110) -> str:
    cleaned = normalize_text(text)
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 3].rstrip() + "..."


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Create a compact summary of older messages while preserving stable facts."""

    if not messages or max_items <= 0:
        return ""

    fact_items: list[str] = []
    other_items: list[str] = []
    seen: set[str] = set()

    def _add(bucket: list[str], item: str) -> None:
        normalized = normalize_text(item)
        if not normalized:
            return
        key = normalized.casefold()
        if key not in seen:
            seen.add(key)
            bucket.append(normalized)

    for msg in messages:
        role = str(msg.get("role", "user")).strip().lower()
        content = normalize_text(str(msg.get("content", "")))
        if not content:
            continue

        if role == "summary":
            for raw_line in content.splitlines():
                line = raw_line.lstrip("-• ").strip()
                if not line:
                    continue
                if extract_profile_updates(line):
                    _add(fact_items, _truncate_item(line, max_chars=120))
                else:
                    _add(other_items, _truncate_item(line, max_chars=90))
            continue

        extracted = extract_profile_updates(content)
        if extracted:
            for sentence in split_sentences(content):
                if extract_profile_updates(sentence):
                    _add(fact_items, _truncate_item(sentence, max_chars=120))
        else:
            first_sentence = split_sentences(content)[0] if split_sentences(content) else content
            _add(other_items, _truncate_item(first_sentence, max_chars=90))

    # Reserve slots for stable facts first so repeated compactions never drop early facts.
    selected: list[str] = list(fact_items[:max_items])
    remaining = max_items - len(selected)
    if remaining > 0:
        selected.extend(other_items[-remaining:])

    return "\n".join(f"- {item}" for item in selected)


@dataclass
class CompactMemoryManager:
    """Compact memory for long threads: keeps recent messages and summarizes older ones."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def _ensure_thread(self, thread_id: str) -> dict[str, object]:
        if thread_id not in self.state:
            self.state[thread_id] = {
                "messages": [],
                "summary": "",
                "compactions": 0,
            }
        return self.state[thread_id]

    def append(self, thread_id: str, role: str, content: str) -> None:
        entry = self._ensure_thread(thread_id)
        messages: list[dict[str, str]] = entry["messages"]  # type: ignore[assignment]
        messages.append({"role": role, "content": content})

        summary = str(entry["summary"])
        total_tokens = estimate_tokens(summary) + sum(estimate_tokens(m["content"]) for m in messages)
        keep = max(0, self.keep_messages)

        if total_tokens > self.threshold_tokens and len(messages) > keep:
            if keep > 0:
                old_messages = messages[:-keep]
                recent_messages = messages[-keep:]
            else:
                old_messages = list(messages)
                recent_messages = []

            to_summarize: list[dict[str, str]] = []
            if summary.strip():
                to_summarize.append({"role": "summary", "content": summary})
            to_summarize.extend(old_messages)

            entry["summary"] = summarize_messages(to_summarize)
            entry["messages"] = recent_messages
            entry["compactions"] = int(entry["compactions"]) + 1

    def context(self, thread_id: str) -> dict[str, object]:
        entry = self.state.get(thread_id)
        if not entry:
            return {"messages": [], "summary": "", "compactions": 0}
        return {
            "messages": list(entry["messages"]),  # type: ignore[arg-type]
            "summary": str(entry["summary"]),
            "compactions": int(entry["compactions"]),
        }

    def compaction_count(self, thread_id: str) -> int:
        entry = self.state.get(thread_id)
        if not entry:
            return 0
        return int(entry["compactions"])


@dataclass
class MemoryDecayRecord:
    """Tracks recency and reinforcement frequency for one profile field."""

    last_seen_step: int
    hits: int = 1


@dataclass
class MemoryDecayController:
    """Bonus B2: deterministic time/step-based exponential decay with frequency reinforcement."""

    half_life_steps: float = 10.0
    min_weight: float = 0.25
    records: dict[str, dict[str, MemoryDecayRecord]] = field(default_factory=dict)

    def touch(self, user_id: str, fields: list[str] | set[str], step: int) -> None:
        user_map = self.records.setdefault(user_id, {})
        for key in fields:
            if key in user_map:
                user_map[key].last_seen_step = step
                user_map[key].hits += 1
            else:
                user_map[key] = MemoryDecayRecord(last_seen_step=step, hits=1)

    def weight(self, user_id: str, field_key: str, current_step: int) -> float:
        rec = self.records.get(user_id, {}).get(field_key)
        if not rec:
            return 1.0
        age = max(0, current_step - rec.last_seen_step)
        base_decay = 0.5 ** (age / self.half_life_steps) if self.half_life_steps > 0 else 0.0
        freq_boost = 1.0 + 0.1 * min(max(0, rec.hits - 1), 5)
        return round(min(1.0, base_decay * freq_boost), 4)

    def prune_profile(
        self,
        store: UserProfileStore,
        user_id: str,
        current_step: int,
        protected_fields: set[str] | None = None,
    ) -> list[str]:
        """Prune decayed facts below `min_weight` from `User.md`, skipping protected fields."""

        protected = protected_fields or set()
        facts = store.read_facts(user_id)
        if not facts:
            return []

        kept: dict[str, str] = {}
        pruned: list[str] = []
        for key, value in facts.items():
            if key in protected or self.weight(user_id, key, current_step) >= self.min_weight:
                kept[key] = value
            else:
                pruned.append(key)

        if pruned:
            lines = ["# User Profile", ""]
            for key, label in PROFILE_FIELDS.items():
                if key in kept:
                    lines.append(f"- {label}: {kept[key]}")
            store.write_text(user_id, "\n".join(lines) + "\n")
            user_map = self.records.get(user_id, {})
            for key in pruned:
                user_map.pop(key, None)
        return pruned
