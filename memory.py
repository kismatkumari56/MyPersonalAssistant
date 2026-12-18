"""
JUGNU Offline Persistent User Memory & Preference Profile Engine (Issue #65).

Provides 100% offline, privacy-preserving persistent memory, heuristic and explicit
fact extraction, deduplication, atomic JSON persistence, prompt context injection,
adaptive metadata, and versioned change history with recovery.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_MEMORY_FILE = "jugnu_memory.json"
MAX_MEMORY_CONTEXT_CHARS = 600
MAX_HISTORY_ENTRIES = 500

VALID_STATUSES = ("current", "potentially_outdated", "needs_review", "archived")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


@dataclass
class MemoryFact:
    """Individual user fact, preference, or persistent instruction."""

    id: str
    category: str  # preference, tech_stack, personal, instruction, custom
    key: str
    value: str
    source_chat_id: Optional[str] = None
    created_at: str = field(default_factory=_now_iso)
    enabled: bool = True
    # Adaptive memory metadata (backward-compatible defaults)
    updated_at: str = ""
    last_accessed_at: Optional[str] = None
    access_count: int = 0
    confidence: float = 0.9
    importance: float = 0.5
    important: bool = False
    exclude_from_optimization: bool = False
    is_temporary: bool = False
    expires_at: Optional[str] = None
    status: str = "current"  # current, potentially_outdated, needs_review, archived
    relevance_score: float = 50.0
    related_ids: List[str] = field(default_factory=list)
    conflict_ids: List[str] = field(default_factory=list)
    embedding: Optional[List[float]] = None

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = _now_iso()
        if not self.updated_at:
            self.updated_at = self.created_at
        if self.status not in VALID_STATUSES:
            self.status = "current"
        self.confidence = _clamp(self.confidence, 0.0, 1.0)
        self.importance = _clamp(self.importance, 0.0, 1.0)
        self.relevance_score = _clamp(self.relevance_score, 0.0, 100.0)
        self.access_count = max(0, int(self.access_count))
        if self.related_ids is None:
            self.related_ids = []
        if self.conflict_ids is None:
            self.conflict_ids = []

    def content_snapshot(self) -> Dict[str, Any]:
        """Return a lightweight snapshot of editable/restorable fields."""
        return {
            "id": self.id,
            "category": self.category,
            "key": self.key,
            "value": self.value,
            "source_chat_id": self.source_chat_id,
            "created_at": self.created_at,
            "enabled": self.enabled,
            "confidence": self.confidence,
            "importance": self.importance,
            "important": self.important,
            "exclude_from_optimization": self.exclude_from_optimization,
            "is_temporary": self.is_temporary,
            "expires_at": self.expires_at,
            "status": self.status,
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MemoryFact:
        if not isinstance(data, dict):
            raise ValueError("MemoryFact data must be a dict")
        created_at = str(data.get("created_at") or _now_iso())
        updated_at = str(data.get("updated_at") or created_at)
        raw_status = str(data.get("status") or "current")
        if raw_status not in VALID_STATUSES:
            raw_status = "current"

        def _safe_float(val: Any, default: float) -> float:
            try:
                return float(val)
            except (TypeError, ValueError):
                return default

        def _safe_int(val: Any, default: int) -> int:
            try:
                return int(val)
            except (TypeError, ValueError):
                return default

        def _safe_str_list(val: Any) -> List[str]:
            if not isinstance(val, list):
                return []
            return [str(x) for x in val if x]

        raw_emb = data.get("embedding")
        embedding: Optional[List[float]] = None
        if isinstance(raw_emb, list) and raw_emb:
            try:
                embedding = [float(x) for x in raw_emb]
            except (TypeError, ValueError):
                embedding = None

        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            category=str(data.get("category") or "custom"),
            key=str(data.get("key") or "fact"),
            value=str(data.get("value") or ""),
            source_chat_id=data.get("source_chat_id"),
            created_at=created_at,
            enabled=bool(data.get("enabled", True)),
            updated_at=updated_at,
            last_accessed_at=data.get("last_accessed_at"),
            access_count=_safe_int(data.get("access_count", 0), 0),
            confidence=_safe_float(data.get("confidence", 0.9), 0.9),
            importance=_safe_float(data.get("importance", 0.5), 0.5),
            important=bool(data.get("important", False)),
            exclude_from_optimization=bool(data.get("exclude_from_optimization", False)),
            is_temporary=bool(data.get("is_temporary", False)),
            expires_at=data.get("expires_at"),
            status=raw_status,
            relevance_score=_safe_float(data.get("relevance_score", 50.0), 50.0),
            related_ids=_safe_str_list(data.get("related_ids")),
            conflict_ids=_safe_str_list(data.get("conflict_ids")),
            embedding=embedding,
        )


@dataclass
class MemoryHistoryEntry:
    """Audit trail entry for memory creation, edits, merges, and recovery."""

    id: str
    fact_id: str
    change_type: str  # created, edited, merged, archived, restored, deleted, conflict_resolved, status_changed
    previous_content: Optional[Dict[str, Any]]
    updated_content: Optional[Dict[str, Any]]
    timestamp: str = field(default_factory=_now_iso)
    reason: str = ""
    user_approved: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> MemoryHistoryEntry:
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:12]),
            fact_id=str(data.get("fact_id") or ""),
            change_type=str(data.get("change_type") or "edited"),
            previous_content=data.get("previous_content") if isinstance(data.get("previous_content"), dict) else None,
            updated_content=data.get("updated_content") if isinstance(data.get("updated_content"), dict) else None,
            timestamp=str(data.get("timestamp") or _now_iso()),
            reason=str(data.get("reason") or ""),
            user_approved=bool(data.get("user_approved", True)),
        )


class MemoryStore:
    """Thread-safe persistent store for user memory facts with atomic writes and history."""

    def __init__(self, file_path: Optional[str | Path] = None):
        if file_path is None:
            self.file_path = Path(os.environ.get("JUGNU_MEMORY_FILE", DEFAULT_MEMORY_FILE)).resolve()
        else:
            self.file_path = Path(file_path).resolve()

        self._lock = threading.RLock()
        self._enabled: bool = True
        self._facts: Dict[str, MemoryFact] = {}
        self._history: List[MemoryHistoryEntry] = []
        self._last_optimization_at: Optional[str] = None
        self.load()

    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            self._enabled = enabled
            self.save()

    @property
    def last_optimization_at(self) -> Optional[str]:
        with self._lock:
            return self._last_optimization_at

    def set_last_optimization_at(self, timestamp: Optional[str] = None) -> None:
        with self._lock:
            self._last_optimization_at = timestamp or _now_iso()
            self.save()

    def load(self) -> None:
        """Load memory facts and history from persistent JSON file safely."""
        with self._lock:
            self._facts.clear()
            self._history.clear()
            self._last_optimization_at = None
            if not self.file_path.exists():
                return
            try:
                data = json.loads(self.file_path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    return
                self._enabled = bool(data.get("system_enabled", True))
                self._last_optimization_at = data.get("last_optimization_at")
                facts_data = data.get("facts", [])
                if isinstance(facts_data, list):
                    for item in facts_data:
                        if not isinstance(item, dict):
                            continue
                        try:
                            if not str(item.get("value") or "").strip():
                                continue
                            fact = MemoryFact.from_dict(item)
                            self._facts[fact.id] = fact
                        except Exception:
                            logger.warning("Skipping malformed memory entry during load")
                history_data = data.get("history", [])
                if isinstance(history_data, list):
                    for item in history_data[-MAX_HISTORY_ENTRIES:]:
                        if not isinstance(item, dict):
                            continue
                        try:
                            self._history.append(MemoryHistoryEntry.from_dict(item))
                        except Exception:
                            logger.warning("Skipping malformed memory history entry during load")
            except Exception:
                # Corrupted or unreadable memory starts clean without crashing
                logger.warning("Memory file unreadable or corrupted; starting clean")
                self._facts.clear()
                self._history.clear()

    def save(self) -> None:
        """Atomically persist memory store to disk using a temp file."""
        with self._lock:
            data = {
                "system_enabled": self._enabled,
                "version": "2.0",
                "updated_at": _now_iso(),
                "last_optimization_at": self._last_optimization_at,
                "facts": [f.to_dict() for f in self._facts.values()],
                "history": [h.to_dict() for h in self._history[-MAX_HISTORY_ENTRIES:]],
            }
            content = json.dumps(data, indent=2, ensure_ascii=False)

            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            temp_file = tempfile.NamedTemporaryFile(
                mode="w",
                dir=self.file_path.parent,
                delete=False,
                encoding="utf-8",
            )
            try:
                temp_file.write(content)
                temp_file.flush()
                temp_file.close()
                os.replace(temp_file.name, self.file_path)
            except Exception:
                try:
                    temp_file.close()
                except Exception:
                    pass
                if os.path.exists(temp_file.name):
                    try:
                        os.remove(temp_file.name)
                    except OSError:
                        pass
                raise

    def create_snapshot(self) -> Dict[str, Any]:
        """Create an in-memory deep snapshot for atomic rollback on failed batch operations."""
        with self._lock:
            return {
                "enabled": self._enabled,
                "last_optimization_at": self._last_optimization_at,
                "facts": {fid: copy.deepcopy(f) for fid, f in self._facts.items()},
                "history": copy.deepcopy(self._history),
            }

    def restore_snapshot(self, snapshot: Dict[str, Any]) -> None:
        """Restore store state from a prior snapshot and persist."""
        with self._lock:
            self._enabled = bool(snapshot.get("enabled", True))
            self._last_optimization_at = snapshot.get("last_optimization_at")
            self._facts = {fid: copy.deepcopy(f) for fid, f in snapshot.get("facts", {}).items()}
            self._history = copy.deepcopy(snapshot.get("history", []))
            self.save()

    def _append_history(
        self,
        fact_id: str,
        change_type: str,
        previous_content: Optional[Dict[str, Any]],
        updated_content: Optional[Dict[str, Any]],
        reason: str = "",
        user_approved: bool = True,
    ) -> MemoryHistoryEntry:
        entry = MemoryHistoryEntry(
            id=uuid.uuid4().hex[:12],
            fact_id=fact_id,
            change_type=change_type,
            previous_content=previous_content,
            updated_content=updated_content,
            reason=reason,
            user_approved=user_approved,
        )
        self._history.append(entry)
        if len(self._history) > MAX_HISTORY_ENTRIES:
            self._history = self._history[-MAX_HISTORY_ENTRIES:]
        return entry

    def get_history(self, fact_id: Optional[str] = None) -> List[MemoryHistoryEntry]:
        """Return change history entries, newest first, optionally filtered by fact_id."""
        with self._lock:
            items = self._history if fact_id is None else [h for h in self._history if h.fact_id == fact_id]
            return sorted(items, key=lambda h: h.timestamp, reverse=True)

    def add_fact(
        self,
        category: str,
        key: str,
        value: str,
        source_chat_id: Optional[str] = None,
        enabled: bool = True,
        confidence: float = 0.9,
        important: bool = False,
        is_temporary: bool = False,
        expires_at: Optional[str] = None,
        exclude_from_optimization: bool = False,
    ) -> MemoryFact:
        """Add or update an existing fact by matching normalized key and category."""
        with self._lock:
            norm_key = key.strip().lower()
            now = _now_iso()
            # Deduplicate if an existing fact shares the exact normalized key & category
            for fact in self._facts.values():
                if fact.key.strip().lower() == norm_key and fact.category == category:
                    prev = fact.content_snapshot()
                    fact.value = value.strip()
                    fact.enabled = enabled
                    fact.updated_at = now
                    fact.confidence = _clamp(max(fact.confidence, confidence), 0.0, 1.0)
                    if important:
                        fact.important = True
                        fact.importance = max(fact.importance, 0.9)
                    if source_chat_id:
                        fact.source_chat_id = source_chat_id
                    if fact.status == "archived":
                        fact.status = "current"
                    fact.embedding = None  # invalidate cached embedding
                    self._append_history(
                        fact.id,
                        "edited",
                        prev,
                        fact.content_snapshot(),
                        reason="Updated existing fact with matching key and category",
                        user_approved=True,
                    )
                    self.save()
                    return fact

            new_id = uuid.uuid4().hex[:12]
            fact = MemoryFact(
                id=new_id,
                category=category,
                key=key.strip(),
                value=value.strip(),
                source_chat_id=source_chat_id,
                created_at=now,
                updated_at=now,
                enabled=enabled,
                confidence=confidence,
                importance=0.9 if important else 0.5,
                important=important,
                is_temporary=is_temporary,
                expires_at=expires_at,
                exclude_from_optimization=exclude_from_optimization,
            )
            self._facts[new_id] = fact
            self._append_history(
                new_id,
                "created",
                None,
                fact.content_snapshot(),
                reason="Memory created",
                user_approved=True,
            )
            self.save()
            return fact

    def update_fact(
        self,
        fact_id: str,
        reason: str = "Manual update",
        user_approved: bool = True,
        save: bool = True,
        **kwargs: Any,
    ) -> Optional[MemoryFact]:
        with self._lock:
            fact = self._facts.get(fact_id)
            if not fact:
                return None
            prev = fact.content_snapshot()
            content_changed = False
            for k, v in kwargs.items():
                if hasattr(fact, k):
                    if k in ("key", "value", "category") and getattr(fact, k) != v:
                        content_changed = True
                    setattr(fact, k, v)
            if fact.status not in VALID_STATUSES:
                fact.status = "current"
            fact.confidence = _clamp(fact.confidence, 0.0, 1.0)
            fact.importance = _clamp(fact.importance, 0.0, 1.0)
            fact.relevance_score = _clamp(fact.relevance_score, 0.0, 100.0)
            if content_changed:
                fact.embedding = None
            if any(k in kwargs for k in ("key", "value", "category", "status", "important", "enabled")):
                fact.updated_at = _now_iso()
            if content_changed or "status" in kwargs:
                self._append_history(
                    fact.id,
                    "status_changed" if ("status" in kwargs and not content_changed) else "edited",
                    prev,
                    fact.content_snapshot(),
                    reason=reason,
                    user_approved=user_approved,
                )
            if save:
                self.save()
            return fact

    def delete_fact(
        self,
        fact_id: str,
        reason: str = "Deleted by user",
        user_approved: bool = True,
        save: bool = True,
    ) -> bool:
        with self._lock:
            fact = self._facts.get(fact_id)
            if fact is not None:
                prev = fact.content_snapshot()
                del self._facts[fact_id]
                # Remove references from other facts
                for other in self._facts.values():
                    if fact_id in other.related_ids:
                        other.related_ids = [rid for rid in other.related_ids if rid != fact_id]
                    if fact_id in other.conflict_ids:
                        other.conflict_ids = [cid for cid in other.conflict_ids if cid != fact_id]
                self._append_history(
                    fact_id,
                    "deleted",
                    prev,
                    None,
                    reason=reason,
                    user_approved=user_approved,
                )
                if save:
                    self.save()
                return True
            return False

    def archive_fact(
        self,
        fact_id: str,
        reason: str = "Archived",
        user_approved: bool = True,
        save: bool = True,
    ) -> Optional[MemoryFact]:
        with self._lock:
            fact = self._facts.get(fact_id)
            if not fact:
                return None
            prev = fact.content_snapshot()
            fact.status = "archived"
            fact.enabled = False
            fact.updated_at = _now_iso()
            self._append_history(
                fact_id,
                "archived",
                prev,
                fact.content_snapshot(),
                reason=reason,
                user_approved=user_approved,
            )
            if save:
                self.save()
            return fact

    def restore_fact(
        self,
        fact_id: str,
        reason: str = "Restored from archive",
        user_approved: bool = True,
        save: bool = True,
    ) -> Optional[MemoryFact]:
        with self._lock:
            fact = self._facts.get(fact_id)
            if not fact:
                return None
            prev = fact.content_snapshot()
            fact.status = "current"
            fact.enabled = True
            fact.updated_at = _now_iso()
            self._append_history(
                fact_id,
                "restored",
                prev,
                fact.content_snapshot(),
                reason=reason,
                user_approved=user_approved,
            )
            if save:
                self.save()
            return fact

    def merge_facts(
        self,
        primary_id: str,
        secondary_ids: List[str],
        merged_key: Optional[str] = None,
        merged_value: Optional[str] = None,
        reason: str = "Merged duplicate memories",
        user_approved: bool = True,
        save: bool = True,
    ) -> Optional[MemoryFact]:
        """Merge secondary facts into primary_id while preserving history and metadata."""
        with self._lock:
            primary = self._facts.get(primary_id)
            if not primary:
                return None
            secondaries = [self._facts[sid] for sid in secondary_ids if sid != primary_id and sid in self._facts]
            if not secondaries:
                return primary

            prev_primary = primary.content_snapshot()

            if merged_key is not None and merged_key.strip():
                primary.key = merged_key.strip()
            if merged_value is not None and merged_value.strip():
                primary.value = merged_value.strip()
            else:
                # Preserve unique information from secondary values if not already present
                parts = [primary.value.strip()]
                seen_lower = {primary.value.strip().lower()}
                for sec in secondaries:
                    val = sec.value.strip()
                    if val and val.lower() not in seen_lower and val.lower() not in parts[0].lower():
                        parts.append(val)
                        seen_lower.add(val.lower())
                primary.value = "; ".join(parts)

            for sec in secondaries:
                primary.confidence = max(primary.confidence, sec.confidence)
                primary.importance = max(primary.importance, sec.importance)
                if sec.important:
                    primary.important = True
                if sec.exclude_from_optimization:
                    primary.exclude_from_optimization = True
                primary.access_count += sec.access_count
                if sec.created_at < primary.created_at:
                    primary.created_at = sec.created_at
                if sec.last_accessed_at and (
                    not primary.last_accessed_at or sec.last_accessed_at > primary.last_accessed_at
                ):
                    primary.last_accessed_at = sec.last_accessed_at
                if not primary.source_chat_id and sec.source_chat_id:
                    primary.source_chat_id = sec.source_chat_id

                sec_prev = sec.content_snapshot()
                del self._facts[sec.id]
                self._append_history(
                    sec.id,
                    "merged",
                    sec_prev,
                    {"merged_into": primary.id},
                    reason=f"Merged into {primary.id}: {reason}",
                    user_approved=user_approved,
                )

            primary.status = "current"
            primary.enabled = True
            primary.updated_at = _now_iso()
            primary.embedding = None
            secondary_set = {s.id for s in secondaries}
            primary.related_ids = [rid for rid in primary.related_ids if rid not in secondary_set]
            primary.conflict_ids = [cid for cid in primary.conflict_ids if cid not in secondary_set]

            self._append_history(
                primary.id,
                "merged",
                prev_primary,
                primary.content_snapshot(),
                reason=reason,
                user_approved=user_approved,
            )
            if save:
                self.save()
            return primary

    def resolve_conflict(
        self,
        keep_id: str,
        other_id: str,
        mode: str = "keep_one",
        context_note: str = "",
        user_approved: bool = True,
        save: bool = True,
    ) -> bool:
        """Resolve a contradiction between two memories ('keep_one' or 'keep_both')."""
        with self._lock:
            keep = self._facts.get(keep_id)
            other = self._facts.get(other_id)
            if not keep or not other:
                return False

            prev_keep = keep.content_snapshot()
            prev_other = other.content_snapshot()
            now = _now_iso()

            keep.conflict_ids = [cid for cid in keep.conflict_ids if cid != other_id]
            other.conflict_ids = [cid for cid in other.conflict_ids if cid != keep_id]
            keep.status = "current"
            keep.updated_at = now

            if mode == "keep_both":
                if context_note.strip():
                    other.value = f"{other.value} ({context_note.strip()})"
                    other.embedding = None
                if other_id not in keep.related_ids:
                    keep.related_ids.append(other_id)
                if keep_id not in other.related_ids:
                    other.related_ids.append(keep_id)
                other.status = "current"
                other.updated_at = now
                reason = "Resolved conflict by keeping both versions with context"
            else:
                other.status = "archived"
                other.enabled = False
                other.updated_at = now
                reason = f"Resolved conflict in favor of {keep_id}"

            self._append_history(
                keep.id,
                "conflict_resolved",
                prev_keep,
                keep.content_snapshot(),
                reason=reason,
                user_approved=user_approved,
            )
            self._append_history(
                other.id,
                "conflict_resolved",
                prev_other,
                other.content_snapshot(),
                reason=reason,
                user_approved=user_approved,
            )
            if save:
                self.save()
            return True

    def restore_version(self, history_id: str) -> Optional[MemoryFact]:
        """Restore a memory to its previous_content from a history entry."""
        with self._lock:
            entry = next((h for h in self._history if h.id == history_id), None)
            if not entry or not entry.previous_content:
                return None

            prev_data = entry.previous_content
            fact_id = entry.fact_id
            existing = self._facts.get(fact_id)
            current_snap = existing.content_snapshot() if existing else None

            restored = MemoryFact.from_dict({**prev_data, "id": fact_id, "updated_at": _now_iso()})
            self._facts[fact_id] = restored
            self._append_history(
                fact_id,
                "restored",
                current_snap,
                restored.content_snapshot(),
                reason=f"Restored version from history {history_id}",
                user_approved=True,
            )
            self.save()
            return restored

    def record_access(self, fact_ids: List[str], save: bool = False) -> None:
        """Record retrieval/usage of memories for relevance scoring."""
        with self._lock:
            now = _now_iso()
            changed = False
            for fid in fact_ids:
                fact = self._facts.get(fid)
                if fact:
                    fact.access_count += 1
                    fact.last_accessed_at = now
                    changed = True
            if changed and save:
                self.save()

    def get_fact(self, fact_id: str) -> Optional[MemoryFact]:
        with self._lock:
            return self._facts.get(fact_id)

    def get_all_facts(self) -> List[MemoryFact]:
        with self._lock:
            return sorted(self._facts.values(), key=lambda f: f.created_at, reverse=True)

    def get_active_facts(self) -> List[MemoryFact]:
        with self._lock:
            if not self._enabled:
                return []
            active = [f for f in self._facts.values() if f.enabled and f.status != "archived"]
            return sorted(
                active,
                key=lambda f: (1 if f.important else 0, f.relevance_score, f.created_at),
                reverse=True,
            )

    def search_facts(self, query: str) -> List[MemoryFact]:
        with self._lock:
            q = query.strip().lower()
            if not q:
                return self.get_all_facts()
            return [
                f
                for f in self.get_all_facts()
                if q in f.key.lower() or q in f.value.lower() or q in f.category.lower() or q in f.status.lower()
            ]

    def clear_all(self) -> None:
        with self._lock:
            for fid, fact in list(self._facts.items()):
                self._append_history(
                    fid,
                    "deleted",
                    fact.content_snapshot(),
                    None,
                    reason="Cleared all memory",
                    user_approved=True,
                )
            self._facts.clear()
            self.save()

    def export_memory(self) -> str:
        with self._lock:
            return json.dumps(
                {
                    "system_enabled": self._enabled,
                    "version": "2.0",
                    "last_optimization_at": self._last_optimization_at,
                    "facts": [f.to_dict() for f in self._facts.values()],
                    "history": [h.to_dict() for h in self._history[-MAX_HISTORY_ENTRIES:]],
                },
                indent=2,
            )

    def import_memory(self, json_str: str) -> int:
        with self._lock:
            imported = 0
            try:
                data = json.loads(json_str)
                facts_data = data.get("facts", [])
                for item in facts_data:
                    if not isinstance(item, dict):
                        continue
                    fact = MemoryFact.from_dict(item)
                    self._facts[fact.id] = fact
                    imported += 1
                self.save()
            except Exception:
                pass
            return imported

    def build_memory_context(self, max_chars: int = MAX_MEMORY_CONTEXT_CHARS, record_access: bool = True) -> str:
        """Format active memory facts into a concise system prompt injection block."""
        with self._lock:
            active = self.get_active_facts()
            if not active:
                return ""

            lines = ["[Persistent User Memory & Guidelines]"]
            current_len = len(lines[0])
            used_ids: List[str] = []

            for fact in active:
                line = f"• {fact.key}: {fact.value}"
                if current_len + len(line) + 1 > max_chars:
                    break
                lines.append(line)
                current_len += len(line) + 1
                used_ids.append(fact.id)

            if len(lines) <= 1:
                return ""

            if record_access and used_ids:
                self.record_access(used_ids, save=False)

            return "\n".join(lines)


# Singleton memory store
_global_store: Optional[MemoryStore] = None
_global_lock = threading.Lock()


def get_memory_store() -> MemoryStore:
    global _global_store
    with _global_lock:
        if _global_store is None:
            _global_store = MemoryStore()
        return _global_store


def extract_facts(user_message: str) -> List[Dict[str, str]]:
    """Extract explicit and implicit user facts and preferences from message text."""
    facts: List[Dict[str, str]] = []
    text = user_message.strip()

    # 1. Explicit triggers: "Remember that X", "Remember X", "Yaad rakhna ki X", "Yaad rakhna X"
    rem_patterns = [
        r"^(?:please\s+)?remember\s+(?:that\s+)?(.+)$",
        r"^(?:kripya\s+)?yaad\s+rakhna\s+(?:ki\s+)?(.+)$",
    ]
    for pattern in rem_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            fact_body = match.group(1).strip()
            key = "User Note"
            val = fact_body
            if " is " in fact_body:
                parts = fact_body.split(" is ", 1)
                key = parts[0].strip().title()
                val = parts[1].strip()
            elif " prefer " in fact_body:
                parts = fact_body.split(" prefer ", 1)
                key = "Preference"
                val = f"Prefers {parts[1].strip()}"
            facts.append({"category": "instruction", "key": key, "value": val})
            return facts

    # 2. Name triggers: "My name is X", "Mera naam X hai"
    name_patterns = [
        r"\bmy\s+name\s+is\s+([A-Z][a-zA-Z\s]{1,30})\b",
        r"\bmera\s+naam\s+([A-Z][a-zA-Z\s]{1,30})\s+hai\b",
    ]
    for pattern in name_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            name = match.group(1).strip()
            facts.append({"category": "personal", "key": "User Name", "value": name})

    # 3. Preference triggers: "I prefer X", "Mujhe X pasand hai"
    pref_match = re.search(r"\b(?:i\s+prefer|i\s+like)\s+([^.,;!\n]+)", text, re.IGNORECASE)
    if pref_match:
        pref = pref_match.group(1).strip()
        facts.append({"category": "preference", "key": "Preference", "value": pref})

    # 4. Tech Stack heuristic extraction
    tech_patterns = [
        (r"\b(python\s*3\.\d+|python)\b", "Tech Stack", "Python"),
        (r"\b(fastapi)\b", "Framework", "FastAPI"),
        (r"\b(django)\b", "Framework", "Django"),
        (r"\b(react(?:\.js)?)\b", "Frontend", "React"),
        (r"\b(pyside6|pyqt\d?)\b", "GUI Framework", "PySide6"),
        (r"\b(ollama)\b", "LLM Backend", "Ollama"),
        (r"\b(docker|kubernetes)\b", "DevOps", "Docker/K8s"),
    ]
    for pat, key, val in tech_patterns:
        if re.search(pat, text, re.IGNORECASE) and re.search(r"\b(i\s+use|we\s+use|working\s+with|stack|tech)\b", text, re.IGNORECASE):
            facts.append({"category": "tech_stack", "key": key, "value": val})

    return facts
