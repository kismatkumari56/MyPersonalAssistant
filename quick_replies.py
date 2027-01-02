"""Canned quick-reply snippets & category filter helper for Jugnu."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any


class QuickReplyManager:
    """Manage categorized quick-reply snippets persisted to a JSON file."""

    def __init__(self, storage_path: str | Path = "quick_replies.json") -> None:
        self.storage_path = Path(storage_path)
        self.items: list[dict[str, Any]] = self._load()

    def _load(self) -> list[dict[str, Any]]:
        if not self.storage_path.exists():
            return []
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, json.JSONDecodeError):
            return []

    def _save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(
            json.dumps(self.items, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    def add_reply(self, title: str, text: str, category: str = "general") -> dict[str, Any]:
        """Add and persist a new quick-reply snippet."""
        clean_title = (title or "").strip()
        clean_text = (text or "").strip()
        if not clean_title or not clean_text:
            raise ValueError("Both title and text must be non-empty")

        entry = {
            "id": uuid.uuid4().hex[:8],
            "title": clean_title,
            "text": clean_text,
            "category": (category or "general").strip().lower() or "general",
        }
        self.items.append(entry)
        self._save()
        return entry

    def list_replies(self, category: str | None = None) -> list[dict[str, Any]]:
        """Return all quick-replies, optionally filtered by category."""
        if category and category.strip():
            target = category.strip().lower()
            return [r for r in self.items if r.get("category") == target]
        return list(self.items)

    def search_replies(self, query: str) -> list[dict[str, Any]]:
        """Search quick-replies case-insensitively across title, text, and category."""
        q = (query or "").strip().lower()
        if not q:
            return list(self.items)
        return [
            r
            for r in self.items
            if q in r.get("title", "").lower()
            or q in r.get("text", "").lower()
            or q in r.get("category", "").lower()
        ]

    def delete_reply(self, reply_id: str) -> bool:
        """Delete a quick-reply by ID. Returns True if deleted."""
        before = len(self.items)
        self.items = [r for r in self.items if r.get("id") != reply_id]
        if len(self.items) < before:
            self._save()
            return True
        return False
