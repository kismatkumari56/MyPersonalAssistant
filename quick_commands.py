"""Quick command alias registry helper for Jugnu."""

from __future__ import annotations

import json
from pathlib import Path


class CommandAliasRegistry:
    """Manage custom slash-command aliases persisted to a JSON file."""

    def __init__(self, storage_path: str | Path = "command_aliases.json") -> None:
        self.storage_path = Path(storage_path)
        self.aliases: dict[str, str] = self._load()

    def _load(self) -> dict[str, str]:
        if not self.storage_path.exists():
            return {}
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except (OSError, json.JSONDecodeError):
            pass
        return {}

    def _save(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.storage_path.write_text(
            json.dumps(self.aliases, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    @staticmethod
    def _normalize_cmd(cmd: str) -> str:
        clean = (cmd or "").strip()
        if not clean:
            return ""
        return clean if clean.startswith("/") else f"/{clean}"

    def register(self, alias: str, target: str) -> dict[str, str]:
        """Register or update a command alias."""
        norm_alias = self._normalize_cmd(alias).lower()
        norm_target = self._normalize_cmd(target)
        if not norm_alias or not norm_target:
            raise ValueError("Both alias and target command must be non-empty")
        if norm_alias == norm_target.lower():
            raise ValueError("Alias cannot point to itself")
        self.aliases[norm_alias] = norm_target
        self._save()
        return {"alias": norm_alias, "target": norm_target}

    def resolve(self, line: str) -> str:
        """Expand a command line if its leading token matches a registered alias."""
        text = (line or "").strip()
        if not text:
            return ""
        parts = text.split(maxsplit=1)
        head = parts[0].lower()
        if head in self.aliases:
            target = self.aliases[head]
            return f"{target} {parts[1]}" if len(parts) > 1 else target
        return text

    def remove(self, alias: str) -> bool:
        """Remove an alias by name. Returns True if removed."""
        norm_alias = self._normalize_cmd(alias).lower()
        if norm_alias in self.aliases:
            del self.aliases[norm_alias]
            self._save()
            return True
        return False

    def list_aliases(self) -> dict[str, str]:
        """Return a sorted copy of all registered aliases."""
        return dict(sorted(self.aliases.items()))
