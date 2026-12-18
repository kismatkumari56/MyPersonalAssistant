"""Comprehensive tests for Adaptive Memory Management & Intelligent Optimization."""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from adaptive_memory import AdaptiveMemoryEngine, RelevanceWeights
from memory import MemoryFact, MemoryStore
from memory_dialog import MemoryManagerDialog

app = QApplication.instance() or QApplication([])


def _iso_days_ago(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()


@pytest.fixture
def store(tmp_path: Path) -> MemoryStore:
    return MemoryStore(file_path=tmp_path / "adaptive_memory.json")


def test_exact_duplicate_detection(store: MemoryStore) -> None:
    f1 = store.add_fact("preference", "Theme", "Dark mode with purple accent")
    f2 = store.add_fact("custom", "Theme", "dark mode with purple accent!")

    engine = AdaptiveMemoryEngine(store)
    groups = engine.detect_duplicates(store.get_all_facts(), use_embeddings=False)
    assert len(groups) == 1
    assert groups[0].match_type == "exact"
    assert set(groups[0].fact_ids) == {f1.id, f2.id}
    # Never auto-deletes
    assert len(store.get_all_facts()) == 2


def test_semantic_duplicate_detection_with_embeddings(store: MemoryStore) -> None:
    f1 = store.add_fact("preference", "Coding Style", "Prefers concise Python functions")
    f2 = store.add_fact("preference", "Style Note", "Likes short and clean Python functions")

    mock_client = MagicMock()
    # Return nearly identical unit vectors for semantic similarity
    mock_client.embed_batch.return_value = [
        [0.8, 0.6, 0.0],
        [0.81, 0.59, 0.0],
    ]
    engine = AdaptiveMemoryEngine(store, embedding_client=mock_client, semantic_threshold=0.78)
    groups = engine.detect_duplicates(store.get_all_facts(), use_embeddings=True)
    assert len(groups) == 1
    assert groups[0].match_type == "semantic"
    assert groups[0].similarity_score >= 0.95
    assert set(groups[0].fact_ids) == {f1.id, f2.id}


def test_outdated_memory_identification_and_important_protection(store: MemoryStore) -> None:
    # Expired explicit memory
    f_exp = store.add_fact("instruction", "Sprint Goal", "Finish auth refactor", expires_at=_iso_days_ago(2))
    # Temporary memory older than 7 days
    f_temp = store.add_fact("custom", "Temp Note", "Working on deployment today", is_temporary=True)
    store.update_fact(f_temp.id, updated_at=_iso_days_ago(15), created_at=_iso_days_ago(15), save=True)
    # Manually backdate updated_at since update_fact sets updated_at to now
    f_temp.updated_at = _iso_days_ago(15)
    f_temp.created_at = _iso_days_ago(15)

    # Old unused non-important preference (>90 days)
    f_old = store.add_fact("tech_stack", "Old Tool", "Used Gulp for bundling")
    f_old.created_at = _iso_days_ago(120)
    f_old.updated_at = _iso_days_ago(120)

    # Old but IMPORTANT core preference — must NOT be marked outdated
    f_imp = store.add_fact("preference", "Core Value", "Always write type-annotated Python", important=True)
    f_imp.created_at = _iso_days_ago(200)
    f_imp.updated_at = _iso_days_ago(200)
    store.save()

    engine = AdaptiveMemoryEngine(store)
    outdated_ids, _ = engine.classify_outdated(store.get_all_facts())
    assert f_exp.id in outdated_ids
    assert f_temp.id in outdated_ids
    assert f_old.id in outdated_ids
    assert f_imp.id not in outdated_ids


def test_contradiction_detection_preserves_both_versions(store: MemoryStore) -> None:
    f1 = store.add_fact("preference", "Preference", "User prefers Python for development")
    f1.updated_at = _iso_days_ago(10)
    f2 = store.add_fact("preference", "Dev Lang", "User now prefers Rust for development")
    store.save()

    engine = AdaptiveMemoryEngine(store)
    conflicts = engine.detect_contradictions(store.get_all_facts())
    assert len(conflicts) == 1
    cp = conflicts[0]
    assert {cp.fact_a_id, cp.fact_b_id} == {f1.id, f2.id}
    assert cp.suggested_winner_id == f2.id

    # Analyzing persists links and marks needs_review without overwriting either fact
    report = engine.analyze(use_embeddings=False)
    assert len(report.conflict_pairs) == 1
    assert store.get_fact(f1.id) is not None
    assert store.get_fact(f2.id) is not None
    assert f2.id in store.get_fact(f1.id).conflict_ids
    assert store.get_fact(f1.id).status == "needs_review"


def test_relevance_score_calculation_and_configurable_weights(store: MemoryStore) -> None:
    f_recent_freq = store.add_fact("tech_stack", "Primary", "FastAPI backend")
    store.record_access([f_recent_freq.id] * 10, save=True)

    f_old_imp = store.add_fact("personal", "User Name", "Alex", important=True)
    f_old_imp.created_at = _iso_days_ago(180)
    f_old_imp.updated_at = _iso_days_ago(180)

    weights = RelevanceWeights(recency=0.4, frequency=0.3, importance=0.2, confidence=0.05, category=0.05, contextual=0.0)
    engine = AdaptiveMemoryEngine(store, weights=weights)

    s_recent = engine.score_relevance(f_recent_freq)
    s_imp = engine.score_relevance(f_old_imp)
    assert 0.0 <= s_recent <= 100.0
    assert 0.0 <= s_imp <= 100.0
    assert s_recent > 55.0
    # Important long-term fact retains floor score
    assert s_imp >= weights.long_term_floor


def test_memory_merging_and_history_recovery(store: MemoryStore) -> None:
    f1 = store.add_fact("tech_stack", "Backend", "Python 3.12")
    f2 = store.add_fact("custom", "Backend Stack", "FastAPI with Pydantic")

    merged = store.merge_facts(
        primary_id=f1.id,
        secondary_ids=[f2.id],
        merged_key="Backend",
        merged_value="Python 3.12; FastAPI with Pydantic",
        reason="Merged backend details",
    )
    assert merged is not None
    assert merged.value == "Python 3.12; FastAPI with Pydantic"
    assert store.get_fact(f2.id) is None

    # History recorded and allows restoring primary to pre-merge version
    history = store.get_history(f1.id)
    merge_entry = next(h for h in history if h.change_type == "merged")
    restored = store.restore_version(merge_entry.id)
    assert restored is not None
    assert restored.value == "Python 3.12"


def test_manual_editing_archiving_restoration_and_deletion(store: MemoryStore) -> None:
    f = store.add_fact("preference", "Editor", "VS Code")
    store.update_fact(f.id, value="Neovim", reason="Switched editor")
    assert store.get_fact(f.id).value == "Neovim"

    # Archive excludes from active context
    store.archive_fact(f.id, reason="No longer needed")
    assert store.get_fact(f.id).status == "archived"
    assert "Neovim" not in store.build_memory_context()

    # Restore brings it back
    store.restore_fact(f.id, reason="Using again")
    assert store.get_fact(f.id).status == "current"
    assert "Neovim" in store.build_memory_context()

    # User-approved deletion removes fact but retains history for recovery
    assert store.delete_fact(f.id, reason="User confirmed delete", user_approved=True) is True
    assert store.get_fact(f.id) is None
    del_hist = next(h for h in store.get_history(f.id) if h.change_type == "deleted")
    recovered = store.restore_version(del_hist.id)
    assert recovered is not None
    assert recovered.value == "Neovim"


def test_optimization_failure_recovery_rolls_back(store: MemoryStore) -> None:
    f1 = store.add_fact("preference", "A", "Alpha")
    f2 = store.add_fact("preference", "B", "Alpha")

    engine = AdaptiveMemoryEngine(store)
    report = engine.analyze(use_embeddings=False)
    for rec in report.recommendations:
        rec.approved = True

    with patch.object(store, "set_last_optimization_at", side_effect=RuntimeError("Disk write failed")):
        result = engine.apply_recommendations(report.recommendations)

    assert result.rolled_back is True
    assert len(result.errors) == 1
    # Store remains intact without partial corruption
    assert store.get_fact(f1.id) is not None
    assert store.get_fact(f2.id) is not None


def test_backward_compatibility_with_legacy_v1_and_malformed_entries(tmp_path: Path) -> None:
    mem_file = tmp_path / "legacy_mem.json"
    legacy_payload = {
        "system_enabled": True,
        "version": "1.0",
        "facts": [
            {
                "id": "legacy1",
                "category": "personal",
                "key": "User Name",
                "value": "Pratik",
                "created_at": "2025-01-01T00:00:00+00:00",
                "enabled": True,
            },
            "corrupted-string-entry",
            {"id": "empty_one", "key": "", "value": ""},
        ],
    }
    mem_file.write_text(json.dumps(legacy_payload), encoding="utf-8")

    loaded = MemoryStore(file_path=mem_file)
    facts = loaded.get_all_facts()
    assert len(facts) == 1
    assert facts[0].id == "legacy1"
    assert facts[0].status == "current"
    assert facts[0].updated_at == "2025-01-01T00:00:00+00:00"
    assert "User Name: Pratik" in loaded.build_memory_context()


def test_large_memory_collection_performance(store: MemoryStore) -> None:
    # Seed 300 memories directly
    for i in range(300):
        store.add_fact("custom", f"Key_{i}", f"Unique preference value number {i} for workflow")

    engine = AdaptiveMemoryEngine(store)
    start = time.perf_counter()
    report = engine.analyze(use_embeddings=False)
    elapsed = time.perf_counter() - start

    assert report.analyzed_count == 300
    assert elapsed < 5.0


def test_dashboard_ui_filters_details_and_optimization_workflow(store: MemoryStore, qtbot) -> None:
    f1 = store.add_fact("preference", "Lang", "User prefers Python")
    f2 = store.add_fact("preference", "Lang2", "User now prefers Rust")
    f3 = store.add_fact("custom", "Old", "Temporary note today", is_temporary=True)
    store.archive_fact(f3.id)

    dlg = MemoryManagerDialog(store=store)
    qtbot.addWidget(dlg)

    assert "Total: 3" in dlg.lbl_total.text()
    assert dlg.table.rowCount() == 3

    # Filter to Archived
    dlg.filter_combo.setCurrentText("Archived")
    assert dlg.table.rowCount() == 1

    # Filter back to All and select first row
    dlg.filter_combo.setCurrentText("All Memories")
    dlg.table.selectRow(0)
    assert dlg.detail_content_lbl.text() != "Select a memory from the table to inspect details."

    # Run background optimization workflow
    with qtbot.waitSignal(dlg._worker.finished_report if dlg._worker else dlg.memory_updated, timeout=5000) if False else patch.object(
        QMessageBox, "information"
    ):
        dlg._on_start_optimization()
        qtbot.waitUntil(lambda: dlg._latest_report is not None and not (dlg._worker and dlg._worker.isRunning()), timeout=5000)
        assert dlg.stack.currentIndex() == 1
        assert dlg.rec_table.rowCount() >= 1

        # Approve all and apply
        dlg._set_all_recommendations(True)
        dlg._on_apply_optimization()
        assert dlg.stack.currentIndex() == 0
        assert store.last_optimization_at is not None

    dlg.close()
