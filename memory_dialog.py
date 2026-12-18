"""
Adaptive Memory Management Dashboard — PySide6 Desktop HUD (Issue #65 & Adaptive Memory).

Provides a full memory management dashboard integrated with JUGNU's PySide6 UI:
- Overview metrics (total, active, outdated, duplicate groups, conflicts, last optimization)
- Searchable & filterable Memory Explorer
- Memory Details, Related/Conflicting links, and Version History & Recovery
- Non-blocking background Intelligent Optimization Workflow with user review & approval
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from adaptive_memory import (
    AdaptiveMemoryEngine,
    OptimizationRecommendation,
    OptimizationReport,
)
from memory import MemoryFact, MemoryStore, get_memory_store


def _fmt_date(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(iso_str)[:16]


class OptimizationWorker(QThread):
    """Background worker running AdaptiveMemoryEngine.analyze() off the UI thread."""

    progress = Signal(int, str)
    finished_report = Signal(object)
    failed = Signal(str)

    def __init__(self, engine: AdaptiveMemoryEngine, use_embeddings: bool = True):
        super().__init__()
        self.engine = engine
        self.use_embeddings = use_embeddings
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            report = self.engine.analyze(
                use_embeddings=self.use_embeddings,
                progress_callback=lambda pct, msg: self.progress.emit(pct, msg),
                cancel_check=lambda: self._cancelled,
                persist_metadata=True,
            )
            self.finished_report.emit(report)
        except Exception as exc:
            self.failed.emit(str(exc))


class EditMemoryDialog(QDialog):
    """Modal dialog for editing an existing memory fact."""

    def __init__(self, fact: MemoryFact, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Edit Memory")
        self.resize(480, 320)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.cat_combo = QComboBox()
        self.cat_combo.addItems(["preference", "tech_stack", "personal", "instruction", "custom"])
        idx = self.cat_combo.findText(fact.category)
        if idx >= 0:
            self.cat_combo.setCurrentIndex(idx)
        form.addRow("Category:", self.cat_combo)

        self.key_edit = QLineEdit(fact.key)
        form.addRow("Key:", self.key_edit)

        self.value_edit = QPlainTextEdit(fact.value)
        self.value_edit.setMaximumHeight(100)
        form.addRow("Value:", self.value_edit)

        self.important_chk = QCheckBox("Mark as Important (protect from aging out)")
        self.important_chk.setChecked(fact.important)
        form.addRow("", self.important_chk)

        self.exclude_chk = QCheckBox("Exclude from Automatic Optimization")
        self.exclude_chk.setChecked(fact.exclude_from_optimization)
        form.addRow("", self.exclude_chk)

        self.temp_chk = QCheckBox("Temporary / time-sensitive memory")
        self.temp_chk.setChecked(fact.is_temporary)
        form.addRow("", self.temp_chk)

        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> Dict[str, object]:
        return {
            "category": self.cat_combo.currentText(),
            "key": self.key_edit.text().strip(),
            "value": self.value_edit.toPlainText().strip(),
            "important": self.important_chk.isChecked(),
            "exclude_from_optimization": self.exclude_chk.isChecked(),
            "is_temporary": self.temp_chk.isChecked(),
        }


class ConflictResolutionDialog(QDialog):
    """Side-by-side conflict resolution dialog displaying both versions, timestamps, and confidence."""

    def __init__(self, fact_a: MemoryFact, fact_b: MemoryFact, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.fact_a = fact_a
        self.fact_b = fact_b
        self.setWindowTitle("Resolve Conflicting Memories")
        self.resize(580, 380)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Two memories contain conflicting information. Choose how to resolve:"))

        # Version A
        box_a = QGroupBox(f"Version A — {fact_a.key} (Updated: {_fmt_date(fact_a.updated_at)}, Confidence: {fact_a.confidence:.0%})")
        la = QVBoxLayout(box_a)
        la.addWidget(QLabel(f"[{fact_a.category}] {fact_a.value}"))
        layout.addWidget(box_a)

        # Version B
        box_b = QGroupBox(f"Version B — {fact_b.key} (Updated: {_fmt_date(fact_b.updated_at)}, Confidence: {fact_b.confidence:.0%})")
        lb = QVBoxLayout(box_b)
        lb.addWidget(QLabel(f"[{fact_b.category}] {fact_b.value}"))
        layout.addWidget(box_b)

        # Options
        self.radio_a = QRadioButton("Keep Version A (archive Version B)")
        self.radio_b = QRadioButton("Keep Version B (archive Version A)")
        self.radio_both = QRadioButton("Preserve Both with Context")
        if fact_b.updated_at >= fact_a.updated_at:
            self.radio_b.setChecked(True)
        else:
            self.radio_a.setChecked(True)

        layout.addWidget(self.radio_a)
        layout.addWidget(self.radio_b)
        layout.addWidget(self.radio_both)

        self.context_input = QLineEdit()
        self.context_input.setPlaceholderText("Optional context note when keeping both (e.g., 'for legacy projects')")
        layout.addWidget(self.context_input)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def resolution(self) -> tuple[str, str, str, str]:
        """Return (mode, keep_id, other_id, context_note)."""
        if self.radio_both.isChecked():
            return "keep_both", self.fact_a.id, self.fact_b.id, self.context_input.text().strip()
        if self.radio_a.isChecked():
            return "keep_one", self.fact_a.id, self.fact_b.id, ""
        return "keep_one", self.fact_b.id, self.fact_a.id, ""


class MergeMemoriesDialog(QDialog):
    """Dialog to review and customize merged key/value before merging duplicate memories."""

    def __init__(self, primary: MemoryFact, secondaries: List[MemoryFact], parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Merge Duplicate Memories")
        self.resize(520, 320)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Merging {len(secondaries) + 1} related memories into one:"))

        parts = [primary.value.strip()]
        seen = {primary.value.strip().lower()}
        for sec in secondaries:
            v = sec.value.strip()
            if v and v.lower() not in seen and v.lower() not in parts[0].lower():
                parts.append(v)
                seen.add(v.lower())

        form = QFormLayout()
        self.key_edit = QLineEdit(primary.key)
        form.addRow("Merged Key:", self.key_edit)

        self.val_edit = QPlainTextEdit("; ".join(parts))
        self.val_edit.setMaximumHeight(110)
        form.addRow("Merged Value:", self.val_edit)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def merged_content(self) -> tuple[str, str]:
        return self.key_edit.text().strip(), self.val_edit.toPlainText().strip()


class MemoryManagerDialog(QDialog):
    """Adaptive Memory Management Dashboard for JUGNU."""

    memory_updated = Signal()

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        store: Optional[MemoryStore] = None,
        engine: Optional[AdaptiveMemoryEngine] = None,
    ):
        super().__init__(parent)
        self.store = store or get_memory_store()
        self.engine = engine or AdaptiveMemoryEngine(self.store)
        self._selected_fact_id: Optional[str] = None
        self._worker: Optional[OptimizationWorker] = None
        self._latest_report: Optional[OptimizationReport] = None
        self._rec_checkboxes: List[tuple[OptimizationRecommendation, QCheckBox]] = []

        self.setWindowTitle("🧠 Adaptive Memory Management Dashboard")
        self.resize(1060, 680)

        self._setup_ui()
        self._refresh_all()

    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(10)

        # Top Bar: Master Toggle + Optimize Action
        top_bar = QHBoxLayout()
        self.master_toggle = QCheckBox("Enable Persistent Memory")
        self.master_toggle.setChecked(self.store.is_enabled())
        self.master_toggle.toggled.connect(self._on_master_toggle)
        top_bar.addWidget(self.master_toggle)

        top_bar.addStretch()

        self.optimize_btn = QPushButton("✨ Optimize Memory")
        self.optimize_btn.setCursor(Qt.PointingHandCursor)
        self.optimize_btn.clicked.connect(self._on_start_optimization)
        top_bar.addWidget(self.optimize_btn)
        root.addLayout(top_bar)

        # Overview Metrics Strip
        overview_box = QGroupBox("Memory Overview")
        overview_layout = QHBoxLayout(overview_box)
        self.lbl_total = QLabel("Total: 0")
        self.lbl_active = QLabel("Active: 0")
        self.lbl_outdated = QLabel("Outdated: 0")
        self.lbl_dups = QLabel("Duplicate Groups: 0")
        self.lbl_conflicts = QLabel("Conflicts: 0")
        self.lbl_last_opt = QLabel("Last Optimization: Never")
        for lbl in (
            self.lbl_total,
            self.lbl_active,
            self.lbl_outdated,
            self.lbl_dups,
            self.lbl_conflicts,
            self.lbl_last_opt,
        ):
            lbl.setProperty("variant", "field")
            overview_layout.addWidget(lbl)
        overview_layout.addStretch()
        root.addWidget(overview_box)

        # Stacked Widget: Page 0 = Explorer + Details, Page 1 = Optimization Progress & Review
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        # --- PAGE 0: Explorer & Details ---
        explorer_page = QWidget()
        exp_layout = QVBoxLayout(explorer_page)
        exp_layout.setContentsMargins(0, 0, 0, 0)

        # Search + Filter bar
        filter_bar = QHBoxLayout()
        filter_bar.addWidget(QLabel("🔍 Search:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter memories by key, value, category, or status...")
        self.search_input.textChanged.connect(self._on_search_changed)
        filter_bar.addWidget(self.search_input, 1)

        filter_bar.addWidget(QLabel("Filter:"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItems([
            "All Memories",
            "Current",
            "Potentially Outdated",
            "Needs Review",
            "Archived",
            "Duplicates",
            "Conflicts",
        ])
        self.filter_combo.currentIndexChanged.connect(self._refresh_facts)
        filter_bar.addWidget(self.filter_combo)
        exp_layout.addLayout(filter_bar)

        # Main Splitter: Left = Table, Right = Details & History
        splitter = QSplitter(Qt.Horizontal)

        # Left Pane: Table
        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels([
            "Active",
            "Category",
            "Key",
            "Value",
            "Relevance",
            "Confidence",
            "Status",
            "Updated",
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_table_selection_changed)
        left_layout.addWidget(self.table)

        # Quick Add Bar
        add_box = QGroupBox("➕ Add New Memory")
        add_layout = QHBoxLayout(add_box)
        self.cat_combo = QComboBox()
        self.cat_combo.addItems(["preference", "tech_stack", "personal", "instruction", "custom"])
        add_layout.addWidget(self.cat_combo)

        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("Key (e.g. Language, Tone)")
        add_layout.addWidget(self.key_input)

        self.val_input = QLineEdit()
        self.val_input.setPlaceholderText("Value (e.g. Python 3.12, Concise)")
        add_layout.addWidget(self.val_input, 1)

        self.add_btn = QPushButton("Add Fact")
        self.add_btn.clicked.connect(self._on_add_fact)
        add_layout.addWidget(self.add_btn)
        left_layout.addWidget(add_box)

        splitter.addWidget(left_widget)

        # Right Pane: Memory Details & History
        details_box = QGroupBox("Memory Details & History")
        details_layout = QVBoxLayout(details_box)

        self.detail_content_lbl = QLabel("Select a memory from the table to inspect details.")
        self.detail_content_lbl.setWordWrap(True)
        details_layout.addWidget(self.detail_content_lbl)

        self.detail_meta_lbl = QLabel("")
        self.detail_meta_lbl.setWordWrap(True)
        details_layout.addWidget(self.detail_meta_lbl)

        self.detail_rel_lbl = QLabel("")
        self.detail_rel_lbl.setWordWrap(True)
        details_layout.addWidget(self.detail_rel_lbl)

        # Action Buttons Grid
        act_row1 = QHBoxLayout()
        self.btn_edit = QPushButton("Edit")
        self.btn_edit.clicked.connect(self._on_edit_selected)
        self.btn_archive = QPushButton("Archive")
        self.btn_archive.clicked.connect(self._on_archive_or_restore_selected)
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setProperty("variant", "danger")
        self.btn_delete.clicked.connect(self._on_delete_selected)
        act_row1.addWidget(self.btn_edit)
        act_row1.addWidget(self.btn_archive)
        act_row1.addWidget(self.btn_delete)
        details_layout.addLayout(act_row1)

        act_row2 = QHBoxLayout()
        self.btn_important = QPushButton("★ Important")
        self.btn_important.clicked.connect(self._on_toggle_important)
        self.btn_exclude = QPushButton("Exclude Opt.")
        self.btn_exclude.clicked.connect(self._on_toggle_exclude)
        self.btn_merge = QPushButton("Merge Duplicates")
        self.btn_merge.clicked.connect(self._on_merge_selected)
        self.btn_resolve = QPushButton("Resolve Conflict")
        self.btn_resolve.clicked.connect(self._on_resolve_selected)
        act_row2.addWidget(self.btn_important)
        act_row2.addWidget(self.btn_exclude)
        act_row2.addWidget(self.btn_merge)
        act_row2.addWidget(self.btn_resolve)
        details_layout.addLayout(act_row2)

        # History List
        details_layout.addWidget(QLabel("Change History:"))
        self.history_list = QListWidget()
        details_layout.addWidget(self.history_list, 1)

        self.btn_restore_ver = QPushButton("↩ Restore Selected Version")
        self.btn_restore_ver.clicked.connect(self._on_restore_history_version)
        details_layout.addWidget(self.btn_restore_ver)

        splitter.addWidget(details_box)
        splitter.setSizes([660, 360])
        exp_layout.addWidget(splitter, 1)
        self.stack.addWidget(explorer_page)

        # --- PAGE 1: Optimization Workflow & Review ---
        opt_page = QWidget()
        opt_layout = QVBoxLayout(opt_page)
        opt_layout.setContentsMargins(0, 0, 0, 0)

        self.opt_status_lbl = QLabel("Ready to analyze memories.")
        opt_layout.addWidget(self.opt_status_lbl)

        self.opt_progress = QProgressBar()
        self.opt_progress.setRange(0, 100)
        opt_layout.addWidget(self.opt_progress)

        self.opt_summary_lbl = QLabel("")
        self.opt_summary_lbl.setWordWrap(True)
        opt_layout.addWidget(self.opt_summary_lbl)

        self.rec_table = QTableWidget()
        self.rec_table.setColumnCount(4)
        self.rec_table.setHorizontalHeaderLabels(["Approve", "Action", "Summary", "Reason"])
        self.rec_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.rec_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.rec_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.rec_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        opt_layout.addWidget(self.rec_table, 1)

        opt_btns = QHBoxLayout()
        self.btn_cancel_opt = QPushButton("Cancel Analysis")
        self.btn_cancel_opt.clicked.connect(self._on_cancel_optimization)
        opt_btns.addWidget(self.btn_cancel_opt)

        self.btn_back_explorer = QPushButton("← Back to Explorer")
        self.btn_back_explorer.clicked.connect(lambda: self.stack.setCurrentIndex(0))
        opt_btns.addWidget(self.btn_back_explorer)

        opt_btns.addStretch()

        self.btn_approve_all = QPushButton("Approve All")
        self.btn_approve_all.clicked.connect(lambda: self._set_all_recommendations(True))
        opt_btns.addWidget(self.btn_approve_all)

        self.btn_reject_all = QPushButton("Reject All")
        self.btn_reject_all.clicked.connect(lambda: self._set_all_recommendations(False))
        opt_btns.addWidget(self.btn_reject_all)

        self.btn_apply_opt = QPushButton("Apply Approved Changes")
        self.btn_apply_opt.clicked.connect(self._on_apply_optimization)
        opt_btns.addWidget(self.btn_apply_opt)

        opt_layout.addLayout(opt_btns)
        self.stack.addWidget(opt_page)

        # Bottom Bar
        bottom = QHBoxLayout()
        self.clear_btn = QPushButton("🗑️ Clear All Memory")
        self.clear_btn.setProperty("variant", "danger")
        self.clear_btn.clicked.connect(self._on_clear_all)
        bottom.addWidget(self.clear_btn)

        self.export_btn = QPushButton("📤 Export JSON")
        self.export_btn.clicked.connect(self._on_export)
        bottom.addWidget(self.export_btn)

        self.import_btn = QPushButton("📥 Import JSON")
        self.import_btn.clicked.connect(self._on_import)
        bottom.addWidget(self.import_btn)

        bottom.addStretch()

        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.accept)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

    # ---------- Refresh & Filtering ----------

    def _refresh_all(self) -> None:
        self._refresh_overview()
        self._refresh_facts()
        self._refresh_details()

    def _refresh_overview(self) -> None:
        facts = self.store.get_all_facts()
        total = len(facts)
        active = sum(1 for f in facts if f.enabled and f.status != "archived")
        outdated = sum(1 for f in facts if f.status == "potentially_outdated")
        conflicts = sum(1 for f in facts if f.conflict_ids)
        dup_groups = len(self.engine.detect_duplicates(facts, use_embeddings=False))
        last_opt = _fmt_date(self.store.last_optimization_at) if self.store.last_optimization_at else "Never"

        self.lbl_total.setText(f"Total: {total}")
        self.lbl_active.setText(f"Active: {active}")
        self.lbl_outdated.setText(f"Outdated: {outdated}")
        self.lbl_dups.setText(f"Duplicate Groups: {dup_groups}")
        self.lbl_conflicts.setText(f"Conflicts: {conflicts}")
        self.lbl_last_opt.setText(f"Last Optimization: {last_opt}")

    def _filtered_facts(self) -> List[MemoryFact]:
        query = self.search_input.text()
        facts = self.store.search_facts(query)
        mode = self.filter_combo.currentText()
        if mode == "Current":
            return [f for f in facts if f.status == "current"]
        if mode == "Potentially Outdated":
            return [f for f in facts if f.status == "potentially_outdated"]
        if mode == "Needs Review":
            return [f for f in facts if f.status == "needs_review"]
        if mode == "Archived":
            return [f for f in facts if f.status == "archived"]
        if mode == "Duplicates":
            dup_ids = {
                fid
                for dg in self.engine.detect_duplicates(facts, use_embeddings=False)
                for fid in dg.fact_ids
            }
            return [f for f in facts if f.id in dup_ids]
        if mode == "Conflicts":
            return [f for f in facts if f.conflict_ids]
        return facts

    def _refresh_facts(self) -> None:
        facts = self._filtered_facts()
        self.table.blockSignals(True)
        self.table.setRowCount(len(facts))
        for row, fact in enumerate(facts):
            chk = QCheckBox()
            chk.setChecked(fact.enabled)
            chk.toggled.connect(lambda checked, fid=fact.id: self._on_fact_toggled(fid, checked))
            chk_widget = QWidget()
            chk_layout = QHBoxLayout(chk_widget)
            chk_layout.addWidget(chk)
            chk_layout.setAlignment(Qt.AlignCenter)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            self.table.setCellWidget(row, 0, chk_widget)

            cat_item = QTableWidgetItem(fact.category)
            cat_item.setData(Qt.UserRole, fact.id)
            self.table.setItem(row, 1, cat_item)

            key_prefix = "★ " if fact.important else ""
            self.table.setItem(row, 2, QTableWidgetItem(f"{key_prefix}{fact.key}"))
            self.table.setItem(row, 3, QTableWidgetItem(fact.value))
            self.table.setItem(row, 4, QTableWidgetItem(f"{fact.relevance_score:.0f}/100"))
            self.table.setItem(row, 5, QTableWidgetItem(f"{fact.confidence:.0%}"))
            self.table.setItem(row, 6, QTableWidgetItem(fact.status))
            self.table.setItem(row, 7, QTableWidgetItem(_fmt_date(fact.updated_at)))
        self.table.blockSignals(False)

    def _on_table_selection_changed(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            self._selected_fact_id = None
        else:
            item = self.table.item(row, 1)
            self._selected_fact_id = item.data(Qt.UserRole) if item else None
        self._refresh_details()

    def _refresh_details(self) -> None:
        fact = self.store.get_fact(self._selected_fact_id) if self._selected_fact_id else None
        has_sel = fact is not None
        for btn in (self.btn_edit, self.btn_archive, self.btn_delete, self.btn_important, self.btn_exclude):
            btn.setEnabled(has_sel)
        self.btn_merge.setEnabled(bool(fact and fact.related_ids))
        self.btn_resolve.setEnabled(bool(fact and fact.conflict_ids))

        self.history_list.clear()
        self.btn_restore_ver.setEnabled(False)

        if not fact:
            self.detail_content_lbl.setText("Select a memory from the table to inspect details.")
            self.detail_meta_lbl.setText("")
            self.detail_rel_lbl.setText("")
            self.btn_archive.setText("Archive")
            return

        self.detail_content_lbl.setText(f"[{fact.category}] {fact.key}: {fact.value}")
        flags = []
        if fact.important:
            flags.append("Important")
        if fact.exclude_from_optimization:
            flags.append("Excluded from Opt")
        if fact.is_temporary:
            flags.append("Temporary")
        flag_str = ", ".join(flags) if flags else "Standard"

        self.detail_meta_lbl.setText(
            f"Status: {fact.status} | Relevance: {fact.relevance_score:.1f}/100 | "
            f"Confidence: {fact.confidence:.0%} | Accesses: {fact.access_count}\n"
            f"Created: {_fmt_date(fact.created_at)} | Updated: {_fmt_date(fact.updated_at)} | "
            f"Source: {fact.source_chat_id or 'Manual'} | Flags: {flag_str}"
        )

        rel_lines = []
        if fact.conflict_ids:
            rel_lines.append(f"⚠ Conflicts with {len(fact.conflict_ids)} memory(s): {', '.join(fact.conflict_ids)}")
        if fact.related_ids:
            rel_lines.append(f"🔗 Related memories: {', '.join(fact.related_ids)}")
        self.detail_rel_lbl.setText("\n".join(rel_lines))

        self.btn_archive.setText("Restore" if fact.status == "archived" else "Archive")
        self.btn_important.setText("★ Unmark Important" if fact.important else "★ Mark Important")
        self.btn_exclude.setText("Include in Opt." if fact.exclude_from_optimization else "Exclude Opt.")

        history = self.store.get_history(fact.id)
        for h in history:
            label = f"[{_fmt_date(h.timestamp)}] {h.change_type}: {h.reason}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, h.id)
            item.setData(Qt.UserRole + 1, h.previous_content is not None)
            self.history_list.addItem(item)
        if history:
            self.btn_restore_ver.setEnabled(True)

    # ---------- CRUD & Actions ----------

    def _on_master_toggle(self, enabled: bool) -> None:
        self.store.set_enabled(enabled)
        self.memory_updated.emit()

    def _on_search_changed(self, _text: str) -> None:
        self._refresh_facts()

    def _on_fact_toggled(self, fact_id: str, enabled: bool) -> None:
        self.store.update_fact(fact_id, enabled=enabled, reason="Toggled enabled state")
        self._refresh_overview()
        self.memory_updated.emit()

    def _on_add_fact(self) -> None:
        key = self.key_input.text().strip()
        val = self.val_input.text().strip()
        if not key or not val:
            return
        cat = self.cat_combo.currentText()
        fact = self.store.add_fact(category=cat, key=key, value=val)
        self._selected_fact_id = fact.id
        self.key_input.clear()
        self.val_input.clear()
        self._refresh_all()
        self.memory_updated.emit()

    def _on_edit_selected(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact:
            return
        dlg = EditMemoryDialog(fact, self)
        if dlg.exec() == QDialog.Accepted:
            vals = dlg.values()
            if not vals["key"] or not vals["value"]:
                QMessageBox.warning(self, "Invalid Input", "Key and Value cannot be empty.")
                return
            self.store.update_fact(fact.id, reason="Edited via dashboard", user_approved=True, **vals)
            self._refresh_all()
            self.memory_updated.emit()

    def _on_archive_or_restore_selected(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact:
            return
        if fact.status == "archived":
            self.store.restore_fact(fact.id, reason="Restored by user")
        else:
            self.store.archive_fact(fact.id, reason="Archived by user")
        self._refresh_all()
        self.memory_updated.emit()

    def _on_delete_selected(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact:
            return
        reply = QMessageBox.question(
            self,
            "Delete Memory",
            f"Permanently delete memory '{fact.key}: {fact.value}'?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.store.delete_fact(fact.id, reason="Deleted by user", user_approved=True)
            self._selected_fact_id = None
            self._refresh_all()
            self.memory_updated.emit()

    def _on_toggle_important(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact:
            return
        new_imp = not fact.important
        self.store.update_fact(
            fact.id,
            important=new_imp,
            importance=0.95 if new_imp else 0.5,
            reason="Toggled important flag",
        )
        self._refresh_all()
        self.memory_updated.emit()

    def _on_toggle_exclude(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact:
            return
        self.store.update_fact(
            fact.id,
            exclude_from_optimization=not fact.exclude_from_optimization,
            reason="Toggled optimization exclusion",
        )
        self._refresh_all()

    def _on_merge_selected(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact or not fact.related_ids:
            return
        secondaries = [self.store.get_fact(rid) for rid in fact.related_ids]
        secondaries = [s for s in secondaries if s is not None]
        if not secondaries:
            return
        dlg = MergeMemoriesDialog(fact, secondaries, self)
        if dlg.exec() == QDialog.Accepted:
            m_key, m_val = dlg.merged_content()
            self.store.merge_facts(
                primary_id=fact.id,
                secondary_ids=[s.id for s in secondaries],
                merged_key=m_key,
                merged_value=m_val,
                reason="Manual duplicate merge",
                user_approved=True,
            )
            self._refresh_all()
            self.memory_updated.emit()

    def _on_resolve_selected(self) -> None:
        if not self._selected_fact_id:
            return
        fact = self.store.get_fact(self._selected_fact_id)
        if not fact or not fact.conflict_ids:
            return
        other = self.store.get_fact(fact.conflict_ids[0])
        if not other:
            return
        dlg = ConflictResolutionDialog(fact, other, self)
        if dlg.exec() == QDialog.Accepted:
            mode, keep_id, other_id, note = dlg.resolution()
            self.store.resolve_conflict(keep_id, other_id, mode=mode, context_note=note, user_approved=True)
            self._refresh_all()
            self.memory_updated.emit()

    def _on_restore_history_version(self) -> None:
        item = self.history_list.currentItem()
        if not item:
            QMessageBox.information(self, "Restore Version", "Select a history entry to restore.")
            return
        hist_id = item.data(Qt.UserRole)
        has_prev = item.data(Qt.UserRole + 1)
        if not has_prev:
            QMessageBox.information(self, "Restore Version", "This history entry has no previous version to restore.")
            return
        restored = self.store.restore_version(hist_id)
        if restored:
            self._selected_fact_id = restored.id
            self._refresh_all()
            self.memory_updated.emit()

    def _on_clear_all(self) -> None:
        reply = QMessageBox.question(
            self,
            "Clear Memory",
            "Are you sure you want to permanently delete all stored memory facts?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.store.clear_all()
            self._selected_fact_id = None
            self._refresh_all()
            self.memory_updated.emit()

    def _on_export(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Memory", "jugnu_memory_export.json", "JSON (*.json)")
        if file_path:
            with open(file_path, "w", encoding="utf-8") as f:
                f.write(self.store.export_memory())
            QMessageBox.information(self, "Exported", "Memory facts exported successfully.")

    def _on_import(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "Import Memory", "", "JSON (*.json)")
        if file_path:
            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    count = self.store.import_memory(f.read())
                self._refresh_all()
                self.memory_updated.emit()
                QMessageBox.information(self, "Imported", f"Successfully imported {count} facts.")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to import memory: {e}")

    # ---------- Intelligent Optimization Workflow ----------

    def _on_start_optimization(self) -> None:
        if self._worker and self._worker.isRunning():
            return
        self.stack.setCurrentIndex(1)
        self.opt_progress.setValue(0)
        self.opt_status_lbl.setText("Starting background memory analysis...")
        self.opt_summary_lbl.setText("")
        self.rec_table.setRowCount(0)
        self._rec_checkboxes.clear()
        self.btn_cancel_opt.setEnabled(True)
        self.btn_apply_opt.setEnabled(False)
        self.optimize_btn.setEnabled(False)

        self._worker = OptimizationWorker(self.engine, use_embeddings=True)
        self._worker.progress.connect(self._on_opt_progress)
        self._worker.finished_report.connect(self._on_opt_finished)
        self._worker.failed.connect(self._on_opt_failed)
        self._worker.start()

    def _on_cancel_optimization(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self.opt_status_lbl.setText("Cancelling analysis...")
            self.btn_cancel_opt.setEnabled(False)

    def _on_opt_progress(self, pct: int, msg: str) -> None:
        self.opt_progress.setValue(pct)
        self.opt_status_lbl.setText(msg)

    def _on_opt_failed(self, err: str) -> None:
        self.optimize_btn.setEnabled(True)
        self.btn_cancel_opt.setEnabled(False)
        self.opt_status_lbl.setText(f"Optimization analysis failed: {err}")
        QMessageBox.critical(self, "Optimization Error", err)

    def _on_opt_finished(self, report: OptimizationReport) -> None:
        self.optimize_btn.setEnabled(True)
        self.btn_cancel_opt.setEnabled(False)
        self._latest_report = report

        if report.cancelled:
            self.opt_status_lbl.setText("Analysis cancelled.")
            return

        self.opt_progress.setValue(100)
        self.opt_status_lbl.setText("Analysis complete. Review recommendations below:")
        self.opt_summary_lbl.setText(
            f"Analyzed: {report.analyzed_count} | Duplicate Groups: {len(report.duplicate_groups)} | "
            f"Outdated: {len(report.outdated_ids)} | Conflicts: {len(report.conflict_pairs)} | "
            f"Estimated Savings: {report.estimated_savings_bytes} bytes"
        )

        self._rec_checkboxes.clear()
        self.rec_table.setRowCount(len(report.recommendations))
        for row, rec in enumerate(report.recommendations):
            chk = QCheckBox()
            chk.setChecked(False)  # Explicit user approval required
            chk_widget = QWidget()
            chk_layout = QHBoxLayout(chk_widget)
            chk_layout.addWidget(chk)
            chk_layout.setAlignment(Qt.AlignCenter)
            chk_layout.setContentsMargins(0, 0, 0, 0)
            self.rec_table.setCellWidget(row, 0, chk_widget)
            self.rec_table.setItem(row, 1, QTableWidgetItem(rec.action_type))
            self.rec_table.setItem(row, 2, QTableWidgetItem(rec.summary))
            self.rec_table.setItem(row, 3, QTableWidgetItem(rec.reason))
            self._rec_checkboxes.append((rec, chk))

        self.btn_apply_opt.setEnabled(len(report.recommendations) > 0)
        self._refresh_all()

    def _set_all_recommendations(self, approved: bool) -> None:
        for _rec, chk in self._rec_checkboxes:
            chk.setChecked(approved)

    def _on_apply_optimization(self) -> None:
        if not self._latest_report:
            return
        approved_recs: List[OptimizationRecommendation] = []
        for rec, chk in self._rec_checkboxes:
            rec.approved = chk.isChecked()
            if rec.approved:
                approved_recs.append(rec)

        if not approved_recs:
            QMessageBox.information(self, "No Changes Selected", "Approve at least one recommendation to apply.")
            return

        result = self.engine.apply_recommendations(self._latest_report.recommendations)
        if result.rolled_back:
            QMessageBox.critical(
                self,
                "Optimization Rolled Back",
                f"Optimization failed and was safely rolled back:\n{'; '.join(result.errors)}",
            )
            return

        QMessageBox.information(
            self,
            "Optimization Complete",
            f"Applied {result.applied_count} changes:\n"
            f"• Merged duplicates: {result.merged_count}\n"
            f"• Archived memories: {result.archived_count}\n"
            f"• Conflicts resolved: {result.conflicts_resolved_count}\n"
            f"• Estimated storage saved: {result.bytes_saved} bytes",
        )
        self._refresh_all()
        self.memory_updated.emit()
        self.stack.setCurrentIndex(0)

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1500)
        super().closeEvent(event)
