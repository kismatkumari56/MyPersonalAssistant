import tkinter as tk
from tkinter import messagebox, filedialog, simpledialog
from tkinter import messagebox, filedialog
from tkinter import font as tkfont
import math
import json
import threading
import time
import uuid
"""JUGNU's desktop window, built with PySide6 and themed with Qt Style Sheets.

All the logic (history, settings, local answers, the Ollama client) lives in jugnu_core.py;
this file only draws it. The theme is in light.qss and dark.qss.
Run it with:  python desktop_app.py
"""
import math
import os
import sys

from core import (
    ERROR_CONNECTION, ERROR_INVALID, ERROR_TIMEOUT, build_messages, calculate,
    chat as ollama_chat, is_time_question as detect_time_question, list_local_models,
    local_datetime_text, local_now,
)
from strings import build_system_prompt, get_string, next_language, normalize_language
from tts import TTSManager, DEFAULT_RATE, DEFAULT_VOLUME, RATE_MIN, RATE_MAX, clamp
from voice_session import VoiceSession, VoiceSessionState
from stt import (
    STTManager, STTState, DEFAULT_HOTKEY, DEFAULT_SILENCE_TIMEOUT,
    compute_rms, compute_waveform_bars, format_transcription
)
from history_lock import HistoryInUseError, HistoryLock
from markdown_render import render_markdown, plain_text
from exporter import (
    ConversationExporter, extract_chat_metadata, sanitize_filename
)
from personas import Persona, PersonaManager, BUILTIN_PERSONAS
from vault import VaultManager
from response_formatter import (
    _atomic_write,
    checklist_to_markdown,
    extract_checklist,
    extract_code_blocks,
    extract_tables,
    save_code_blocks,
    tables_to_csv,
)
from sync_bundle import STORE_FILES, STRATEGIES, export_bundle, restore_bundle, verify_bundle
from context_manager import format_context_budget, get_model_context_window, pack_context
from arena import ArenaSession, ArenaMetric
from prompt_library import PromptLibraryManager
from prompt_dialog import PromptLibraryDialog
from pii_guard import PIIGuard, DEFAULT_GUARD_MODE
from workflow_runner import WorkflowManager
from workflow_dialog import WorkflowPipelineDialog
from snippet_shelf import SnippetShelfManager
from snippet_dialog import SnippetShelfDialog
from diagnostics import DiagnosticsManager
from diagnostics_dialog import DiagnosticsDialog
from web_reader import read_document
from workspace_profiles import WorkspaceManager
from diff_viewer import build_diff_session
from macros import MacroManager, shortcut_to_tk_sequence
from rag_engine import RAGEngine
from chat_tree import ChatTree, ensure_chat_tree, sync_chat_tree
from vision_ingest import load_clipboard_image, load_image_file, resolve_vision_model
from tool_sandbox import ToolAgentLoop
from memory_store import MemoryStore
from clipboard_history import ClipboardHistoryManager

APP_TITLE = "JUGNU | Just an Unusually Genius Neural Utility"
HISTORY_FILE = "jugnu_history.json"
SETTINGS_FILE = "jugnu_settings.json"
MAX_LIST_TITLE = 34    # longer chat titles are shortened with "…" in the sidebar list
MAX_TITLE_LENGTH = 60  # longest title a user can give a chat
OFFLINE_RECHECK_MS = 20000  # auto-recheck Ollama every 20s while offline
# Markdown styles that indent their lines; bubbles get a few extra columns so those lines do not wrap early.
INDENT_TAGS = ("code", "codehead", "quote") + tuple("li%d" % n for n in range(5))


LIGHT = {
    "bg": "#F7F4FF", "sidebar": "#EEE8FF", "panel": "#FFFFFF",
    "text": "#27213B", "muted": "#756B91", "accent": "#8B5CF6",
    "accent2": "#EC4899", "user": "#E3DCFF", "assistant": "#F0EAFB",
    "entry": "#FFFFFF", "border": "#D9CFF5", "danger": "#FCE7F3",
    "code": "#FFFFFF", "inline_code": "#E2D9F7"
}
DARK = {
    "bg": "#191728", "sidebar": "#211D35", "panel": "#28223D",
    "text": "#F4EEFF", "muted": "#B7A9D8", "accent": "#8B6CF0",
    "accent2": "#D946A6", "user": "#34365A", "assistant": "#2A2440",
    "entry": "#2A2440", "border": "#463A66", "danger": "#4B2A40",
    "code": "#17142A", "inline_code": "#3A3157"
}

def message_time_text():
    return local_now().strftime("%I:%M %p")


class FlatButton(tk.Label):
    """A tk.Label that behaves like a tk.Button.

    On macOS, Tk draws tk.Button with the native Aqua style and ignores bg and
    activebackground, so themed buttons (white text) become unreadable. A Label
    respects every colour option, so it is used as the button there instead.
    It accepts the same options as tk.Button, including command and state.
    """

    def __init__(self, master=None, command=None, **kwargs):
        super().__init__(master, **kwargs)
        self._command = command
        self._pressed = False
        # Class-level bindings live in their own bindtag, so a widget's own
        # bind("<Enter>", ...) (like the Copy button's hover) does not replace them.
        self.bindtags((self.bindtags()[0], "FlatButton") + self.bindtags()[1:])
        if not self.bind_class("FlatButton"):
            self.bind_class("FlatButton", "<Enter>", FlatButton._on_enter)
            self.bind_class("FlatButton", "<Leave>", FlatButton._on_leave)
            self.bind_class("FlatButton", "<ButtonPress-1>", FlatButton._on_press)
            self.bind_class("FlatButton", "<ButtonRelease-1>", FlatButton._on_release)

    def configure(self, cnf=None, **kwargs):
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if cnf is None and not kwargs:
            return super().configure()
        return super().configure(cnf, **kwargs)

    config = configure

    def invoke(self):
        if str(self["state"]) != "disabled" and self._command:
            return self._command()

    @staticmethod
    def _on_enter(event):
        widget = event.widget
        if str(widget["state"]) != "disabled":
            widget.configure(state="active")  # shows activebackground / activeforeground

    @staticmethod
    def _on_leave(event):
        widget = event.widget
        widget._pressed = False
        if str(widget["state"]) != "disabled":
            widget.configure(state="normal")
from PySide6.QtCore import QEvent, QThread, Qt, QTimer, Signal
from PySide6.QtGui import QFontDatabase, QKeySequence, QPixmap, QShortcut, QTextOption
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSlider, QSystemTrayIcon, QTextBrowser, QVBoxLayout,
                               QWidget)

import jugnu_core as core
from history_import import preview_import, commit_import
from analytics import InferenceMetrics
from message_stats import get_message_counts
from automation_dialog import AutomationDialog
from model_router import ModelRouter, ROUTER_CONFIG_FILE, TASKS as ROUTER_TASKS
from usage_tracker import USAGE_FILE, UsageTracker
from voice_commands import VoiceCommandRouter
from bookmarks import BOOKMARKS_FILE, BookmarkStore
from time_capsule import TimeCapsuleStore
from conversation_tree import ConversationTree
from command_palette import Command, CommandPaletteDialog, CommandRegistry, ShortcutsHelpDialog
from context_ingest import (
    AttachedDocument,
    AttachmentError,
    assemble_prompt_with_attachments,
    pack_request_context,
    ContextTooLarge,
    ingest_file,
)
from strings import build_system_prompt, get_string, next_language, normalize_language
from tts import TTSManager, DEFAULT_RATE, DEFAULT_VOLUME, RATE_MIN, RATE_MAX, clamp
from voice_session import VoiceSession, VoiceSessionState
from stt import (
    STTManager, STTState, DEFAULT_HOTKEY, DEFAULT_SILENCE_TIMEOUT,
    compute_rms, compute_waveform_bars, format_transcription
)
from history_lock import HistoryInUseError, HistoryLock
from markdown_render import render_markdown, plain_text
from exporter import (
    ConversationExporter, extract_chat_metadata, sanitize_filename
)
from personas import Persona, PersonaManager, BUILTIN_PERSONAS
from vault import VaultManager
from response_formatter import (
    _atomic_write,
    checklist_to_markdown,
    extract_checklist,
    extract_code_blocks,
    extract_tables,
    save_code_blocks,
    tables_to_csv,
)
from sync_bundle import STORE_FILES, STRATEGIES, export_bundle, restore_bundle, verify_bundle
from context_manager import format_context_budget, get_model_context_window, pack_context

APP_TITLE = "JUGNU | Just an Unusually Genius Neural Utility"
HISTORY_FILE = "jugnu_history.json"
SETTINGS_FILE = "jugnu_settings.json"
MAX_LIST_TITLE = 34    # longer chat titles are shortened with "…" in the sidebar list
MAX_TITLE_LENGTH = 60  # longest title a user can give a chat
# Markdown styles that indent their lines; bubbles get a few extra columns so those lines do not wrap early.
INDENT_TAGS = ("code", "codehead", "quote") + tuple("li%d" % n for n in range(5))


LIGHT = {
    "bg": "#F7F4FF", "sidebar": "#EEE8FF", "panel": "#FFFFFF",
    "text": "#27213B", "muted": "#756B91", "accent": "#8B5CF6",
    "accent2": "#EC4899", "user": "#E3DCFF", "assistant": "#F0EAFB",
    "entry": "#FFFFFF", "border": "#D9CFF5", "danger": "#FCE7F3",
    "code": "#FFFFFF", "inline_code": "#E2D9F7"
}
DARK = {
    "bg": "#191728", "sidebar": "#211D35", "panel": "#28223D",
    "text": "#F4EEFF", "muted": "#B7A9D8", "accent": "#8B6CF0",
    "accent2": "#D946A6", "user": "#34365A", "assistant": "#2A2440",
    "entry": "#2A2440", "border": "#463A66", "danger": "#4B2A40",
    "code": "#17142A", "inline_code": "#3A3157"
}

def message_time_text():
    return local_now().strftime("%I:%M %p")


class FlatButton(tk.Label):
    """A tk.Label that behaves like a tk.Button.

    On macOS, Tk draws tk.Button with the native Aqua style and ignores bg and
    activebackground, so themed buttons (white text) become unreadable. A Label
    respects every colour option, so it is used as the button there instead.
    It accepts the same options as tk.Button, including command and state.
    """

    def __init__(self, master=None, command=None, **kwargs):
        super().__init__(master, **kwargs)
        self._command = command
        self._pressed = False
        # Class-level bindings live in their own bindtag, so a widget's own
        # bind("<Enter>", ...) (like the Copy button's hover) does not replace them.
        self.bindtags((self.bindtags()[0], "FlatButton") + self.bindtags()[1:])
        if not self.bind_class("FlatButton"):
            self.bind_class("FlatButton", "<Enter>", FlatButton._on_enter)
            self.bind_class("FlatButton", "<Leave>", FlatButton._on_leave)
            self.bind_class("FlatButton", "<ButtonPress-1>", FlatButton._on_press)
            self.bind_class("FlatButton", "<ButtonRelease-1>", FlatButton._on_release)

    def configure(self, cnf=None, **kwargs):
        if "command" in kwargs:
            self._command = kwargs.pop("command")
        if cnf is None and not kwargs:
            return super().configure()
        return super().configure(cnf, **kwargs)

    config = configure

    def invoke(self):
        if str(self["state"]) != "disabled" and self._command:
            return self._command()

    @staticmethod
    def _on_enter(event):
        widget = event.widget
        if str(widget["state"]) != "disabled":
            widget.configure(state="active")  # shows activebackground / activeforeground

    @staticmethod
    def _on_leave(event):
        widget = event.widget
        widget._pressed = False
        if str(widget["state"]) != "disabled":
            widget.configure(state="normal")

    @staticmethod
    def _on_release(event):
        widget = event.widget
        inside = 0 <= event.x < widget.winfo_width() and 0 <= event.y < widget.winfo_height()
        if widget._pressed and inside:
            widget._pressed = False
            widget.invoke()
        widget._pressed = False

from export_manager import export_chat
from extensions import ExtensionManager, get_extension_manager
from extensions_dialog import ExtensionsManagerDialog
from history_lock import HistoryInUseError, HistoryLock
from knowledge_dialog import KnowledgeBaseDialog
from markdown_render import plain_text, render_html
from models import (
    DEFAULT_MODEL,
    RECOMMENDED_MODELS,
    ModelInfo,
    fetch_local_models,
    format_bytes,
    pull_model_stream,
    resolve_active_model,
)
from personas import get_default_manager, get_persona, list_personas
from rag_engine import KnowledgeBase, get_knowledge_base
from scheduler import BackgroundScheduler, CronEvaluator, ScheduledTask, TaskStore
from search_engine import SearchEngine
from strings import get_string, next_language
from titling import generate_ai_title, generate_heuristic_title
from tray_daemon import JugnuTrayIcon
from tts import RATE_MAX, RATE_MIN, TTSManager

HERE = os.path.dirname(os.path.abspath(__file__))
BUBBLE_PT = 10        # chat text size, in points
COPY_TEXT = "⧉ Copy"
COPIED_TEXT = "✓ Copied!" 


# tk.Button keeps the native look elsewhere; on macOS it ignores the theme colours.
Button = FlatButton if sys.platform == "darwin" else tk.Button


class WaveformHUD(tk.Frame):
    """Real-time Voice Waveform and Audio Activity HUD visualizer.

    Displays an animated waveform, live audio level bars, pulsing recording dot,
    elapsed timer, and offline transcription status in the chat input bar.
    """

    def __init__(self, master=None, on_cancel=None, **kwargs):
        super().__init__(master, **kwargs)
        self.on_cancel = on_cancel
        self.canvas = tk.Canvas(self, height=44, highlightthickness=0)
        self.canvas.pack(fill="x", expand=True)

        self.num_bars = 28
        self.levels = [0.0] * self.num_bars
        self.current_rms = 0.0
        self.is_listening = False
        self.is_transcribing = False
        self.start_time = 0.0
        self.pulse_phase = 0.0
        self.colors = LIGHT
        self.status_text = "Listening…"
        self.transcribing_text = "Transcribing speech offline…"
        self.cancel_text = "✕ Cancel"
        self._anim_timer = None
        self._cancel_rect = (0, 0, 0, 0)

        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<Button-1>", self._on_click)

    def set_theme(self, colors):
        self.colors = colors
        self.configure(bg=colors["bg"])
        self.canvas.configure(bg=colors["panel"])
        self.redraw()

    def set_texts(self, status_text=None, transcribing_text=None, cancel_text=None):
        if status_text:
            self.status_text = status_text
        if transcribing_text:
            self.transcribing_text = transcribing_text
        if cancel_text:
            self.cancel_text = cancel_text
        self.redraw()

    def start_listening(self):
        self.is_listening = True
        self.is_transcribing = False
        self.start_time = time.monotonic()
        self.levels = [0.0] * self.num_bars
        self.current_rms = 0.0
        self._start_animation()

    def start_transcribing(self):
        self.is_listening = False
        self.is_transcribing = True
        self._start_animation()

    def stop(self):
        self.is_listening = False
        self.is_transcribing = False
        if self._anim_timer:
            try:
                self.after_cancel(self._anim_timer)
            except Exception:
                pass
            self._anim_timer = None
        try:
            self.canvas.delete("all")
        except Exception:
            pass

    def update_levels(self, rms: float, bars: list[float]):
        self.current_rms = rms
        if len(bars) == self.num_bars:
            self.levels = bars
        elif bars:
            self.levels = bars[:self.num_bars] + [0.0] * max(0, self.num_bars - len(bars))
        self.redraw()

    def _start_animation(self):
        if not self._anim_timer:
            self._animate()

    def _animate(self):
        self.pulse_phase += 0.15
        self.redraw()
        if self.is_listening or self.is_transcribing:
            try:
                self._anim_timer = self.after(35, self._animate)
            except Exception:
                self._anim_timer = None
        else:
            self._anim_timer = None

    def _on_configure(self, _event):
        self.redraw()

    def _on_click(self, event):
        x1, y1, x2, y2 = self._cancel_rect
        if x1 <= event.x <= x2 and y1 <= event.y <= y2:
            if self.on_cancel:
                self.on_cancel()

    def redraw(self):
        try:
            self.canvas.delete("all")
            w = self.canvas.winfo_width()
            h = self.canvas.winfo_height()
        except Exception:
            return

        if w < 50 or h < 20:
            return

        c = self.colors
        # Draw background container border
        self.canvas.create_rectangle(1, 1, w - 2, h - 2, outline=c["border"], width=1, fill=c["panel"])

        if self.is_listening:
            # Left side: Live pulsing recording dot + Timer
            elapsed = int(time.monotonic() - self.start_time)
            mins, secs = divmod(elapsed, 60)
            timer_str = f"{mins}:{secs:02d}"

            # Cancel button on right
            btn_w = 72
            btn_h = 24
            bx2 = w - 12
            bx1 = bx2 - btn_w
            by1 = (h - btn_h) // 2
            by2 = by1 + btn_h
            self._cancel_rect = (bx1, by1, bx2, by2)
            self.canvas.create_rectangle(bx1, by1, bx2, by2, fill=c["danger"], outline=c["accent2"], width=1)
            self.canvas.create_text((bx1 + bx2) // 2, (by1 + by2) // 2, text=self.cancel_text,
                                    font=("Segoe UI", 8, "bold"), fill=c["accent2"])

            # Pulsing recording dot
            pulse_rad = 5 + int(1.5 * math.sin(self.pulse_phase * 2))
            cx = 18
            cy = h // 2
            self.canvas.create_oval(cx - pulse_rad, cy - pulse_rad, cx + pulse_rad, cy + pulse_rad,
                                    fill=c["accent2"], outline="")
            self.canvas.create_text(30, cy, text=f"{self.status_text} {timer_str}",
                                    anchor="w", font=("Segoe UI", 9, "bold"), fill=c["accent2"])

            # Waveform Equalizer in Center
            left_bound = 150
            right_bound = max(left_bound + 60, bx1 - 20)
            available_w = right_bound - left_bound
            if available_w > 60:
                bar_spacing = available_w / self.num_bars
                bar_w = max(2, min(5, bar_spacing - 2))
                center_y = h // 2
                max_h = (h - 14) // 2

                for i in range(self.num_bars):
                    bx = left_bound + i * bar_spacing + bar_w / 2
                    ambient = 2.0 + 1.5 * math.sin(self.pulse_phase + i * 0.4)
                    voice = self.levels[i] * max_h
                    bh = max(ambient, voice)

                    # Dynamic color based on amplitude
                    ratio = min(1.0, bh / max(max_h, 1))
                    bar_color = c["accent2"] if ratio > 0.4 else c["accent"]

                    self.canvas.create_line(bx, center_y - bh, bx, center_y + bh,
                                            width=bar_w, fill=bar_color, capstyle="round")

        elif self.is_transcribing:
            # Transcribing animation
            self.canvas.create_text(16, h // 2, text=f"⏳ {self.transcribing_text}",
                                    anchor="w", font=("Segoe UI", 9, "bold"), fill=c["accent"])

            # Shimmer animation moving across
            shimmer_range = max(100, w - 240)
            shimmer_x = int((self.pulse_phase * 45) % shimmer_range) + 200
            self.canvas.create_line(shimmer_x, h // 2, min(w - 20, shimmer_x + 60), h // 2,
                                    width=4, fill=c["accent2"], capstyle="round")


class JugnuApp:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1200x760")
        self.root.minsize(850, 570)

        self.vault = VaultManager(history_file=HISTORY_FILE, vault_file="jugnu_history.enc", backup_dir="backups")
        self.vault_win = None
        self.unlock_win = None

        self.chats = self.load_history()
        self.current_id = None
        self.draft_chat = None  # Unsaved empty chat; saved only after first message.
        self.busy = False
        self.dark_mode = self.load_settings()
        self.colors = DARK if self.dark_mode else LIGHT
        self.voice_rate, self.voice_volume, self.voice_id = self.load_voice_prefs()
        self.tts = TTSManager(rate=self.voice_rate, volume=self.voice_volume,
                              voice_id=self.voice_id)  # Offline voice output; runs on its own thread.
        self.stt_auto_punctuate, self.stt_silence_detection, self.stt_silence_timeout, \
            self.stt_noise_suppression, self.stt_hotkey = self.load_stt_prefs()
        self.voice_router = VoiceCommandRouter(handlers=self._build_voice_command_handlers())
        self.stt = STTManager(
            silence_timeout=self.stt_silence_timeout if self.stt_silence_detection else 999.0,
            noise_suppression=self.stt_noise_suppression,
            auto_punctuate=self.stt_auto_punctuate,
            auto_capitalize=True,
            command_router=self.voice_router,
        )
        self.hud_shown = False
        self._hotkey_pressed_time = 0.0
        self._mic_btn_press_time = 0.0
        self.voice_win = None  # the Voice Settings window while it is open
        self.vw = {}           # its widgets, so theme and language changes can update them
        self.voice_enabled = self.load_voice_setting()
        self.language = self.load_language_setting()
        self._status = ("status_ready", {})  # Remembered so the status line can be re-translated.
        self.read_buttons = []  # "Read aloud" buttons currently on screen
        self.stop_shown = False  # is the header Stop button visible?
        self.bubble_font = tkfont.Font(family="Segoe UI", size=10)
        self.char_w = max(self.bubble_font.measure("0"), 1)
        self.bubble_items = []
        self._resize_timer = None
        self.canvas_width = None
        self.persona_manager = PersonaManager()
        self.current_persona_id = "default"
        self.persona_win = None
        self.arena_win = None
        self.arena_session = None
        self.prompt_library = PromptLibraryManager()
        self.prompt_win = None
        self.privacy_mode = self.load_privacy_setting()
        self.pii_guard = PIIGuard(mode=self.privacy_mode)
        self.workflow_manager = WorkflowManager()
        self.workflow_win = None
        self.snippet_shelf = SnippetShelfManager()
        self.snippet_win = None
        self.diagnostics_manager = DiagnosticsManager()
        self.diagnostics_win = None
        self.attached_doc = None
        self.doc_win = None
        self.workspace_manager = WorkspaceManager()
        self.workspace_win = None
        self.diff_win = None
        self.macro_manager = MacroManager()
        self.macros_win = None
        self._macro_bound_sequences = []
        self.rag_engine = RAGEngine()
        self.kb_enabled = True
        self.kb_win = None
        self.tree_win = None
        self.pending_images = []
        self._bubble_photos = []
        self.tools_enabled = False
        self.tool_loop = None
        self.memory_store = MemoryStore()
        self.memory_win = None
        self.clipboard_history = ClipboardHistoryManager()
        self.clip_win = None
        self._last_clip_seen = None
        self._warming_up = False
        self._offline_retry_timer = None

        self.build_ui()
        self.bind_hotkeys()
        self.root.bind_all("<Key>", lambda _e: getattr(self, "vault", None) and self.vault.record_activity(), add="+")
        self.root.bind_all("<ButtonPress>", lambda _e: getattr(self, "vault", None) and self.vault.record_activity(), add="+")
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
            self.current_persona_id = self.chats[-1].get("persona_id", "default")

        self.build_ui()
        self.bind_hotkeys()
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
            self.current_persona_id = self.chats[-1].get("persona_id", "default")
        else:
            self.current_persona_id = self.workspace_manager.get_active_profile().persona_id
            self.make_draft()
        self.apply_language()
        self.apply_theme()
        self.update_persona_ui()
        self.update_vault_ui()
        self.prompts_btn.configure(text=self.t("prompts_btn"))
        self.workflow_btn.configure(text=self.t("workflow_btn"))
        self.snippets_btn.configure(text=self.t("snippets_btn"))
        self.arena_btn.configure(text=self.t("arena_btn"))
        self.diagnostics_btn.configure(text=self.t("diag_btn"))
        self.diff_btn.configure(text=self.t("diff_btn"))
        self.macros_btn.configure(text=self.t("macros_btn"))
        self.kb_btn.configure(text=self.t("kb_btn"))
        self.tree_btn.configure(text=self.t("tree_btn"))
        self.memory_btn.configure(text=self.t("mem_btn"))
        self.set_status("status_connecting")
        self.root.after(250, self.warm_up)
        self.poll_speech()
        self.poll_stt()
        self.poll_vault()
        self.poll_clipboard()
        if self.vault.is_vault_enabled() and self.vault.is_locked:
            self.root.after(350, self.open_unlock_vault_dialog)

    def load_history(self):
        """Load valid, non-empty conversations from the history file or vault."""
        try:
            if getattr(self, "vault", None) and self.vault.is_vault_enabled():
                if self.vault.is_locked or not self.vault.current_passphrase:
                    return []
                data = self.vault.load_chats()
            else:
                with open(HISTORY_FILE, "r", encoding="utf-8") as history_file:
                    data = json.load(history_file)

            if not isinstance(data, list):
                return []

            valid_chats = []
            seen_ids = set()

            for chat in data:
                if not isinstance(chat, dict):
                    continue

                chat_id = chat.get("id")
                messages = chat.get("messages")

                if not isinstance(chat_id, str) or not chat_id.strip():
                    continue
                if chat_id in seen_ids:
                    continue
                if not isinstance(messages, list):
                    continue

                valid_messages = []
                for message in messages:
                    if not isinstance(message, dict):
                        continue

                    role = message.get("role")
                    content = message.get("content")

                    if role not in ("user", "assistant"):
                        continue
                    if not isinstance(content, str) or not content.strip():
                        continue

                    msg_dict = {
                        "role": role,
                        "content": content
                    }
                    time_val = message.get("time")
                    if isinstance(time_val, str) and time_val.strip():
                        msg_dict["time"] = time_val.strip()
                    if role == "assistant" and message.get("is_error") is True:
                        msg_dict["is_error"] = True

                    valid_messages.append(msg_dict)

                # Empty conversations should never appear in saved history.
                if not valid_messages:
                    continue

                chat["messages"] = valid_messages
                title = chat.get("title")
                chat["title"] = title.strip() if isinstance(title, str) and title.strip() else "New Chat"
                ensure_chat_tree(chat)

                valid_chats.append(chat)
                seen_ids.add(chat_id)

            return valid_chats

        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []

    def save_history(self):
        """Save non-empty conversations atomically to avoid partial JSON files."""
        saved_chats = [
            chat for chat in self.chats
            if isinstance(chat, dict)
            and isinstance(chat.get("messages"), list)
            and any(
                isinstance(message, dict)
                and message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
                and message["content"].strip()
                for message in chat["messages"]
            )
        ]

        if getattr(self, "vault", None) and self.vault.is_vault_enabled():
            if not self.vault.is_locked and self.vault.current_passphrase:
                try:
                    self.vault.save_chats(saved_chats)
                except Exception as error:
                    self.set_status("status_save_error", error=error)
            return

        history_path = os.path.abspath(HISTORY_FILE)
        history_dir = os.path.dirname(history_path)
        temp_path = None

        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=history_dir,
                suffix=".tmp",
                delete=False
            ) as temp_file:
                temp_path = temp_file.name
                json.dump(saved_chats, temp_file, ensure_ascii=False, indent=2)
                temp_file.flush()
                os.fsync(temp_file.fileno())

            # The temporary file is in the same directory, so replacement is atomic.
            os.replace(temp_path, history_path)
            temp_path = None

        except (OSError, TypeError, ValueError) as error:
            self.set_status("status_save_error", error=error)

        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass

    def load_settings(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)

            if not isinstance(data, dict):
                return True

            return bool(data.get("dark_mode", True))

        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return True

    def load_voice_setting(self):
        # Voice output is off by default; the choice is remembered between launches.
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return bool(json.load(f).get("voice_enabled", False))
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            return False

    def load_voice_prefs(self):
        # Speed, volume and voice choice. Anything missing or damaged falls back to the defaults.
        rate, volume, voice_id = DEFAULT_RATE, DEFAULT_VOLUME, None
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            saved_rate = data.get("voice_rate")
            saved_volume = data.get("voice_volume")
            saved_voice = data.get("voice_id")
            if isinstance(saved_rate, (int, float)) and not isinstance(saved_rate, bool):
                rate = int(clamp(saved_rate, RATE_MIN, RATE_MAX))
            if isinstance(saved_volume, (int, float)) and not isinstance(saved_volume, bool):
                volume = float(clamp(saved_volume, 0.0, 1.0))
            if isinstance(saved_voice, str) and saved_voice:
                voice_id = saved_voice
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            pass
        return rate, volume, voice_id

    def load_language_setting(self):
        # English by default; an unknown or damaged value also falls back to English.
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return normalize_language(json.load(f).get("language"))
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            return normalize_language(None)

    def load_privacy_setting(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return PIIGuard.normalize_mode(json.load(f).get("privacy_mode"))
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            return DEFAULT_GUARD_MODE

    def load_privacy_setting(self):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                return PIIGuard.normalize_mode(json.load(f).get("privacy_mode"))
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            return DEFAULT_GUARD_MODE

    def load_stt_prefs(self):
        auto_punct = True
        silence_detect = True
        silence_timeout = DEFAULT_SILENCE_TIMEOUT
        noise_suppress = True
        hotkey = DEFAULT_HOTKEY
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "stt_auto_punctuate" in data:
                auto_punct = bool(data["stt_auto_punctuate"])
            if "stt_silence_detection" in data:
                silence_detect = bool(data["stt_silence_detection"])
            if "stt_silence_timeout" in data and isinstance(data["stt_silence_timeout"], (int, float)):
                silence_timeout = max(0.5, min(5.0, float(data["stt_silence_timeout"])))
            if "stt_noise_suppression" in data:
                noise_suppress = bool(data["stt_noise_suppression"])
            if "stt_hotkey" in data and isinstance(data["stt_hotkey"], str) and data["stt_hotkey"].strip():
                hotkey = data["stt_hotkey"].strip()
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            pass
        return auto_punct, silence_detect, silence_timeout, noise_suppress, hotkey

    def save_settings(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "dark_mode": self.dark_mode,
                    "voice_enabled": self.voice_enabled,
                    "language": self.language,
                    "voice_rate": self.voice_rate,
                    "voice_volume": self.voice_volume,
                    "voice_id": self.voice_id,
                    "stt_auto_punctuate": getattr(self, "stt_auto_punctuate", True),
                    "stt_silence_detection": getattr(self, "stt_silence_detection", True),
                    "stt_silence_timeout": getattr(self, "stt_silence_timeout", DEFAULT_SILENCE_TIMEOUT),
                    "stt_noise_suppression": getattr(self, "stt_noise_suppression", True),
                    "stt_hotkey": getattr(self, "stt_hotkey", DEFAULT_HOTKEY),
                    "privacy_mode": getattr(self, "privacy_mode", DEFAULT_GUARD_MODE),
                }, f)
        except OSError:
            pass
        self.build_ui()
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
        else:
            self.make_draft()
        self.apply_theme()
        self.apply_language()

        self.resize_timer = QTimer(self, singleShot=True, interval=60)
        self.resize_timer.timeout.connect(self.fit_bubbles)
        self.speech_timer = QTimer(self, interval=200)
        self.speech_timer.timeout.connect(self.poll_speech)
        self.speech_timer.start()
        QTimer.singleShot(250, self, self.warm_up)

    # ---------- Layout ----------
    def build_ui(self):
        # Visible text is filled in by apply_language(), so it can be switched at runtime.
        self.main = tk.Frame(self.root)
        self.main.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(self.main, width=230)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.brand = tk.Label(self.sidebar, text="🤖  JUGNU", font=("Segoe UI", 22, "bold"),
                              anchor="w", padx=18, pady=18)
        self.brand.pack(fill="x")
        self.tagline = tk.Label(self.sidebar, text="Just an Unusually Genius\nNeural Utility",
                                font=("Segoe UI", 9), justify="left", anchor="w", padx=20)
        self.tagline.pack(fill="x", pady=(0, 18))

        self.new_btn = Button(self.sidebar, command=self.new_chat,
                                 font=("Segoe UI", 10, "bold"), relief="flat", pady=12)
        self.new_btn.pack(fill="x", padx=12, pady=(0, 18))

        self.history_label = tk.Label(self.sidebar, font=("Segoe UI", 9, "bold"),
                                      anchor="w", padx=18)
        self.history_label.pack(fill="x")

        self.history_list = tk.Listbox(self.sidebar, relief="flat", borderwidth=0,
                                       font=("Segoe UI", 9), activestyle="none")
        self.history_list.pack(fill="both", expand=True, padx=8, pady=8)
        self.history_list.bind("<<ListboxSelect>>", self.select_chat)
        self.history_list.bind("<Button-3>", self.show_chat_menu)  # right-click (Windows / Linux)
        self.history_list.bind("<Button-2>", self.show_chat_menu)  # right-click (macOS)

        self.clear_btn = Button(self.sidebar, command=self.clear_chat,
                                   relief="flat", pady=10)
        self.clear_btn.pack(fill="x", padx=12, pady=(4, 8))
        self.voice_btn = Button(self.sidebar, command=self.toggle_voice,
                                   relief="flat", pady=10)
        self.voice_btn.pack(fill="x", padx=12, pady=(0, 8))
        if not self.tts.available:
            self.voice_btn.configure(state="disabled")  # pyttsx3 not installed
        self.voice_settings_btn = Button(self.sidebar, command=self.open_voice_settings,
                                            relief="flat", pady=10)
        self.voice_settings_btn.pack(fill="x", padx=12, pady=(0, 8))
        if not (self.tts.available or self.stt.has_mic or self.stt.has_recognizer):
            self.voice_settings_btn.configure(state="disabled")
        self.persona_studio_btn = Button(self.sidebar, command=self.open_persona_studio,
                                         relief="flat", pady=10)
        self.persona_studio_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.prompts_btn = Button(self.sidebar, command=self.open_prompt_library,
                                  relief="flat", pady=10)
        self.prompts_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.workflow_btn = Button(self.sidebar, command=self.open_workflow_dialog,
                                   relief="flat", pady=10)
        self.workflow_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.snippets_btn = Button(self.sidebar, command=self.open_snippet_shelf,
                                   relief="flat", pady=10)
        self.snippets_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.vault_btn = Button(self.sidebar, command=self.open_vault_dialog,
                                relief="flat", pady=10)
        self.vault_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.arena_btn = Button(self.sidebar, command=self.open_arena_dialog,
                                relief="flat", pady=10)
        self.arena_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.diagnostics_btn = Button(self.sidebar, command=self.open_diagnostics_dialog,
                                      relief="flat", pady=10)
        self.diagnostics_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.diff_btn = Button(self.sidebar, command=self.open_diff_viewer_dialog,
                               relief="flat", pady=10)
        self.diff_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.macros_btn = Button(self.sidebar, command=self.open_macros_dialog,
                                 relief="flat", pady=10)
        self.macros_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.kb_btn = Button(self.sidebar, command=self.open_kb_dialog,
                             relief="flat", pady=10)
        self.kb_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.tree_btn = Button(self.sidebar, command=self.open_tree_explorer_dialog,
                               relief="flat", pady=10)
        self.tree_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.memory_btn = Button(self.sidebar, command=self.open_memory_dialog,
                                 relief="flat", pady=10)
        self.memory_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.language_btn = Button(self.sidebar, command=self.toggle_language,
                                      relief="flat", pady=10)
        self.language_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.theme_btn = Button(self.sidebar, command=self.toggle_theme,
                                   relief="flat", pady=10)
        self.theme_btn.pack(fill="x", padx=12, pady=(0, 12))

        self.content = tk.Frame(self.main)
        self.content.pack(side="left", fill="both", expand=True)

        self.header = tk.Frame(self.content, height=64)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.header_title = tk.Label(self.header, font=("Segoe UI", 15, "bold"),
                                     anchor="w", padx=22)
        self.header_title.pack(side="left", fill="y")
        self.status = tk.Label(self.header, font=("Segoe UI", 9, "bold"),
                               anchor="e", padx=18)
        self.status.pack(side="right", fill="y")
        self.status.bind("<Button-1>", lambda _e: self._status[0] == "status_offline" and self.retry_connection())
        self.retry_btn = Button(self.header, command=self.retry_connection,
                                relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=4)
        self.export_btn = Button(self.header, command=self.open_export_dialog,
                                 relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)
        self.export_btn.pack(side="right", padx=(0, 8), pady=14)
        self.persona_header_btn = Button(self.header, command=self.show_persona_quick_menu,
                                         relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)
        self.persona_header_btn.pack(side="right", padx=(0, 8), pady=14)
        self.workspace_btn = Button(self.header, command=self.show_workspace_quick_menu,
                                    relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)
        self.workspace_btn.pack(side="right", padx=(0, 8), pady=14)
        self.tools_btn = Button(self.header, command=self.toggle_tools_enabled,
                                relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=4)
        self.tools_btn.pack(side="right", padx=(0, 8), pady=14)
        # Shown only while speech is playing (see poll_speech); packed after status, so it sits left of it.
        self.stop_btn = Button(self.header, text="⏹  Stop", command=self.stop_speaking,
                                  relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)

        self.chat_area = tk.Frame(self.content)
        self.chat_area.pack(fill="both", expand=True, padx=12, pady=12)
        self.canvas = tk.Canvas(self.chat_area, highlightthickness=0)
        self.scrollbar = tk.Scrollbar(self.chat_area, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.messages_frame = tk.Frame(self.canvas)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.messages_frame, anchor="nw")
        self.messages_frame.bind("<Configure>", self.on_frame_configure)
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self.on_mousewheel)
        self.canvas.bind_all("<Button-4>", self.on_mousewheel)
        self.canvas.bind_all("<Button-5>", self.on_mousewheel)

        self.bottom = tk.Frame(self.content)
        self.bottom.pack(fill="x", padx=12, pady=(0, 12))

        self.hud_container = tk.Frame(self.bottom)
        self.waveform_hud = WaveformHUD(self.hud_container, on_cancel=self.cancel_dictation)
        self.waveform_hud.pack(fill="x", expand=True)

        self.image_preview_bar = tk.Frame(self.bottom)

        self.input_row = tk.Frame(self.bottom)
        self.input_row.pack(fill="x", expand=True)

        self.input_box = tk.Text(self.input_row, height=2, wrap="word", font=("Segoe UI", 11),
                                 relief="flat", padx=10, pady=10, undo=True)
        self.input_box.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.input_box.bind("<Control-Return>", self.send_message)
        self.input_box.bind("<Return>", self.send_message)
        self.input_box.bind("<Shift-Return>", lambda event: None)

        self.mic_btn = Button(self.input_row, command=self.toggle_dictation,
                              relief="flat", font=("Segoe UI", 10, "bold"), padx=14, pady=12)
        self.mic_btn.pack(side="right", padx=(0, 8))
        self.mic_btn.bind("<ButtonPress-1>", self.on_mic_btn_press)
        self.mic_btn.bind("<ButtonRelease-1>", self.on_mic_btn_release)

        self.attach_doc_btn = Button(self.input_row, command=self.open_attach_doc_dialog,
                                     relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=12)
        self.attach_doc_btn.pack(side="right", padx=(0, 8))

        self.attach_img_btn = Button(self.input_row, command=self.attach_image_dialog,
                                     relief="flat", font=("Segoe UI", 9, "bold"), padx=8, pady=12)
        self.attach_img_btn.pack(side="right", padx=(0, 8))

        self.clip_btn = Button(self.input_row, command=self.open_clipboard_dialog,
                               relief="flat", font=("Segoe UI", 9, "bold"), padx=8, pady=12)
        self.clip_btn.pack(side="right", padx=(0, 8))

        self.privacy_btn = Button(self.input_row, command=self.toggle_privacy_mode,
                                  relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=12)
        self.privacy_btn.pack(side="right", padx=(0, 8))

        self.send_btn = Button(self.input_row, command=self.send_message,
                               relief="flat", font=("Segoe UI", 10, "bold"), padx=18, pady=12)
        self.send_btn.pack(side="right")

    def on_frame_configure(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def on_canvas_configure(self, event):
        self.canvas.itemconfigure(self.canvas_window, width=event.width)
        if event.width == self.canvas_width:
            return
        self.canvas_width = event.width
        self.reflow_bubbles()


        self.build_ui()
        self.bind_hotkeys()
        self.root.bind_all("<Key>", lambda _e: getattr(self, "vault", None) and self.vault.record_activity(), add="+")
        self.root.bind_all("<ButtonPress>", lambda _e: getattr(self, "vault", None) and self.vault.record_activity(), add="+")
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
            self.current_persona_id = self.chats[-1].get("persona_id", "default")

        self.build_ui()
        self.bind_hotkeys()
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
            self.current_persona_id = self.chats[-1].get("persona_id", "default")
        else:
            self.make_draft()
        self.apply_language()
        self.apply_theme()
        self.update_persona_ui()
        self.update_vault_ui()
        self.root.after(250, self.warm_up)
        self.poll_speech()
        self.poll_stt()
        self.poll_vault()
        if self.vault.is_vault_enabled() and self.vault.is_locked:
            self.root.after(350, self.open_unlock_vault_dialog)

    def load_history(self):
        """Load valid, non-empty conversations from the history file or vault."""
        try:
            if getattr(self, "vault", None) and self.vault.is_vault_enabled():
                if self.vault.is_locked or not self.vault.current_passphrase:
                    return []
                data = self.vault.load_chats()
            else:
                with open(HISTORY_FILE, "r", encoding="utf-8") as history_file:
                    data = json.load(history_file)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []

        if not isinstance(data, list):
            return []

        valid_chats = []
        for chat in data:
            if not isinstance(chat, dict):
                continue
            messages = chat.get("messages")
            if not isinstance(messages, list):
                continue
            has_text = any(
                isinstance(message, dict)
                and message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
                and message["content"].strip()
                for message in messages
            )
            if has_text:
                valid_chats.append(chat)

        return valid_chats

    def save_history(self):
        """Save non-empty conversations atomically to avoid partial JSON files."""
        saved_chats = [
            chat for chat in self.chats
            if isinstance(chat, dict)
            and isinstance(chat.get("messages"), list)
            and any(
                isinstance(message, dict)
                and message.get("role") in ("user", "assistant")
                and isinstance(message.get("content"), str)
                and message["content"].strip()
                for message in chat["messages"]
            )
        ]

        if getattr(self, "vault", None) and self.vault.is_vault_enabled():
            if not self.vault.is_locked and self.vault.current_passphrase:
                try:
                    self.vault.save_chats(saved_chats)
                except Exception as error:
                    self.set_status("status_save_error", error=error)
            return

        core.save_history(HISTORY_FILE, saved_chats)

    def warm_up(self):
        if getattr(self, "_warming_up", False) is True:
            return
        self._warming_up = True

        def task():
            target_key = "status_offline"
            try:
                result = ollama_chat([{"role": "user", "content": "Reply with OK."}],
                                     timeout=90, keep_alive="10m", options={"num_predict": 3})
                # Only "cannot reach Ollama" counts as offline; any reply at all means it is running.
                target_key = "status_offline" if result.error in (ERROR_CONNECTION, ERROR_TIMEOUT) else "status_ready"
            finally:
                self._warming_up = False
            self.root.after(0, lambda k=target_key: self.set_status(k))

        threading.Thread(target=task, daemon=True).start()

def load_stylesheet(dark_mode):
    """The whole theme: dark.qss or light.qss, from beside this file."""
    with open(os.path.join(HERE, "dark.qss" if dark_mode else "light.qss"), encoding="utf-8") as f:
        return f.read()


def max_bubble_width(viewport_width):
    """Widest a bubble may be, keeping it inside the chat area with room to show who sent it."""
    return max(40, min(720, viewport_width - 100, int(viewport_width * 0.72)))


def repolish(widget):
    """Re-apply the style sheet after a property used by a selector (variant, state) changed."""
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class Task(QThread):
    """Runs one blocking call (an Ollama request) off the GUI thread.

    `done` is emitted from the worker thread; Qt queues it, so the connected slot runs on the
    GUI thread. The work itself never touches a widget.
    """
    done = Signal(object)

    def __init__(self, work, parent=None):
        super().__init__(parent)
        self.work = work

    def run(self):
        self.done.emit(self.work())


class InputBox(QPlainTextEdit):
    """The message box. Enter sends; Shift+Enter starts a new line."""
    submitted = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
            return
        if event.matches(QKeySequence.Paste):
            try:
                clipboard = QApplication.clipboard()
                mime = clipboard.mimeData()
                if mime and mime.hasImage():
                    qimg = clipboard.image()
                    if not qimg.isNull():
                        from PySide6.QtCore import QBuffer, QIODevice
                        buf = QBuffer()
                        buf.open(QIODevice.WriteOnly)
                        qimg.save(buf, "PNG")
                        img_bytes = bytes(buf.data())
                        buf.close()
                        from multimodal import process_and_encode_image
                        b64, (w, h) = process_and_encode_image(img_bytes)
                        win = self.window()
                        if hasattr(win, "attached_images"):
                            idx = len(win.attached_images) + 1
                            win.attached_images.append({
                                "name": f"clipboard_image_{idx}.png",
                                "base64": b64,
                                "width": w,
                                "height": h,
                            })
                            win.render_attachment_chips()
                            return
            except Exception:
                pass
        super().keyPressEvent(event)


class BubbleText(QTextBrowser):
    """A message's text: read-only, selectable, as tall as its content and never scrolling itself."""
    copy_all = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("bubbleText")
        self.setOpenLinks(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # Long words and URLs wrap anywhere rather than running out of the bubble.
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def fit(self, max_width):
        """Size to the text: as narrow as it allows, at most `max_width`, and exactly as tall."""
        # Measure a copy: the widget lays out its own document at its current width, not ours.
        doc = self.document().clone(self)
        doc.setTextWidth(max_width)
        width = min(max_width, math.ceil(doc.idealWidth()) + 2)
        doc.setTextWidth(width)
        self.setFixedSize(width, math.ceil(doc.size().height()) + 2)
        doc.deleteLater()

    def wheelEvent(self, event):
        event.ignore()  # let the chat area scroll instead

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu(event.pos())
        menu.addAction("Copy All", self.copy_all.emit)
        menu.exec(event.globalPos())


class Bubble(QFrame):
    """One chat message: name, time, Copy (and Read aloud for replies) above the text."""

    def __init__(self, app, role, text, timestamp=None, metrics=None, node_id=None, siblings_info=(0, 1, []), message_index=None):
        super().__init__()
        self.app, self.text = app, text
        self.role = role
        self.metrics = metrics
        self.node_id = node_id
        self.siblings_info = siblings_info
        self.message_index = message_index
        is_user = role == "user"
        self.setObjectName("bubble")
        self.setProperty("role", "user" if is_user else "assistant")
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.codes = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 10)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.setSpacing(6)
        self.name_label = QLabel(app.t("you_label") if is_user else "🤖 JUGNU")
        self.name_label.setObjectName("bubbleName")
        header.addWidget(self.name_label)
        self.time_label = None
        if timestamp:
            self.time_label = QLabel(timestamp)
            self.time_label.setObjectName("bubbleTime")
            header.addWidget(self.time_label)

        # Alternative Response Pagination: ◀ 1 / 2 ▶
        curr_idx, total_siblings, _ = siblings_info
        self.page_controls = []
        if total_siblings > 1 and node_id:
            header.addSpacing(6)
            self.prev_btn = self.small_button("◀", lambda: app.switch_message_branch(app.current_id, node_id, curr_idx - 1))
            self.prev_btn.setEnabled(curr_idx > 0)
            self.prev_btn.setToolTip(app.t("branch_prev_tooltip"))
            header.addWidget(self.prev_btn)

            self.page_lbl = QLabel(f"{curr_idx + 1}/{total_siblings}")
            self.page_lbl.setObjectName("bubbleTime")
            header.addWidget(self.page_lbl)

            self.next_btn = self.small_button("▶", lambda: app.switch_message_branch(app.current_id, node_id, curr_idx + 1))
            self.next_btn.setEnabled(curr_idx < total_siblings - 1)
            self.next_btn.setToolTip(app.t("branch_next_tooltip"))
            header.addWidget(self.next_btn)
            self.page_controls.extend([self.prev_btn, self.page_lbl, self.next_btn])

        header.addStretch(1)

        # User bubble actions: Edit prompt
        if is_user and node_id:
            self.edit_btn = self.small_button("✏️", lambda: app.edit_user_message(node_id, text))
            self.edit_btn.setToolTip(app.t("edit_prompt_tooltip"))
            header.addWidget(self.edit_btn)

        # Assistant bubble actions: Regenerate alternative response
        if not is_user and node_id:
            self.regen_btn = self.small_button("🔄", lambda: app.regenerate_response(node_id))
            self.regen_btn.setToolTip(app.t("regen_tooltip"))
            header.addWidget(self.regen_btn)

        # Fork chat button for both roles
        if node_id:
            self.fork_btn = self.small_button("⑂", lambda: app.fork_chat_at_node(node_id))
            self.fork_btn.setToolTip(app.t("fork_tooltip"))
            header.addWidget(self.fork_btn)

        self.hud_btn = None
        if not is_user and metrics and getattr(app, "show_performance_hud", True):
            metrics_obj = InferenceMetrics.from_dict(metrics) if isinstance(metrics, dict) else metrics
            if metrics_obj and (metrics_obj.tps > 0 or metrics_obj.total_duration_s > 0):
                self.hud_btn = self.small_button(metrics_obj.short_badge, lambda: app.show_metrics_dialog(metrics_obj))
                self.hud_btn.setObjectName("hudBadge")
                self.hud_btn.setToolTip(metrics_obj.tooltip)
                header.addWidget(self.hud_btn)
        self.bookmark_btn = self.small_button("☆", self.toggle_bookmark)
        self.bookmark_btn.setToolTip("Pin / Bookmark message")
        header.addWidget(self.bookmark_btn)
        self.update_bookmark_button()
        self.copy_btn = self.small_button(COPY_TEXT, self.copy_message)
        header.addWidget(self.copy_btn)
        self.read_btn = None
        if not is_user:
            self.read_btn = self.small_button("🔊", lambda: app.read_aloud(text))
            self.read_btn.setEnabled(app.tts.available)
            header.addWidget(self.read_btn)
        layout.addLayout(header)

        self.body = BubbleText(self)
        self.body.setFont(app.bubble_font())
        if is_user:
            self.body.setPlainText(text)  # what you type is always shown exactly as typed
        else:
            self.show_markdown(app.t("code_copy_btn"))
        self.body.anchorClicked.connect(self.on_link)
        self.body.copy_all.connect(self.copy_message)
        layout.addWidget(self.body)
        if not is_user and text.strip():
            words, minutes = get_message_counts(text)
            word_key = "message_stats_word" if words == 1 else "message_stats_words"
            minute_key = "message_stats_minute" if minutes == 1 else "message_stats_minutes"
            stats = app.t("message_stats_label", words=app.t(word_key, count=words),
                          minutes=app.t(minute_key, count=minutes))
            self.stats_label = QLabel(stats)
            self.stats_label.setObjectName("bubbleTime")
            layout.addWidget(self.stats_label)

    def small_button(self, text, slot):
        button = QPushButton(text)
        button.setProperty("variant", "ghost")
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        return button

    def show_markdown(self, copy_label):
        """Show the reply as styled Markdown. If anything goes wrong, show the plain message instead."""
        try:
            html, self.codes = render_html(self.text, self.app.colors, mono=self.app.mono_family(),
                                           base_pt=BUBBLE_PT, copy_label=copy_label)
            self.body.setHtml(html)
        except Exception:
            self.codes = []
            self.body.setPlainText(self.text)

    def fit(self, max_width):
        self.body.fit(max_width)

    def copy_message(self):
        QApplication.clipboard().setText(self.text)
        self.copy_btn.setText(COPIED_TEXT)
        self.copy_btn.setProperty("state", "copied")
        repolish(self.copy_btn)
        QTimer.singleShot(1500, self, self.reset_copy_button)

    def update_bookmark_button(self):
        store = getattr(self.app, "bookmark_store", None)
        chat_id = getattr(self.app, "current_id", None)
        pinned = (
            store is not None
            and chat_id is not None
            and self.message_index is not None
            and store.is_pinned(chat_id, self.message_index)
        )
        self.bookmark_btn.setText("★" if pinned else "☆")
        self.bookmark_btn.setToolTip("Unpin bookmark" if pinned else "Pin / Bookmark message")
        self.bookmark_btn.setProperty("state", "copied" if pinned else "")
        repolish(self.bookmark_btn)

    def toggle_bookmark(self):
        if hasattr(self.app, "toggle_message_bookmark"):
            self.app.toggle_message_bookmark(self.message_index, self.text, self.role)
        self.update_bookmark_button()

    def reset_copy_button(self):
        self.copy_btn.setText(COPY_TEXT)
        self.copy_btn.setProperty("state", "")
        repolish(self.copy_btn)

    def on_link(self, url):
        # Only the code blocks' own "Copy" links do anything; other links are just shown.
        target = url.toString()
        if target.startswith("copy:"):
            index = int(target[5:])
            if 0 <= index < len(self.codes):
                QApplication.clipboard().setText(self.codes[index])
                self.show_markdown(self.app.t("code_copied_btn"))
                QTimer.singleShot(1500, self, lambda: self.show_markdown(self.app.t("code_copy_btn")))


class LiveVoiceDialog(QDialog):
    """Overlay panel for full-duplex hands-free voice conversation."""

    def __init__(self, app, session=None):
        super().__init__(app)
        self.app = app
        self.setObjectName("liveVoiceDialog")
        self.setWindowTitle(app.t("live_voice_title"))
        self.setMinimumSize(460, 420)
        self.setModal(False)

        self.session = session or VoiceSession(
            stt=getattr(app, "stt", None),
            tts=getattr(app, "tts", None),
            system_prompt=build_system_prompt(getattr(app, "language", "en")),
        )
        self._last_assistant_idx = None
        self._transcript_lines: list[tuple[str, str]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.title_label = QLabel()
        self.title_label.setObjectName("headerTitle")
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.state_label = QLabel()
        header.addWidget(self.state_label)
        layout.addLayout(header)

        self.status_banner = QLabel()
        self.status_banner.setWordWrap(True)
        layout.addWidget(self.status_banner)

        self.transcript_view = QPlainTextEdit()
        self.transcript_view.setReadOnly(True)
        layout.addWidget(self.transcript_view, 1)

        controls = QHBoxLayout()
        self.start_stop_btn = QPushButton()
        self.start_stop_btn.clicked.connect(self.toggle_session)
        controls.addWidget(self.start_stop_btn)

        self.mute_btn = QPushButton()
        self.mute_btn.clicked.connect(self.toggle_mute)
        controls.addWidget(self.mute_btn)

        self.interrupt_btn = QPushButton()
        self.interrupt_btn.clicked.connect(self.interrupt)
        controls.addWidget(self.interrupt_btn)

        controls.addStretch(1)
        self.close_btn = QPushButton()
        self.close_btn.clicked.connect(self.close)
        controls.addWidget(self.close_btn)
        layout.addLayout(controls)

        self.poll_timer = QTimer(self)
        self.poll_timer.setInterval(50)
        self.poll_timer.timeout.connect(self.poll_events)
        self.poll_timer.start()

        self.retranslate()
        self.refresh_capabilities()
        self.update_controls()

    def retranslate(self):
        self.setWindowTitle(self.app.t("live_voice_title"))
        self.title_label.setText(self.app.t("live_voice_title"))
        self.transcript_view.setPlaceholderText(self.app.t("live_voice_placeholder"))
        self.close_btn.setText(self.app.t("live_voice_close"))
        self.interrupt_btn.setText(self.app.t("live_voice_interrupt"))
        self.update_controls()

    def refresh_capabilities(self):
        caps = self.session.capabilities()
        self.status_banner.setText(caps["message"])
        self.start_stop_btn.setEnabled(caps["has_mic"] and caps["has_stt"])

    def _state_text(self, state: str) -> str:
        key = {
            VoiceSessionState.IDLE: "live_voice_state_idle",
            VoiceSessionState.LISTENING: "live_voice_state_listening",
            VoiceSessionState.THINKING: "live_voice_state_thinking",
            VoiceSessionState.SPEAKING: "live_voice_state_speaking",
            VoiceSessionState.INTERRUPTED: "live_voice_state_interrupted",
        }.get(state, "live_voice_state_idle")
        return self.app.t(key)

    def update_controls(self):
        active = self.session.is_active
        muted = self.session.is_muted
        state = self.session.state
        self.state_label.setText(f"● {self._state_text(state)}")
        self.start_stop_btn.setText(
            self.app.t("live_voice_stop") if active else self.app.t("live_voice_start")
        )
        self.mute_btn.setText(
            self.app.t("live_voice_unmute") if muted else self.app.t("live_voice_mute")
        )
        self.mute_btn.setEnabled(active)
        self.interrupt_btn.setEnabled(
            active and state in (VoiceSessionState.THINKING, VoiceSessionState.SPEAKING)
        )

    def toggle_session(self):
        if self.session.is_active:
            self.session.stop()
        else:
            self.session.start()
        self.update_controls()

    def toggle_mute(self):
        self.session.toggle_mute()
        self.update_controls()

    def interrupt(self):
        self.session.barge_in()
        self.update_controls()

    def _render_transcript(self):
        formatted = []
        for role, text in self._transcript_lines:
            label = self.app.t("you_label") if role == "user" else "JUGNU"
            formatted.append(f"{label}: {text}")
        self.transcript_view.setPlainText("\n\n".join(formatted))
        bar = self.transcript_view.verticalScrollBar()
        if bar is not None:
            bar.setValue(bar.maximum())

    def poll_events(self):
        changed = False
        while True:
            try:
                event_type, payload = self.session.event_queue.get_nowait()
            except Exception:
                break
            changed = True
            if event_type == "transcript" and isinstance(payload, dict):
                role = payload.get("role", "assistant")
                text = payload.get("text", "")
                final = bool(payload.get("final", False))
                if role == "user":
                    self._last_assistant_idx = None
                    self._transcript_lines.append(("user", text))
                else:
                    if self._last_assistant_idx is None:
                        self._last_assistant_idx = len(self._transcript_lines)
                        self._transcript_lines.append(("assistant", text))
                    else:
                        self._transcript_lines[self._last_assistant_idx] = ("assistant", text)
                    if final:
                        self._last_assistant_idx = None
                self._render_transcript()
            elif event_type == "error":
                self.status_banner.setText(str(payload))
        if changed:
            self.update_controls()

    def closeEvent(self, event):
        if hasattr(self, "poll_timer") and self.poll_timer:
            self.poll_timer.stop()
        self.session.stop()
        self.app.live_voice_dialog = None
        super().closeEvent(event)


class VoiceSettingsDialog(QDialog):
    """Speed, volume and voice. Changes are heard from the next sentence and saved as you go."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setModal(False)
        self.setMinimumWidth(340)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 18)
        layout.setSpacing(6)

        self.rate_label = self.field_label()
        self.rate = QSlider(Qt.Horizontal)
        self.rate.setRange(RATE_MIN, RATE_MAX)
        self.rate.setSingleStep(5)
        self.rate.setPageStep(25)
        self.volume_label = self.field_label()
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setSingleStep(5)
        self.voice_label = self.field_label()
        self.voice = QComboBox()
        self.test_btn = QPushButton()
        self.close_btn = QPushButton()
        self.close_btn.setProperty("variant", "danger")
        for widget in (self.rate_label, self.rate, self.volume_label, self.volume,
                       self.voice_label, self.voice):
            layout.addWidget(widget)
        layout.addSpacing(12)
        layout.addWidget(self.test_btn)
        layout.addWidget(self.close_btn)

        # Set the starting positions first, then connect, so opening the window never rewrites the saved values.
        self.rate.setValue(app.voice_rate)
        self.volume.setValue(round(app.voice_volume * 100))
        self.rate.valueChanged.connect(self.on_rate)
        self.volume.valueChanged.connect(self.on_volume)
        self.rate.sliderReleased.connect(app.save_settings)
        self.volume.sliderReleased.connect(app.save_settings)
        self.voice.activated.connect(self.on_voice)
        self.test_btn.clicked.connect(app.test_voice)
        self.close_btn.clicked.connect(self.close)
        self.retranslate()

    @staticmethod
    def field_label():
        label = QLabel()
        label.setProperty("variant", "field")
        return label

    def voice_choices(self):
        """Dropdown entries: the default first, then every installed voice (names made unique)."""
        choices, seen = [(self.app.t("voice_default_name"), None)], {}
        for vid, name in self.app.tts.voices:
            seen[name] = seen.get(name, 0) + 1
            choices.append((name if seen[name] == 1 else f"{name} ({seen[name]})", vid))
        return choices

    def retranslate(self):
        app = self.app
        self.setWindowTitle(app.t("voice_settings_title"))
        self.update_value_labels()
        self.voice_label.setText(app.t("voice_choice_label"))
        self.test_btn.setText(app.t("voice_test_btn"))
        self.close_btn.setText(app.t("voice_close_btn"))
        # The default entry's name depends on the language, so rebuild the list.
        self.voice.clear()
        for label, vid in self.voice_choices():
            self.voice.addItem(label, vid)
        # A saved voice that is no longer installed shows (and plays) as the default.
        index = self.voice.findData(app.voice_id) if app.voice_id else 0
        self.voice.setCurrentIndex(max(index, 0))

    def update_value_labels(self):
        self.rate_label.setText(self.app.t("voice_rate_label", value=self.app.voice_rate))
        self.volume_label.setText(self.app.t("voice_volume_label", value=round(self.app.voice_volume * 100)))

    def on_rate(self, value):
        self.app.voice_rate = int(value)
        self.app.push_voice_settings()
        self.update_value_labels()

    def on_volume(self, value):
        self.app.voice_volume = int(value) / 100
        self.app.push_voice_settings()
        self.update_value_labels()

    def on_voice(self, index):
        self.app.voice_id = self.voice.itemData(index)
        self.app.push_voice_settings()
        self.app.save_settings()

    def closeEvent(self, event):
        self.app.save_settings()
        super().closeEvent(event)


class PersonaDialog(QDialog):
    """View, customize, create, and delete assistant personas."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.manager = app.persona_manager
        self.setWindowTitle(app.t("persona_manage_title"))
        self.setMinimumSize(600, 480)
        self.selected_id = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(14)

        # Left list
        left = QVBoxLayout()
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self.on_select_persona)
        left.addWidget(self.list_widget, 1)

        self.new_btn = QPushButton(app.t("persona_new_btn"))
        self.new_btn.clicked.connect(self.on_new)
        left.addWidget(self.new_btn)
        layout.addLayout(left, 1)

        # Right form
        right = QVBoxLayout()
        right.setSpacing(8)

        self.name_label = QLabel(app.t("persona_name_label"))
        right.addWidget(self.name_label)
        self.name_edit = QLineEdit()
        right.addWidget(self.name_edit)

        self.desc_label = QLabel(app.t("persona_desc_label"))
        right.addWidget(self.desc_label)
        self.desc_edit = QLineEdit()
        right.addWidget(self.desc_edit)

        self.temp_label = QLabel()
        right.addWidget(self.temp_label)
        self.temp_slider = QSlider(Qt.Horizontal)
        self.temp_slider.setRange(0, 150)
        self.temp_slider.setValue(60)
        self.temp_slider.valueChanged.connect(self.on_temp_changed)
        right.addWidget(self.temp_slider)

        self.prompt_label = QLabel(app.t("persona_prompt_label"))
        right.addWidget(self.prompt_label)
        self.prompt_edit = QPlainTextEdit()
        right.addWidget(self.prompt_edit, 1)

        btn_row = QHBoxLayout()
        self.save_btn = QPushButton(app.t("persona_save_btn"))
        self.save_btn.clicked.connect(self.on_save)
        btn_row.addWidget(self.save_btn)

        self.delete_btn = QPushButton(app.t("persona_delete_btn"))
        self.delete_btn.setProperty("variant", "danger")
        self.delete_btn.clicked.connect(self.on_delete)
        btn_row.addWidget(self.delete_btn)

        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.close_btn)

        right.addLayout(btn_row)
        layout.addLayout(right, 2)

        self.on_temp_changed(self.temp_slider.value())
        self.populate_list()

    def on_temp_changed(self, val):
        self.temp_label.setText(self.app.t("persona_temp_label", temp=f"{val / 100:.2f}"))

    def populate_list(self, select_id=None):
        self.list_widget.clear()
        personas = self.manager.all()
        target_row = 0
        for idx, p in enumerate(personas):
            item = QListWidgetItem(p.display_label)
            item.setData(Qt.UserRole, p.id)
            self.list_widget.addItem(item)
            if select_id and p.id == select_id:
                target_row = idx
        if personas:
            self.list_widget.setCurrentRow(target_row)

    def on_select_persona(self, row):
        if row < 0:
            return
        item = self.list_widget.item(row)
        if not item:
            return
        persona_id = item.data(Qt.UserRole)
        persona = self.manager.get(persona_id)
        self.selected_id = persona.id
        self.name_edit.setText(persona.name)
        self.desc_edit.setText(persona.description)
        self.temp_slider.setValue(round(persona.temperature * 100))
        self.prompt_edit.setPlainText(persona.system_prompt)

        is_builtin = persona.is_builtin
        self.name_edit.setEnabled(not is_builtin)
        self.desc_edit.setEnabled(not is_builtin)
        self.temp_slider.setEnabled(not is_builtin)
        self.prompt_edit.setEnabled(not is_builtin)
        self.save_btn.setEnabled(not is_builtin)
        self.delete_btn.setEnabled(not is_builtin)

    def on_new(self):
        self.selected_id = None
        self.list_widget.setCurrentRow(-1)
        self.name_edit.setEnabled(True)
        self.desc_edit.setEnabled(True)
        self.temp_slider.setEnabled(True)
        self.prompt_edit.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.delete_btn.setEnabled(False)

        self.name_edit.setText("")
        self.desc_edit.setText("")
        self.temp_slider.setValue(60)
        self.prompt_edit.setPlainText("You are a specialized AI assistant.\nProvide helpful and accurate answers.")
        self.name_edit.setFocus()

    def on_save(self):
        name = self.name_edit.text().strip()
        desc = self.desc_edit.text().strip()
        temp = self.temp_slider.value() / 100
        prompt = self.prompt_edit.toPlainText().strip()

        if not name:
            QMessageBox.warning(self, "Invalid Name", "Please enter a persona name.")
            return
        if not prompt:
            QMessageBox.warning(self, "Invalid Prompt", "System prompt cannot be empty.")
            return

        try:
            if self.selected_id:
                p = self.manager.update_custom(self.selected_id, name=name, description=desc, system_prompt=prompt, temperature=temp)
            else:
                p = self.manager.add_custom(name=name, description=desc, system_prompt=prompt, temperature=temp)
            self.app.refresh_personas_ui()
            self.populate_list(select_id=p.id)
        except Exception as e:
            QMessageBox.warning(self, "Error", str(e))

    def on_delete(self):
        if not self.selected_id:
            return
        persona = self.manager.get(self.selected_id)
        if persona.is_builtin:
            return
        if QMessageBox.question(
            self,
            "Confirm Delete",
            self.app.t("persona_delete_confirm", name=persona.name),
            QMessageBox.Yes | QMessageBox.No,
        ) == QMessageBox.Yes:
            self.manager.delete_custom(self.selected_id)
            self.app.refresh_personas_ui()
            self.populate_list()

    def retranslate(self):
        self.setWindowTitle(self.app.t("persona_manage_title"))
        self.new_btn.setText(self.app.t("persona_new_btn"))
        self.name_label.setText(self.app.t("persona_name_label"))
        self.desc_label.setText(self.app.t("persona_desc_label"))
        self.prompt_label.setText(self.app.t("persona_prompt_label"))
        self.save_btn.setText(self.app.t("persona_save_btn"))
        self.delete_btn.setText(self.app.t("persona_delete_btn"))
        self.on_temp_changed(self.temp_slider.value())

    def closeEvent(self, event):
        self.app.persona_dialog = None
        super().closeEvent(event)


class ModelPullDialog(QDialog):
    """Download new Ollama models with progress and status updates."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowTitle(self.app.t("model_pull_title"))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 20)
        layout.setSpacing(10)

        prompt = QLabel(self.app.t("model_pull_prompt"))
        prompt.setWordWrap(True)
        layout.addWidget(prompt)

        rec_label = QLabel(self.app.t("model_pull_recommended"))
        rec_label.setProperty("variant", "field")
        layout.addWidget(rec_label)

        self.rec_combo = QComboBox()
        self.rec_combo.addItem("-- Select recommended model --", "")
        for m in RECOMMENDED_MODELS:
            self.rec_combo.addItem(f"{m['name']} ({m['desc']})", m["name"])
        self.rec_combo.currentIndexChanged.connect(self.on_rec_selected)
        layout.addWidget(self.rec_combo)

        custom_label = QLabel(self.app.t("model_pull_custom_label"))
        custom_label.setProperty("variant", "field")
        layout.addWidget(custom_label)

        self.model_input = QLineEdit()
        self.model_input.setPlaceholderText(f"e.g. {core.MODEL_1B}, qwen2.5:3b")
        layout.addWidget(self.model_input)

        self.status_label = QLabel(self.app.t("model_pull_status_idle"))
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        btn_row = QHBoxLayout()
        self.pull_btn = QPushButton(self.app.t("model_pull_start_btn"))
        self.pull_btn.setCursor(Qt.PointingHandCursor)
        self.pull_btn.clicked.connect(self.start_pull)
        btn_row.addWidget(self.pull_btn)

        self.close_btn = QPushButton(self.app.t("model_pull_close_btn"))
        self.close_btn.setProperty("variant", "danger")
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.close)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

    def on_rec_selected(self, index):
        data = self.rec_combo.currentData()
        if data:
            self.model_input.setText(data)

    def start_pull(self):
        target = self.model_input.text().strip()
        if not target:
            self.status_label.setText(self.app.t("model_pull_empty_name"))
            return
        self.pull_btn.setEnabled(False)
        self.rec_combo.setEnabled(False)
        self.model_input.setEnabled(False)
        self.status_label.setText(self.app.t("model_pull_status_downloading", model=target, percent=0, mb="0 MB"))

        def run_stream():
            try:
                last_msg = ""
                for update in pull_model_stream(target):
                    last_msg = update.get("status", "")
                return True, target, last_msg
            except Exception as err:
                return False, target, str(err)

        def on_done(result):
            ok, model_name, msg = result
            self.pull_btn.setEnabled(True)
            self.rec_combo.setEnabled(True)
            self.model_input.setEnabled(True)
            if ok:
                self.status_label.setText(self.app.t("model_pull_status_success", model=model_name))
                self.app.switch_model(model_name)
            else:
                self.status_label.setText(self.app.t("model_pull_status_error", error=msg))

        self.app.start_task(run_stream, on_done)


class JugnuWindow(QMainWindow):
    def __init__(self, history_file=core.HISTORY_FILE, settings_file=core.SETTINGS_FILE,
                 history_lock=None):
        super().__init__()
        self.history_file, self.settings_file = history_file, settings_file
        self.history_lock = history_lock
        self.setWindowTitle(core.APP_TITLE)
        self.resize(1200, 760)
        self.setMinimumSize(850, 570)

        self.chats = core.load_history(history_file)
        self.current_id = None
        self.draft_chat = None  # Unsaved empty chat; saved only after first message.
        self.busy = False
        self.dark_mode = core.load_dark_mode(settings_file)
        self.voice_enabled = core.load_voice_enabled(settings_file)
        self.language = core.load_language(settings_file)
        self.show_performance_hud = core.load_performance_hud(settings_file)
        self.voice_rate, self.voice_volume, self.voice_id = core.load_voice_prefs(settings_file)
        self.tts = TTSManager(rate=self.voice_rate, volume=self.voice_volume,
                              voice_id=self.voice_id)  # Offline voice output; runs on its own thread.
        self.voice_dialog = None
        self.live_voice_dialog = None
        self.persona_manager = get_default_manager()
        self.current_persona_id = "default"
        self.persona_dialog = None
        self.palette_dialog = None
        self.shortcuts_dialog = None
        self.commands = CommandRegistry()
        self._status = ("status_ready", {})  # Remembered so the status line can be re-translated.
        self._mono = None
        self.bubbles = []
        self._stick_to_bottom = False

        self.tasks = []  # background requests that are still running
        self.closed = False
        self.attachments: list[AttachedDocument] = []
        self.current_model = self.load_model_setting()

        task_file = os.path.join(os.path.dirname(self.settings_file), core.TASKS_FILE) if os.path.dirname(self.settings_file) else core.TASKS_FILE
        self.task_store = TaskStore(task_file)
        router_file = os.path.join(os.path.dirname(self.settings_file), ROUTER_CONFIG_FILE) if os.path.dirname(self.settings_file) else ROUTER_CONFIG_FILE
        self.model_router = ModelRouter(router_file)
        self.router_dialog = None
        usage_file = os.path.join(os.path.dirname(self.settings_file), USAGE_FILE) if os.path.dirname(self.settings_file) else USAGE_FILE
        self.usage_tracker = UsageTracker(usage_file)
        self.usage_dialog = None
        bookmarks_file = os.path.join(os.path.dirname(self.settings_file), BOOKMARKS_FILE) if os.path.dirname(self.settings_file) else BOOKMARKS_FILE
        self.bookmark_store = BookmarkStore(bookmarks_file)
        self.bookmarks_dialog = None
        self.scheduler = BackgroundScheduler(self.task_store, check_interval=5.0, executor_fn=self._execute_scheduled_task)
        self.scheduler.on_task_finished = self.on_scheduled_task_finished
        self.scheduler.start()
        self.automation_dialog = None
        self.tray_icon = None
        try:
            if QSystemTrayIcon.isSystemTrayAvailable():
                self.tray_icon = JugnuTrayIcon(self, self.scheduler)
                self.tray_icon.show()
        except Exception:
            self.tray_icon = None

    def load_stt_prefs(self):
        auto_punct = True
        silence_detect = True
        silence_timeout = DEFAULT_SILENCE_TIMEOUT
        noise_suppress = True
        hotkey = DEFAULT_HOTKEY
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "stt_auto_punctuate" in data:
                auto_punct = bool(data["stt_auto_punctuate"])
            if "stt_silence_detection" in data:
                silence_detect = bool(data["stt_silence_detection"])
            if "stt_silence_timeout" in data and isinstance(data["stt_silence_timeout"], (int, float)):
                silence_timeout = max(0.5, min(5.0, float(data["stt_silence_timeout"])))
            if "stt_noise_suppression" in data:
                noise_suppress = bool(data["stt_noise_suppression"])
            if "stt_hotkey" in data and isinstance(data["stt_hotkey"], str) and data["stt_hotkey"].strip():
                hotkey = data["stt_hotkey"].strip()
        except (FileNotFoundError, json.JSONDecodeError, OSError, AttributeError):
            pass
        return auto_punct, silence_detect, silence_timeout, noise_suppress, hotkey

    def save_settings(self):
        try:
            with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "dark_mode": self.dark_mode,
                    "voice_enabled": self.voice_enabled,
                    "language": self.language,
                    "voice_rate": self.voice_rate,
                    "voice_volume": self.voice_volume,
                    "voice_id": self.voice_id,
                    "stt_auto_punctuate": getattr(self, "stt_auto_punctuate", True),
                    "stt_silence_detection": getattr(self, "stt_silence_detection", True),
                    "stt_silence_timeout": getattr(self, "stt_silence_timeout", DEFAULT_SILENCE_TIMEOUT),
                    "stt_noise_suppression": getattr(self, "stt_noise_suppression", True),
                    "stt_hotkey": getattr(self, "stt_hotkey", DEFAULT_HOTKEY),
                }, f)
        except OSError:
            pass
        self.build_ui()
        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
        else:
            self.make_draft()
        self.apply_theme()
        self.apply_language()

        self.resize_timer = QTimer(self, singleShot=True, interval=60)
        self.resize_timer.timeout.connect(self.fit_bubbles)
        self.speech_timer = QTimer(self, interval=200)
        self.speech_timer.timeout.connect(self.poll_speech)
        self.speech_timer.start()
        QTimer.singleShot(250, self, self.warm_up)

    # ---------- Layout ----------
    def build_ui(self):
        # Visible text is filled in by apply_language(), so it can be switched at runtime.
        self.main = tk.Frame(self.root)
        self.main.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(self.main, width=230)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        self.brand = tk.Label(self.sidebar, text="🤖  JUGNU", font=("Segoe UI", 22, "bold"),
                              anchor="w", padx=18, pady=18)
        self.brand.pack(fill="x")
        self.tagline = tk.Label(self.sidebar, text="Just an Unusually Genius\nNeural Utility",
                                font=("Segoe UI", 9), justify="left", anchor="w", padx=20)
        self.tagline.pack(fill="x", pady=(0, 18))

        self.new_btn = Button(self.sidebar, command=self.new_chat,
                                 font=("Segoe UI", 10, "bold"), relief="flat", pady=12)
        self.new_btn.pack(fill="x", padx=12, pady=(0, 18))

        self.history_label = tk.Label(self.sidebar, font=("Segoe UI", 9, "bold"),
                                      anchor="w", padx=18)
        self.history_label.pack(fill="x")

        self.history_list = tk.Listbox(self.sidebar, relief="flat", borderwidth=0,
                                       font=("Segoe UI", 9), activestyle="none")
        self.history_list.pack(fill="both", expand=True, padx=8, pady=8)
        self.history_list.bind("<<ListboxSelect>>", self.select_chat)
        self.history_list.bind("<Button-3>", self.show_chat_menu)  # right-click (Windows / Linux)
        self.history_list.bind("<Button-2>", self.show_chat_menu)  # right-click (macOS)

        self.clear_btn = Button(self.sidebar, command=self.clear_chat,
                                   relief="flat", pady=10)
        self.clear_btn.pack(fill="x", padx=12, pady=(4, 8))
        self.voice_btn = Button(self.sidebar, command=self.toggle_voice,
                                   relief="flat", pady=10)
        self.voice_btn.pack(fill="x", padx=12, pady=(0, 8))
        if not self.tts.available:
            self.voice_btn.configure(state="disabled")  # pyttsx3 not installed
        self.voice_settings_btn = Button(self.sidebar, command=self.open_voice_settings,
                                            relief="flat", pady=10)
        self.voice_settings_btn.pack(fill="x", padx=12, pady=(0, 8))
        if not (self.tts.available or self.stt.has_mic or self.stt.has_recognizer):
            self.voice_settings_btn.configure(state="disabled")
        self.persona_studio_btn = Button(self.sidebar, command=self.open_persona_studio,
                                         relief="flat", pady=10)
        self.persona_studio_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.vault_btn = Button(self.sidebar, command=self.open_vault_dialog,
                                relief="flat", pady=10)
        self.vault_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.language_btn = Button(self.sidebar, command=self.toggle_language,
                                      relief="flat", pady=10)
        self.language_btn.pack(fill="x", padx=12, pady=(0, 8))
        self.theme_btn = Button(self.sidebar, command=self.toggle_theme,
                                   relief="flat", pady=10)
        self.theme_btn.pack(fill="x", padx=12, pady=(0, 12))

        self.content = tk.Frame(self.main)
        self.content.pack(side="left", fill="both", expand=True)

        self.header = tk.Frame(self.content, height=64)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.header_title = tk.Label(self.header, font=("Segoe UI", 15, "bold"),
                                     anchor="w", padx=22)
        self.header_title.pack(side="left", fill="y")
        self.status = tk.Label(self.header, font=("Segoe UI", 9, "bold"),
                               anchor="e", padx=18)
        self.status.pack(side="right", fill="y")
        self.export_btn = Button(self.header, command=self.open_export_dialog,
                                 relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)
        self.export_btn.pack(side="right", padx=(0, 8), pady=14)
        self.persona_header_btn = Button(self.header, command=self.show_persona_quick_menu,
                                         relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)
        self.persona_header_btn.pack(side="right", padx=(0, 8), pady=14)
        # Shown only while speech is playing (see poll_speech); packed after status, so it sits left of it.
        self.stop_btn = Button(self.header, text="⏹  Stop", command=self.stop_speaking,
                                  relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=4)

        self.chat_area = tk.Frame(self.content)
        self.chat_area.pack(fill="both", expand=True, padx=12, pady=12)
        self.canvas = tk.Canvas(self.chat_area, highlightthickness=0)
        self.scrollbar = tk.Scrollbar(self.chat_area, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.scrollbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.messages_frame = tk.Frame(self.canvas)
        self.canvas_window = self.canvas.create_window((0, 0), window=self.messages_frame, anchor="nw")
        self.messages_frame.bind("<Configure>", self.on_frame_configure)
        self.canvas.bind("<Configure>", self.on_canvas_configure)
        self.canvas.bind_all("<MouseWheel>", self.on_mousewheel)
        self.canvas.bind_all("<Button-4>", self.on_mousewheel)
        self.canvas.bind_all("<Button-5>", self.on_mousewheel)

        self.bottom = tk.Frame(self.content)
        self.bottom.pack(fill="x", padx=12, pady=(0, 12))

        self.hud_container = tk.Frame(self.bottom)
        self.waveform_hud = WaveformHUD(self.hud_container, on_cancel=self.cancel_dictation)
        self.waveform_hud.pack(fill="x", expand=True)

        self.input_row = tk.Frame(self.bottom)
        self.input_row.pack(fill="x", expand=True)

        self.input_box = tk.Text(self.input_row, height=2, wrap="word", font=("Segoe UI", 11),
                                 relief="flat", padx=10, pady=10, undo=True)
        self.input_box.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.input_box.bind("<Control-Return>", self.send_message)
        self.input_box.bind("<Return>", self.send_message)
        self.input_box.bind("<Shift-Return>", lambda event: None)

        self.tasks = []  # background requests that are still running
        self.closed = False
        self.attachments: list[AttachedDocument] = []
        self.attached_images: list[dict] = []
        self.current_model = self.load_model_setting()

        task_file = os.path.join(os.path.dirname(self.settings_file), core.TASKS_FILE) if os.path.dirname(self.settings_file) else core.TASKS_FILE
        self.task_store = TaskStore(task_file)
        router_file = os.path.join(os.path.dirname(self.settings_file), ROUTER_CONFIG_FILE) if os.path.dirname(self.settings_file) else ROUTER_CONFIG_FILE
        self.model_router = ModelRouter(router_file)
        self.router_dialog = None
        usage_file = os.path.join(os.path.dirname(self.settings_file), USAGE_FILE) if os.path.dirname(self.settings_file) else USAGE_FILE
        self.usage_tracker = UsageTracker(usage_file)
        self.usage_dialog = None
        bookmarks_file = os.path.join(os.path.dirname(self.settings_file), BOOKMARKS_FILE) if os.path.dirname(self.settings_file) else BOOKMARKS_FILE
        self.bookmark_store = BookmarkStore(bookmarks_file)
        self.bookmarks_dialog = None
        self.scheduler = BackgroundScheduler(self.task_store, check_interval=5.0, executor_fn=self._execute_scheduled_task)
        self.scheduler.on_task_finished = self.on_scheduled_task_finished
        self.scheduler.start()
        self.automation_dialog = None
        self.memory_dialog = None
        self.tray_icon = None
        ext_dir = os.path.dirname(self.settings_file) if os.path.dirname(self.settings_file) else os.getcwd()
        self.extension_manager = get_extension_manager(ext_dir)
        self.extensions_dialog = None
        self.kb = get_knowledge_base(ext_dir)
        self.kb_dialog = None
        self.rag_enabled = True
        try:
            if QSystemTrayIcon.isSystemTrayAvailable():
                self.tray_icon = JugnuTrayIcon(self, self.scheduler)
                self.tray_icon.show()
        except Exception:
            self.tray_icon = None


        root = QWidget()
        self.setCentralWidget(root)
        main = QHBoxLayout(root)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        sidebar = QFrame(objectName="sidebar")
        sidebar.setFixedWidth(230)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 18, 12, 12)
        side.setSpacing(8)
        side.addWidget(QLabel("🤖  JUGNU", objectName="brand"))
        side.addWidget(QLabel("Just an Unusually Genius\nNeural Utility", objectName="tagline"))
        side.addSpacing(10)
        self.new_btn = self.sidebar_button(side, self.new_chat)
        self.palette_btn = self.sidebar_button(side, self.open_command_palette)
        side.addSpacing(10)
        self.history_label = QLabel(objectName="historyLabel")
        side.addWidget(self.history_label)
        self.search_entry = QLineEdit(objectName="searchEntry")
        self.search_entry.setClearButtonEnabled(True)
        self.search_entry.textChanged.connect(self.on_search_query_changed)
        side.addWidget(self.search_entry)
        self.history_list = QListWidget(objectName="historyList")
        self.history_list.itemClicked.connect(self.select_chat)
        self.history_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(self.show_chat_menu)
        side.addWidget(self.history_list, 1)
        self.clear_btn = self.sidebar_button(side, self.clear_chat)
        self.clear_btn.setProperty("variant", "danger")
        self.persona_sidebar_btn = self.sidebar_button(side, self.open_persona_manager)
        self.voice_btn = self.sidebar_button(side, self.toggle_voice)
        self.voice_settings_btn = self.sidebar_button(side, self.open_voice_settings)
        self.live_voice_btn = self.sidebar_button(side, self.open_live_voice)
        self.language_btn = self.sidebar_button(side, self.toggle_language)
        self.theme_btn = self.sidebar_button(side, self.toggle_theme)
        if not self.tts.available:
            self.voice_btn.setEnabled(False)  # pyttsx3 not installed
            self.voice_settings_btn.setEnabled(False)
        main.addWidget(sidebar)

        content = QWidget(objectName="content")
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        header = QFrame(objectName="header")
        header.setFixedHeight(64)
        head = QHBoxLayout(header)
        head.setContentsMargins(22, 0, 18, 0)
        head.setSpacing(10)
        self.header_title = QLabel(objectName="headerTitle")
        head.addWidget(self.header_title)
        head.addStretch(1)
        self.model_btn = QPushButton()
        self.model_btn.setObjectName("modelBtn")
        self.model_btn.setCursor(Qt.PointingHandCursor)
        self.model_btn.clicked.connect(self.show_model_menu)
        self.model_sidebar_btn = self.model_btn
        head.addWidget(self.model_btn)

        self.persona_label = QLabel(objectName="personaLabel")
        head.addWidget(self.persona_label)

        self.persona_combo = QComboBox(objectName="personaCombo")
        self.persona_combo.currentIndexChanged.connect(self.on_persona_picked)
        head.addWidget(self.persona_combo)

        self.persona_btn = QPushButton("⚙", objectName="personaBtn")
        self.persona_btn.setCursor(Qt.PointingHandCursor)
        self.persona_btn.setFixedWidth(36)
        self.persona_btn.clicked.connect(self.open_persona_manager)
        head.addWidget(self.persona_btn)

        self.auto_btn = QPushButton("⏱  Tasks", objectName="autoBtn")
        self.auto_btn.setCursor(Qt.PointingHandCursor)
        self.auto_btn.clicked.connect(self.open_automation_dialog)
        head.addWidget(self.auto_btn)

        self.route_btn = QPushButton("🧭 Route", objectName="routeBtn")
        self.route_btn.setCursor(Qt.PointingHandCursor)
        self.route_btn.setToolTip("Task-based multi-model router & fallback rules")
        self.route_btn.clicked.connect(self.open_router_dialog)
        head.addWidget(self.route_btn)
        self.usage_btn = QPushButton("📊  Usage", objectName="usageBtn")
        self.usage_btn.setCursor(Qt.PointingHandCursor)
        self.usage_btn.setToolTip("Daily & weekly token and compute time budget tracker")
        self.usage_btn.clicked.connect(self.open_usage_dialog)
        head.addWidget(self.usage_btn)
        self.bookmarks_btn = QPushButton("★  Pins", objectName="bookmarksBtn")
        self.bookmarks_btn.setCursor(Qt.PointingHandCursor)
        self.bookmarks_btn.setToolTip("Open pinned & topic-tagged answers drawer")
        self.bookmarks_btn.clicked.connect(self.open_bookmarks_drawer)
        head.addWidget(self.bookmarks_btn)
        self.import_btn = QPushButton("Import chats", objectName="importBtn")
        self.import_btn.setCursor(Qt.PointingHandCursor)
        self.import_btn.clicked.connect(self.open_history_import)
        head.addWidget(self.import_btn)
        QShortcut(QKeySequence("Ctrl+Shift+A"), self, self.open_automation_dialog)

        self.memory_btn = QPushButton("🧠  Memory", objectName="memoryBtn")
        self.memory_btn.setCursor(Qt.PointingHandCursor)
        self.memory_btn.clicked.connect(self.open_memory_dialog)
        head.addWidget(self.memory_btn)
        QShortcut(QKeySequence("Ctrl+M"), self, self.open_memory_dialog)

        self.capsule_btn = QPushButton("🕰  Capsule", objectName="capsuleBtn")
        self.capsule_btn.setCursor(Qt.PointingHandCursor)
        self.capsule_btn.clicked.connect(self.open_time_capsule_dialog)
        head.addWidget(self.capsule_btn)
        QShortcut(QKeySequence("Ctrl+Shift+T"), self, self.open_time_capsule_dialog)

        self.ext_btn = QPushButton("⚡ Extensions", objectName="extBtn")
        self.ext_btn.setCursor(Qt.PointingHandCursor)
        self.ext_btn.clicked.connect(self.open_extensions_dialog)
        head.addWidget(self.ext_btn)
        QShortcut(QKeySequence("Ctrl+Shift+E"), self, self.open_extensions_dialog)

        self.kb_btn = QPushButton("📚  Knowledge", objectName="kbBtn")
        self.kb_btn.setCursor(Qt.PointingHandCursor)
        self.kb_btn.clicked.connect(self.open_kb_dialog)
        head.addWidget(self.kb_btn)
        QShortcut(QKeySequence("Ctrl+Shift+K"), self, self.open_kb_dialog)
        # Shown only while speech is playing (see poll_speech).
        self.stop_btn = QPushButton("⏹  Stop")
        self.stop_btn.setProperty("variant", "stop")
        self.stop_btn.setCursor(Qt.PointingHandCursor)
        self.stop_btn.clicked.connect(self.stop_speaking)
        self.stop_btn.hide()
        head.addWidget(self.stop_btn)
        self.status = QLabel(objectName="status")
        head.addWidget(self.status)
        column.addWidget(header)

        self.scroll = QScrollArea(objectName="chatScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.messages = QWidget(objectName="messages")
        self.messages_layout = QVBoxLayout(self.messages)
        self.messages_layout.setContentsMargins(20, 16, 20, 16)
        self.messages_layout.setSpacing(14)
        self.messages_layout.addStretch(1)
        self.scroll.setWidget(self.messages)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().rangeChanged.connect(self.on_scroll_range)
        column.addWidget(self.scroll, 1)

        bottom_container = QVBoxLayout()
        bottom_container.setContentsMargins(0, 0, 0, 0)
        bottom_container.setSpacing(4)

        # Attachment chips container
        self.attachments_container = QWidget()
        self.attachments_layout = QHBoxLayout(self.attachments_container)
        self.attachments_layout.setContentsMargins(12, 0, 12, 0)
        self.attachments_layout.setSpacing(6)
        self.attachments_container.setVisible(False)
        bottom_container.addWidget(self.attachments_container)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(12, 0, 12, 12)
        bottom.setSpacing(10)
        self.attach_btn = QPushButton("📎")
        self.attach_btn.setObjectName("attachBtn")
        self.attach_btn.setCursor(Qt.PointingHandCursor)
        self.attach_btn.setFixedSize(48, 48)
        self.attach_btn.setToolTip("Attach Document / Code File")
        self.attach_btn.clicked.connect(self.pick_attachments)
        bottom.addWidget(self.attach_btn)
        self.img_attach_btn = QPushButton("📷")
        self.img_attach_btn.setObjectName("imgAttachBtn")
        self.img_attach_btn.setCursor(Qt.PointingHandCursor)
        self.img_attach_btn.setFixedSize(48, 48)
        self.img_attach_btn.setToolTip("Attach Image (*.png, *.jpg, *.jpeg, *.webp)")
        self.img_attach_btn.clicked.connect(self.pick_image_attachments)
        bottom.addWidget(self.img_attach_btn)
        self.input_box = InputBox()
        self.input_box.setFixedHeight(64)
        self.input_box.submitted.connect(self.send_message)
        bottom.addWidget(self.input_box, 1)
        self.send_btn = QPushButton()
        self.send_btn.setCursor(Qt.PointingHandCursor)
        self.send_btn.setMinimumHeight(48)
        self.send_btn.clicked.connect(self.send_message)
        bottom.addWidget(self.send_btn)
        bottom_container.addLayout(bottom)
        column.addLayout(bottom_container)
        main.addWidget(content, 1)

        QShortcut(QKeySequence("Ctrl+N"), self, self.new_chat)
        QShortcut(QKeySequence("Ctrl+F"), self, self.focus_search)
        QShortcut(QKeySequence("Ctrl+H"), self, self.toggle_performance_hud)
        QShortcut(QKeySequence("Ctrl+K"), self, self.open_command_palette)
        QShortcut(QKeySequence("Ctrl+D"), self, self.toggle_theme)
        QShortcut(QKeySequence("Ctrl+L"), self, self.toggle_language)
        QShortcut(QKeySequence("Ctrl+Shift+S"), self, self.toggle_voice)
        QShortcut(QKeySequence("Ctrl+,"), self, self.open_voice_settings)
        QShortcut(QKeySequence("Ctrl+Up"), self, self.navigate_previous_chat)
        QShortcut(QKeySequence("Ctrl+Down"), self, self.navigate_next_chat)
        QShortcut(QKeySequence("F1"), self, self.open_shortcuts_help)
        QShortcut(QKeySequence("Ctrl+/"), self, self.open_shortcuts_help)
        QShortcut(QKeySequence("Escape"), self, self.handle_escape)
        QShortcut(QKeySequence("Ctrl+Q"), self, self.close)

        if self.chats:
            self.current_id = self.chats[-1]["id"]  # Reopen most recent saved conversation.
            self.current_persona_id = self.chats[-1].get("persona_id", "default")
        else:
            self.make_draft()
        self.apply_language()
        self.apply_theme()
        self.refresh_history_list()
        self.display_chat()

    def toggle_performance_hud(self):
        self.show_performance_hud = not self.show_performance_hud
        core.save_settings(self.settings_file, show_performance_hud=self.show_performance_hud)
        self.display_chat()

    def show_metrics_dialog(self, metrics):
        title = self.t("hud_dialog_title")
        content = (
            f"⚡ {self.t('hud_speed')}: {metrics.tps:.1f} tokens/s\n"
            f"🎯 {self.t('hud_tokens')}: {metrics.eval_count} tokens ({metrics.eval_duration_s:.2f}s)\n"
            f"⏱️ {self.t('hud_total_time')}: {metrics.total_duration_s:.2f}s\n"
            f"🚀 {self.t('hud_ttft')}: {metrics.ttft_ms:.1f}ms\n"
            f"🤖 {self.t('hud_model')}: {metrics.model or 'default'}"
        )
        msg_box = QMessageBox(self)
        msg_box.setWindowTitle(title)
        msg_box.setText(content)
        msg_box.setIcon(QMessageBox.Information)
        msg_box.exec()

    def focus_search(self):
        self.search_entry.setFocus()
        self.search_entry.selectAll()

    def on_search_query_changed(self, _text):
        self.refresh_history_list()

    def open_command_palette(self):
        """Open the interactive command palette HUD modal."""
        self.register_commands()
        dialog = CommandPaletteDialog(self.commands, self)
        self.palette_dialog = dialog
        dialog.exec()

    def open_shortcuts_help(self):
        """Open the keyboard shortcuts cheat sheet dialog."""
        dialog = ShortcutsHelpDialog(self, is_dark=self.dark_mode)
        self.shortcuts_dialog = dialog
        dialog.exec()

    def register_commands(self):
        """Populate the command registry with localized application commands."""
        self.commands.clear()
        self.commands.register(Command(
            id="chat:new",
            title=self.t("cmd_new_chat"),
            category=self.t("cat_chat"),
            shortcut="Ctrl+N",
            callback=self.new_chat,
            keywords=["new", "create", "start", "blank", "chat", "nayi"],
            icon="➕",
        ))
        self.commands.register(Command(
            id="chat:clear",
            title=self.t("cmd_clear_chat"),
            category=self.t("cat_chat"),
            shortcut="Ctrl+Shift+Delete",
            callback=self.clear_chat,
            keywords=["clear", "delete", "empty", "remove", "saaf"],
            icon="🗑️",
        ))
        self.commands.register(Command(
            id="theme:toggle",
            title=self.t("cmd_toggle_theme"),
            category=self.t("cat_appearance"),
            shortcut="Ctrl+D",
            callback=self.toggle_theme,
            keywords=["theme", "dark", "light", "mode", "color", "appearance"],
            icon="🎨",
        ))
        self.commands.register(Command(
            id="lang:toggle",
            title=self.t("cmd_toggle_language"),
            category=self.t("cat_settings"),
            shortcut="Ctrl+L",
            callback=self.toggle_language,
            keywords=["language", "english", "hinglish", "switch", "translate", "bhasha"],
            icon="🌐",
        ))
        self.commands.register(Command(
            id="voice:toggle",
            title=self.t("cmd_toggle_voice"),
            category=self.t("cat_voice"),
            shortcut="Ctrl+Shift+S",
            callback=self.toggle_voice,
            keywords=["voice", "speech", "mute", "unmute", "sound", "awaaz"],
            icon="🔊",
        ))
        self.commands.register(Command(
            id="voice:settings",
            title=self.t("cmd_voice_settings"),
            category=self.t("cat_voice"),
            shortcut="Ctrl+,",
            callback=self.open_voice_settings,
            keywords=["voice", "settings", "rate", "speed", "volume"],
            icon="⚙️",
        ))
        self.commands.register(Command(
            id="nav:prev_chat",
            title=self.t("cmd_prev_chat"),
            category=self.t("cat_navigation"),
            shortcut="Ctrl+Up",
            callback=self.navigate_previous_chat,
            keywords=["previous", "up", "back", "earlier", "pichli"],
            icon="⬆️",
        ))
        self.commands.register(Command(
            id="nav:next_chat",
            title=self.t("cmd_next_chat"),
            category=self.t("cat_navigation"),
            shortcut="Ctrl+Down",
            callback=self.navigate_next_chat,
            keywords=["next", "down", "forward", "later", "agli"],
            icon="⬇️",
        ))
        self.commands.register(Command(
            id="help:shortcuts",
            title=self.t("cmd_shortcuts_help"),
            category=self.t("cat_help"),
            shortcut="F1",
            callback=self.open_shortcuts_help,
            keywords=["shortcuts", "hotkeys", "keys", "help", "cheat sheet"],
            icon="⌨️",
        ))
        self.commands.register(Command(
            id="app:quit",
            title=self.t("cmd_quit"),
            category=self.t("cat_app"),
            shortcut="Ctrl+Q",
            callback=self.close,
            keywords=["quit", "exit", "close", "bye", "band"],
            icon="🚪",
        ))

    def navigate_previous_chat(self):
        """Switch to previous conversation in the history list."""
        count = self.history_list.count()
        if count <= 1:
            return
        row = self.history_list.currentRow()
        new_row = row - 1 if row > 0 else count - 1
        item = self.history_list.item(new_row)
        if item:
            self.history_list.setCurrentItem(item)
            self.select_chat(item)

    def navigate_next_chat(self):
        """Switch to next conversation in the history list."""
        count = self.history_list.count()
        if count <= 1:
            return
        row = self.history_list.currentRow()
        new_row = row + 1 if row < count - 1 else 0
        item = self.history_list.item(new_row)
        if item:
            self.history_list.setCurrentItem(item)
            self.select_chat(item)

    def handle_escape(self):
        """Global escape key handler."""
        if getattr(self, "palette_dialog", None) and self.palette_dialog.isVisible():
            self.palette_dialog.reject()
            return
        if getattr(self, "shortcuts_dialog", None) and self.shortcuts_dialog.isVisible():
            self.shortcuts_dialog.reject()
            return
        if getattr(self, "voice_dialog", None) and self.voice_dialog.isVisible():
            self.voice_dialog.reject()
            return
        if self.tts.speaking:
            self.stop_speaking()
            return
        if getattr(self, "is_streaming", False):
            self.stop_generating()
            return

    def sidebar_button(self, layout, slot):
        button = QPushButton()
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(slot)
        layout.addWidget(button)
        return button

    def eventFilter(self, watched, event):
        if hasattr(self, "resize_timer") and self.resize_timer and watched is self.scroll.viewport() and event.type() == QEvent.Resize:
            self.resize_timer.start()  # re-fit bubbles once resizing settles
        return super().eventFilter(watched, event)

    def on_scroll_range(self, _minimum, maximum):
        if self._stick_to_bottom:
            self.scroll.verticalScrollBar().setValue(maximum)

    def scroll_to_bottom(self):
        # The new size is only known after the layout runs, so keep following it for a moment.
        self._stick_to_bottom = True
        self.scroll.verticalScrollBar().setValue(self.scroll.verticalScrollBar().maximum())
        QTimer.singleShot(300, self, self.stop_sticking)

    def stop_sticking(self):
        self._stick_to_bottom = False

    # ---------- Theme and language ----------
    def bubble_font(self):
        font = self.font()
        font.setPointSize(BUBBLE_PT)
        return font

    def mono_family(self):
        if self._mono is None:
            self._mono = QFontDatabase.systemFont(QFontDatabase.FixedFont).family()
        return self._mono

    @property
    def colors(self):
        return core.DARK if self.dark_mode else core.LIGHT

    def apply_theme(self):
        c = self.colors
        widgets = [
            (self.root, c["bg"]), (self.main, c["bg"]), (self.sidebar, c["sidebar"]),
            (self.content, c["bg"]), (self.header, c["accent"]), (self.chat_area, c["bg"]),
            (self.canvas, c["bg"]), (self.messages_frame, c["bg"]), (self.bottom, c["bg"]),
            (self.input_row, c["bg"]), (self.hud_container, c["bg"])
        ]
        for widget, color in widgets:
            widget.configure(bg=color)
        for widget in [self.brand, self.tagline, self.history_label]:
            widget.configure(bg=c["sidebar"], fg=c["text"])
        self.brand.configure(fg=c["accent"])
        self.tagline.configure(fg=c["muted"])
        self.history_label.configure(fg=c["muted"])
        self.header_title.configure(bg=c["accent"], fg="white")
        self.status.configure(bg=c["accent"], fg="#D1FAE5")
        self.stop_btn.configure(bg=c["accent2"], fg="white", activebackground=c["danger"],
                                activeforeground=c["accent2"], cursor="hand2")
        self.retry_btn.configure(bg=c["accent2"], fg="white", activebackground=c["danger"],
                                 activeforeground="white", cursor="hand2")
        self._sync_connection_ui(self._status[0])
        self.export_btn.configure(bg=c["accent2"], fg="white", activebackground=c["accent"],
                                  activeforeground="white", cursor="hand2")
        self.persona_header_btn.configure(bg=c["panel"], fg=c["text"], activebackground=c["border"],
                                          activeforeground=c["text"], cursor="hand2")
        self.workspace_btn.configure(bg=c["panel"], fg=c["text"], activebackground=c["border"],
                                     activeforeground=c["text"], cursor="hand2")
        t_bg = c["accent2"] if getattr(self, "tools_enabled", False) else c["panel"]
        t_fg = "white" if getattr(self, "tools_enabled", False) else c["text"]
        self.tools_btn.configure(bg=t_bg, fg=t_fg, activebackground=c["border"],
                                 activeforeground=c["text"], cursor="hand2")
        self.history_list.configure(bg=c["sidebar"], fg=c["text"],
                                    selectbackground=c["accent"], selectforeground="white")
        for btn in [self.new_btn, self.theme_btn, self.voice_btn, self.language_btn,
                    self.voice_settings_btn, self.persona_studio_btn, self.prompts_btn,
                    self.workflow_btn, self.snippets_btn, self.vault_btn, self.arena_btn,
                    self.diagnostics_btn, self.diff_btn, self.macros_btn, self.kb_btn, self.tree_btn, self.memory_btn]:
            btn.configure(bg=c["accent"], fg="white", activebackground=c["accent2"],
                          activeforeground="white", cursor="hand2")
        self.voice_btn.configure(text=self.voice_button_text())
        self.clear_btn.configure(bg=c["danger"], fg=c["accent2"], activebackground=c["danger"],
                                 activeforeground=c["text"], cursor="hand2")
        self.input_box.configure(bg=c["entry"], fg=c["text"], insertbackground=c["text"])
        mic_bg = c["accent2"] if self.stt.is_listening else c["accent"]
        self.mic_btn.configure(bg=mic_bg, fg="white", activebackground=c["accent2"],
                               activeforeground="white", cursor="hand2")
        self.waveform_hud.set_theme(c)
        doc_bg = c["panel"] if getattr(self, "attached_doc", None) else c["sidebar"]
        doc_fg = c["accent"] if getattr(self, "attached_doc", None) else c["muted"]
        self.attach_doc_btn.configure(bg=doc_bg, fg=doc_fg, activebackground=c["border"],
                                      activeforeground=c["text"], cursor="hand2")
        img_bg = c["panel"] if getattr(self, "pending_images", None) else c["sidebar"]
        img_fg = c["accent"] if getattr(self, "pending_images", None) else c["muted"]
        self.attach_img_btn.configure(bg=img_bg, fg=img_fg, activebackground=c["border"],
                                      activeforeground=c["text"], cursor="hand2")
        self.clip_btn.configure(bg=c["sidebar"], fg=c["muted"], activebackground=c["border"],
                                activeforeground=c["text"], cursor="hand2")
        priv_bg = c["sidebar"] if self.privacy_mode == "off" else c["panel"]
        priv_fg = c["muted"] if self.privacy_mode == "off" else c["accent"]
        self.privacy_btn.configure(bg=priv_bg, fg=priv_fg, activebackground=c["border"],
                                   activeforeground=c["text"], cursor="hand2")
        self.send_btn.configure(bg=c["accent"], fg="white", activebackground=c["accent2"],
                                activeforeground="white", cursor="hand2")
        self.theme_btn.configure(text=self.theme_button_text())
        self.update_voice_window()
        self.refresh_history_list()
        self.display_chat()
        QApplication.instance().setStyleSheet(load_stylesheet(self.dark_mode))
        app = QApplication.instance()
        if app:
            app.setStyleSheet(load_stylesheet(self.dark_mode))
        self.theme_btn.setText(self.theme_button_text())
        self.display_chat()  # reply bubbles carry theme colours in their rich text

    def toggle_theme(self):
        self.dark_mode = not self.dark_mode
        self.save_settings()
        self.apply_theme()

    def t(self, key, **kwargs):
        """Look up a user-facing string in the currently selected language."""
        return get_string(self.language, key, **kwargs)

    def voice_button_text(self):
        return self.t("voice_on" if self.voice_enabled else "voice_off")

    def theme_button_text(self):
        return self.t("theme_to_light" if self.dark_mode else "theme_to_dark")

    def toggle_language(self):
        self.language = next_language(self.language)
        self.save_settings()
        self.apply_language()

    def apply_language(self):
        # Set every piece of visible text from the strings dictionary.
        self.new_btn.setText(self.t("new_chat_btn"))
        if hasattr(self, "palette_btn"):
            self.palette_btn.setText(self.t("command_palette_btn"))
        self.history_label.setText(self.t("history_label"))
        self.search_entry.setPlaceholderText(self.t("search_placeholder"))
        self.clear_btn.setText(self.t("clear_chat_btn"))
        self.persona_sidebar_btn.setText(self.t("sidebar_personas"))
        self.persona_label.setText(self.t("persona_label"))
        self.persona_btn.setToolTip(self.t("persona_manage_title"))
        self.voice_btn.setText(self.voice_button_text())
        self.voice_settings_btn.setText(self.t("voice_settings_btn"))
        if hasattr(self, "live_voice_btn"):
            self.live_voice_btn.setText(self.t("live_voice_btn"))
        self.language_btn.setText(self.t("language_btn", name=self.t("language_name")))
        self.theme_btn.setText(self.theme_button_text())
        self.header_title.setText(self.t("header_title"))
        self.auto_btn.setText(self.t("auto_btn"))
        self.ext_btn.setText(self.t("ext_btn"))
        self.kb_btn.setText(self.t("kb_btn"))
        self.send_btn.setText(self.t("send_btn"))
        if hasattr(self, "attach_btn"):
            self.attach_btn.setToolTip(self.t("attach_file_btn"))
        if hasattr(self, "commands"):
            self.register_commands()
        self.update_model_button_text()
        if self.voice_dialog is not None:
            self.voice_dialog.retranslate()
        if getattr(self, "live_voice_dialog", None) is not None:
            self.live_voice_dialog.retranslate()
        if self.persona_dialog is not None:
            self.persona_dialog.retranslate()
        self.refresh_personas_ui()
        key, kwargs = self._status
        self.set_status(key, **kwargs)
        self.display_chat()  # Redraw so the welcome screen and "You" labels switch too.

    def set_status(self, key, **kwargs):
        # Store the key (not the text) so a language switch can re-translate the status line.
        self._status = (key, kwargs)
        try:
            self.status.setText("• " + self.t(key, **kwargs))
        except Exception:
            pass

    def save_settings(self):
        core.save_settings(self.settings_file, dark_mode=self.dark_mode,
                           voice_enabled=self.voice_enabled, language=self.language,
                           voice_rate=self.voice_rate, voice_volume=self.voice_volume,
                           voice_id=self.voice_id, default_model=getattr(self, "current_model", DEFAULT_MODEL))

    def save_history(self):
        try:
            core.save_history(self.chats, self.history_file)
        except (OSError, TypeError, ValueError) as error:
            self.set_status("status_save_error", error=error)

    def open_history_import(self):
        """Preview a portable JSON import and commit only after an explicit choice."""
        if self.busy or getattr(self, "is_streaming", False) or self.tasks:
            QMessageBox.information(self, "Import unavailable",
                                    "Wait for active tasks to finish before importing conversations.")
            return
        import_path, _ = QFileDialog.getOpenFileName(
            self, "Import conversations", "", "Conversation JSON (*.json)"
        )
        if not import_path:
            return
        try:
            preview = preview_import(import_path, self.history_file)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Import unavailable", str(error))
            return

        dialog = QMessageBox(self)
        dialog.setWindowTitle("Preview conversation import")
        dialog.setText(
            f"New: {preview.new}\nDuplicates: {preview.duplicate}\n"
            f"ID conflicts: {preview.conflicting}\nRejected records: {preview.rejected}"
        )
        skip_button = dialog.addButton("Import, skip conflicts", QMessageBox.AcceptRole)
        fork_button = None
        if preview.conflicting:
            fork_button = dialog.addButton("Import, fork conflicts", QMessageBox.AcceptRole)
        dialog.addButton(QMessageBox.Cancel)
        dialog.exec()
        if dialog.clickedButton() is None or dialog.clickedButton() not in (skip_button, fork_button):
            return
        choice = "fork" if dialog.clickedButton() is fork_button else "skip"
        try:
            result = commit_import(import_path, self.history_file,
                                   conflict=choice, held_lock=self.history_lock,
                                   expected_fingerprint=preview.fingerprint)
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, "Import failed", str(error))
            return
        if result.new or (choice == "fork" and result.conflicting):
            self.chats = core.load_history(self.history_file)
            self.refresh_history_list()
            self.display_chat()
        QMessageBox.information(self, "Import complete",
                                f"Imported {result.new} new and "
                                f"{result.conflicting if choice == 'fork' else 0} forked conversations.")

    # ---------- Voice ----------
    def open_live_voice(self):
        if self.live_voice_dialog is None:
            self.live_voice_dialog = LiveVoiceDialog(self)
        self.live_voice_dialog.show()
        self.live_voice_dialog.raise_()
        self.live_voice_dialog.activateWindow()

    def toggle_voice(self):
        self.voice_enabled = not self.voice_enabled
        if not self.voice_enabled:
            self.tts.stop()  # Muting silences the current reply immediately.
        self.voice_btn.setText(self.voice_button_text())
        self.save_settings()

    def stop_speaking(self):
        self.tts.stop()
        self.poll_speech()  # hide the Stop button right away

    def read_aloud(self, text):
        # Reads exactly this message. Works even when the sidebar Voice toggle is off,
        # because the user asked for it explicitly. Replaces anything already being read.
        if not self.tts.available:
            return
        self.tts.stop()
        self.tts.speak(plain_text(text))  # without ** # ` and other Markdown symbols
        self.poll_speech(reschedule=False)

    def poll_speech(self, reschedule=True):
        # Keep the Stop button and the Read aloud buttons in step with the speech engine.
        speaking = self.tts.speaking
        if speaking and not self.stop_shown:
            self.stop_btn.pack(side="right", padx=(0, 4))
            self.stop_shown = True
        elif not speaking and self.stop_shown:
            self.stop_btn.pack_forget()
            self.stop_shown = False
        state = "normal" if (self.tts.available or self.stt.has_mic or self.stt.has_recognizer) else "disabled"
        self.voice_settings_btn.configure(state=state)
        for btn in self.read_buttons:
            try:
                btn.configure(state=state)
            except tk.TclError:
                pass  # its bubble was already redrawn
        if reschedule:
            self.root.after(200, self.poll_speech)

    # ---------- Voice Settings window ----------
    def voice_labels(self):
        """Dropdown labels: the default entry first, then every installed voice (names made unique)."""
        labels, ids, seen = [self.t("voice_default_name")], [None], {}
        for vid, name in self.tts.voices:
            seen[name] = seen.get(name, 0) + 1
            labels.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
            ids.append(vid)
        return labels, ids

    def open_voice_settings(self):
        if not (self.tts.available or self.stt.has_mic or self.stt.has_recognizer):
            return
        if self.voice_win is not None:
            self.voice_win.lift()
            self.voice_win.focus_set()
            return
        win = tk.Toplevel(self.root)
        win.resizable(False, False)
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", self.close_voice_settings)
        self.voice_win = win
        labels, ids = self.voice_labels()
        # A saved voice that is no longer installed shows (and plays) as the default.
        index = ids.index(self.voice_id) if self.voice_id in ids else 0
        self.voice_choice = tk.StringVar(value=labels[index])
        w = self.vw = {"win": win}
        if self.tts.available:
            w["rate_label"] = tk.Label(win, font=("Segoe UI", 10, "bold"), anchor="w")
            w["rate"] = tk.Scale(win, from_=RATE_MIN, to=RATE_MAX, resolution=5, orient="horizontal",
                                 showvalue=False, length=300, highlightthickness=0, bd=0)
            w["volume_label"] = tk.Label(win, font=("Segoe UI", 10, "bold"), anchor="w")
            w["volume"] = tk.Scale(win, from_=0, to=100, resolution=5, orient="horizontal",
                                   showvalue=False, length=300, highlightthickness=0, bd=0)
            w["voice_label"] = tk.Label(win, font=("Segoe UI", 10, "bold"), anchor="w")
            w["voice"] = tk.OptionMenu(win, self.voice_choice, *labels, command=self.on_voice_pick)
            w["test"] = Button(win, command=self.test_voice, relief="flat",
                                  font=("Segoe UI", 10, "bold"), pady=8)
            # Set the starting positions first, then attach the callbacks, so opening the
            # window never rewrites the saved values.
            w["rate"].set(self.voice_rate)
            w["volume"].set(round(self.voice_volume * 100))
            w["rate"].configure(command=self.on_rate_change)
            w["volume"].configure(command=self.on_volume_change)
            for slider in (w["rate"], w["volume"]):
                slider.bind("<ButtonRelease-1>", lambda _e: self.save_settings())
                slider.bind("<KeyRelease>", lambda _e: self.save_settings())
            for key in ("rate_label", "rate", "volume_label", "volume", "voice_label", "voice"):
                w[key].pack(fill="x", padx=20, pady=(14, 0) if key.endswith("label") else (2, 0))
            w["test"].pack(fill="x", padx=20, pady=(18, 6))

        # STT Dictation Section
        w["stt_section_label"] = tk.Label(win, font=("Segoe UI", 10, "bold"), anchor="w")
        w["stt_punct_var"] = tk.BooleanVar(value=self.stt_auto_punctuate)
        w["stt_punct"] = tk.Checkbutton(win, variable=w["stt_punct_var"],
                                        command=self.on_stt_setting_change, anchor="w",
                                        relief="flat", highlightthickness=0)
        w["stt_silence_var"] = tk.BooleanVar(value=self.stt_silence_detection)
        w["stt_silence"] = tk.Checkbutton(win, variable=w["stt_silence_var"],
                                          command=self.on_stt_setting_change, anchor="w",
                                          relief="flat", highlightthickness=0)
        w["stt_noise_var"] = tk.BooleanVar(value=self.stt_noise_suppression)
        w["stt_noise"] = tk.Checkbutton(win, variable=w["stt_noise_var"],
                                        command=self.on_stt_setting_change, anchor="w",
                                        relief="flat", highlightthickness=0)
        w["stt_hotkey_label"] = tk.Label(win, font=("Segoe UI", 9), anchor="w")

        w["stt_section_label"].pack(fill="x", padx=20, pady=(14, 4))
        w["stt_punct"].pack(fill="x", padx=20, pady=2)
        w["stt_silence"].pack(fill="x", padx=20, pady=2)
        w["stt_noise"].pack(fill="x", padx=20, pady=2)
        w["stt_hotkey_label"].pack(fill="x", padx=20, pady=(4, 12))

        w["close"] = Button(win, command=self.close_voice_settings, relief="flat", pady=8)
        w["close"].pack(fill="x", padx=20, pady=(0, 18))
        self.update_voice_window()

    def update_voice_window(self):
        # Re-apply text (language) and colours (theme) to the window if it is open.
        if self.voice_win is None:
            return
        w, c = self.vw, self.colors
        w["win"].title(self.t("voice_settings_title"))
        w["win"].configure(bg=c["bg"])
        if self.tts.available and "rate_label" in w:
            self.update_voice_value_labels()
            w["voice_label"].configure(text=self.t("voice_choice_label"))
            w["test"].configure(text=self.t("voice_test_btn"))
            for key in ("rate_label", "volume_label", "voice_label"):
                w[key].configure(bg=c["bg"], fg=c["text"])
            for key in ("rate", "volume"):
                w[key].configure(bg=c["bg"], fg=c["text"], troughcolor=c["border"],
                                 activebackground=c["accent2"])
            w["voice"].configure(bg=c["panel"], fg=c["text"], activebackground=c["accent"],
                                 activeforeground="white", highlightthickness=0, relief="flat")
            w["voice"]["menu"].configure(bg=c["panel"], fg=c["text"], activebackground=c["accent"],
                                         activeforeground="white")
            w["test"].configure(bg=c["accent"], fg="white", activebackground=c["accent2"],
                                activeforeground="white", cursor="hand2")
            labels, ids = self.voice_labels()
            menu = w["voice"]["menu"]
            menu.delete(0, "end")
            for label in labels:
                menu.add_command(label=label, command=lambda lb=label: self.on_voice_pick(lb))
            index = ids.index(self.voice_id) if self.voice_id in ids else 0
            self.voice_choice.set(labels[index])

        if "stt_section_label" in w:
            w["stt_section_label"].configure(text=self.t("stt_settings_section"), bg=c["bg"], fg=c["text"])
            w["stt_punct"].configure(text=self.t("stt_auto_punctuate_label"), bg=c["bg"], fg=c["text"],
                                     activebackground=c["bg"], activeforeground=c["text"],
                                     selectcolor=c["panel"])
            w["stt_silence"].configure(text=self.t("stt_silence_detect_label"), bg=c["bg"], fg=c["text"],
                                       activebackground=c["bg"], activeforeground=c["text"],
                                       selectcolor=c["panel"])
            w["stt_noise"].configure(text=self.t("stt_noise_suppress_label"), bg=c["bg"], fg=c["text"],
                                     activebackground=c["bg"], activeforeground=c["text"],
                                     selectcolor=c["panel"])
            w["stt_hotkey_label"].configure(text=self.t("stt_hotkey_label", hotkey="Ctrl+Space"),
                                            bg=c["bg"], fg=c["muted"])

        w["close"].configure(text=self.t("voice_close_btn"))
        w["close"].configure(bg=c["danger"], fg=c["accent2"], activebackground=c["danger"],
                             activeforeground=c["text"], cursor="hand2")

    def on_stt_setting_change(self):
        w = self.vw
        if not w:
            return
        self.stt_auto_punctuate = bool(w["stt_punct_var"].get())
        self.stt_silence_detection = bool(w["stt_silence_var"].get())
        self.stt_noise_suppression = bool(w["stt_noise_var"].get())
        self.stt.apply_settings(
            silence_timeout=self.stt_silence_timeout if self.stt_silence_detection else 999.0,
            noise_suppression=self.stt_noise_suppression,
            auto_punctuate=self.stt_auto_punctuate,
        )
        self.save_settings()

    def update_voice_value_labels(self):
        w = self.vw
        w["rate_label"].configure(text=self.t("voice_rate_label", value=self.voice_rate))
        w["volume_label"].configure(
            text=self.t("voice_volume_label", value=round(self.voice_volume * 100)))
        self.poll_speech()

    def test_voice(self):
        # Plays a short sample with the current settings, even if the Voice toggle is off.
        if not self.tts.available:
            return
        self.tts.stop()
        self.tts.speak(self.t("voice_test_sample"))
        self.poll_speech()

    def poll_speech(self):
        # Keep the Stop button and the Read aloud buttons in step with the speech engine.
        self.stop_btn.setVisible(bool(self.tts.speaking))
        available = bool(self.tts.available)
        self.voice_settings_btn.setEnabled(available)
        for bubble in self.bubbles:
            if bubble.read_btn is not None:
                bubble.read_btn.setEnabled(available)

    def push_voice_settings(self):
        # Hand the current values to the speech thread. Cheap, so it is safe on every slider tick.
        self.tts.apply_settings(self.voice_rate, self.voice_volume, self.voice_id)

    def open_voice_settings(self):
        if not self.tts.available:
            return
        if self.voice_dialog is None:
            self.voice_dialog = VoiceSettingsDialog(self)
        self.voice_dialog.show()
        self.voice_dialog.raise_()
        self.voice_dialog.activateWindow()

    # ---------- Personas ----------
    def current_persona(self):
        chat = self.current_chat()
        persona_id = (chat.get("persona") if chat else None) or "default"
        return self.persona_manager.get(persona_id)

    def set_chat_persona(self, persona_id):
        chat = self.current_chat()
        if chat:
            chat["persona"] = persona_id
            self.save_history()
        self.refresh_personas_ui()

    def refresh_personas_ui(self):
        if not hasattr(self, "persona_combo"):
            return
        self.persona_combo.blockSignals(True)
        self.persona_combo.clear()
        if hasattr(self.persona_manager, "list_personas"):
            personas = self.persona_manager.list_personas()
        elif hasattr(self.persona_manager, "all"):
            personas = self.persona_manager.all()
        else:
            personas = []
        current_id = self.current_persona().id if hasattr(self, "current_persona") else "default"
        active_index = 0
        for idx, p in enumerate(personas):
            label = p.display_label if callable(p.display_label) else p.display_label
            self.persona_combo.addItem(label, p.id)
            if p.id == current_id:
                active_index = idx
        self.persona_combo.setCurrentIndex(active_index)
        self.persona_combo.blockSignals(False)

    def on_persona_picked(self, index):
        if index < 0:
            return
        persona_id = self.persona_combo.itemData(index)
        if not persona_id:
            return
        chat = self.current_chat()
        if chat and chat.get("persona") != persona_id:
            chat["persona"] = persona_id
            self.save_history()

    def open_persona_manager(self):
        if self.persona_dialog is None:
            self.persona_dialog = PersonaDialog(self)
        self.persona_dialog.show()
        self.persona_dialog.raise_()
        self.persona_dialog.activateWindow()

    def open_automation_dialog(self):
        if getattr(self, "automation_dialog", None) is None:
            self.automation_dialog = AutomationDialog(self, self.task_store, self.scheduler)
        self.automation_dialog.show()
        self.automation_dialog.raise_()
        self.automation_dialog.activateWindow()

    def update_route_badge(self, decision):
        if hasattr(self, "route_btn"):
            self.route_btn.setText(f"🧭 {decision.task}" if not decision.override_used else "🧭 manual")
            self.route_btn.setToolTip(f"{decision.badge}\n{decision.reason}")

    def open_router_dialog(self):
        if getattr(self, "router_dialog", None) is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Multi-Model Task Router")
            dlg.resize(520, 420)
            layout = QVBoxLayout(dlg)

            toggle_row = QHBoxLayout()
            toggle_btn = QPushButton("Auto-Routing: ON" if self.model_router.enabled else "Auto-Routing: OFF")
            status_lbl = QLabel(f"Default: {self.model_router.default_model}")
            toggle_row.addWidget(toggle_btn)
            toggle_row.addWidget(status_lbl)
            toggle_row.addStretch(1)
            layout.addLayout(toggle_row)

            editors = {}
            for task in ROUTER_TASKS:
                row = QHBoxLayout()
                lbl = QLabel(f"{task.title()}:")
                lbl.setFixedWidth(85)
                pref_edit = QLineEdit()
                pref_edit.setPlaceholderText("preferred models (comma-separated)")
                fb_edit = QLineEdit()
                fb_edit.setPlaceholderText("fallback models")
                rule = self.model_router.rules.get(task)
                if rule:
                    pref_edit.setText(", ".join(rule.preferred_models))
                    fb_edit.setText(", ".join(rule.fallback_models))
                row.addWidget(lbl)
                row.addWidget(pref_edit, 1)
                row.addWidget(fb_edit, 1)
                layout.addLayout(row)
                editors[task] = (pref_edit, fb_edit)

            log_box = QPlainTextEdit()
            log_box.setReadOnly(True)
            log_box.setMaximumHeight(110)
            log_box.setPlaceholderText("Recent routing decisions will appear here.")
            layout.addWidget(log_box, 1)

            btn_row = QHBoxLayout()
            save_btn = QPushButton("Save Rules")
            close_btn = QPushButton("Close")
            btn_row.addWidget(save_btn)
    def open_usage_dialog(self):
        if getattr(self, "usage_dialog", None) is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Local Usage & Budget Summary")
            dlg.resize(480, 380)
            layout = QVBoxLayout(dlg)

            range_row = QHBoxLayout()
            today_btn = QPushButton("Today")
            week_btn = QPushButton("7 Days")
            refresh_btn = QPushButton("Refresh")
            range_row.addWidget(today_btn)
            range_row.addWidget(week_btn)
            range_row.addStretch(1)
            range_row.addWidget(refresh_btn)
            layout.addLayout(range_row)

            summary_box = QPlainTextEdit()
            summary_box.setReadOnly(True)
            layout.addWidget(summary_box, 1)

            btn_row = QHBoxLayout()
            reset_btn = QPushButton("Reset Log")
            reset_btn.setProperty("variant", "danger")
            close_btn = QPushButton("Close")
            btn_row.addWidget(reset_btn)
    def toggle_message_bookmark(self, message_index, text, role="assistant", tags=None):
        chat = self.current_chat()
        if not chat or message_index is None:
            return False, None
        pinned, bm = self.bookmark_store.toggle_pin(
            chat_id=chat["id"],
            message_index=message_index,
            excerpt=text,
            tags=tags,
            role=role,
            chat_title=chat.get("title", ""),
        )
        if getattr(self, "bookmarks_dialog", None) is not None and self.bookmarks_dialog.isVisible():
            self._refresh_bookmarks_drawer()
        return pinned, bm

    def jump_to_bookmark(self, bookmark):
        chat = self.find_chat(bookmark.chat_id)
        if chat is None:
            return False
        self.tts.stop()
        self.current_id = bookmark.chat_id
        self.draft_chat = None
        self.current_persona_id = chat.get("persona_id", "default")
        self.update_persona_ui()
        self.display_chat()
        if 0 <= bookmark.message_index < len(self.bubbles):
            self.scroll.ensureWidgetVisible(self.bubbles[bookmark.message_index])
        return True

    def _refresh_bookmarks_drawer(self):
        dlg = getattr(self, "bookmarks_dialog", None)
        if dlg is None:
            return
        selected_tag = dlg._tag_combo.currentData() or ""
        query = dlg._search_edit.text().strip()
        dlg._tag_combo.blockSignals(True)
        dlg._tag_combo.clear()
        dlg._tag_combo.addItem("All topics", "")
        for tag in self.bookmark_store.all_tags():
            dlg._tag_combo.addItem(f"#{tag}", tag)
        idx = dlg._tag_combo.findData(selected_tag)
        dlg._tag_combo.setCurrentIndex(idx if idx >= 0 else 0)
        dlg._tag_combo.blockSignals(False)

        items = self.bookmark_store.list_bookmarks(tag=selected_tag or None, query=query or None)
        dlg._list.clear()
        for bm in items:
            tag_str = ("  " + " ".join(f"#{t}" for t in bm.tags)) if bm.tags else ""
            title = bm.chat_title or bm.chat_id[:8]
            row = QListWidgetItem(f"★ [{title} #{bm.message_index}]{tag_str}\n    {bm.excerpt}")
            row.setData(Qt.UserRole, bm.id)
            dlg._list.addItem(row)

    def open_bookmarks_drawer(self):
        if getattr(self, "bookmarks_dialog", None) is None:
            dlg = QDialog(self)
            dlg.setWindowTitle("Pinned & Bookmarked Answers")
            dlg.resize(520, 480)
            layout = QVBoxLayout(dlg)

            filter_row = QHBoxLayout()
            search_edit = QLineEdit()
            search_edit.setPlaceholderText("Filter pinned answers…")
            tag_combo = QComboBox()
            tag_combo.addItem("All topics", "")
            filter_row.addWidget(search_edit, 1)
            filter_row.addWidget(tag_combo)
            layout.addLayout(filter_row)

            bm_list = QListWidget()
            layout.addWidget(bm_list, 1)

            btn_row = QHBoxLayout()
            jump_btn = QPushButton("Jump to Chat")
            unpin_btn = QPushButton("Unpin")
            unpin_btn.setProperty("variant", "danger")
            close_btn = QPushButton("Close")
            btn_row.addWidget(jump_btn)
            btn_row.addWidget(unpin_btn)
            btn_row.addStretch(1)
            btn_row.addWidget(close_btn)
            layout.addLayout(btn_row)

            def _toggle():
                new_state = self.model_router.set_enabled(not self.model_router.enabled)
                toggle_btn.setText("Auto-Routing: ON" if new_state else "Auto-Routing: OFF")

            def _save():
                for t, (p_ed, f_ed) in editors.items():
                    prefs = [m.strip() for m in p_ed.text().split(",") if m.strip()]
                    fbs = [m.strip() for m in f_ed.text().split(",") if m.strip()]
                    self.model_router.set_rule(t, prefs, fbs)
                _refresh_log()

            def _refresh_log():
                items = self.model_router.recent_decisions(limit=8)
                log_box.setPlainText("\n".join(f"{d.badge} ({d.latency_ms:.1f} ms) - {d.reason}" for d in items))

            toggle_btn.clicked.connect(_toggle)
            save_btn.clicked.connect(_save)
            close_btn.clicked.connect(dlg.close)
            dlg._refresh_log = _refresh_log
            self.router_dialog = dlg

        self.router_dialog._refresh_log()
        self.router_dialog.show()
        self.router_dialog.raise_()
        self.router_dialog.activateWindow()

    def open_memory_dialog(self):
        if getattr(self, "memory_dialog", None) is None:
            from memory_dialog import MemoryManagerDialog
            self.memory_dialog = MemoryManagerDialog(self)
        self.memory_dialog.show()
        self.memory_dialog.raise_()
        self.memory_dialog.activateWindow()

    def _get_time_capsule_store(self) -> TimeCapsuleStore:
        if getattr(self, "time_capsule_store", None) is None:
            vault = getattr(self, "vault", None)
            pw_provider = (lambda: vault.current_passphrase if vault and vault.is_vault_enabled() and not vault.is_locked else None) if vault else None
            self.time_capsule_store = TimeCapsuleStore(vault_passphrase_provider=pw_provider)
        return self.time_capsule_store

    def open_time_capsule_dialog(self):
        from time_capsule_dialog import TimeCapsuleDialog
        store = self._get_time_capsule_store()
        if getattr(self, "time_capsule_dialog", None) is None:
            self.time_capsule_dialog = TimeCapsuleDialog(
                self,
                store,
                chats_provider=lambda: getattr(self, "chats", []),
            )
        else:
            self.time_capsule_dialog.refresh()
        self.time_capsule_dialog.show()
        self.time_capsule_dialog.raise_()
        self.time_capsule_dialog.activateWindow()

    def open_extensions_dialog(self):
        if getattr(self, "extensions_dialog", None) is None:
            self.extensions_dialog = ExtensionsManagerDialog(self, self.extension_manager)
        self.extensions_dialog.populate_cards()
        self.extensions_dialog.show()
        self.extensions_dialog.raise_()
        self.extensions_dialog.activateWindow()

    def open_kb_dialog(self):
        if getattr(self, "kb_dialog", None) is None:
            self.kb_dialog = KnowledgeBaseDialog(self, self.kb)
        self.kb_dialog.refresh_list()
        self.kb_dialog.show()
        self.kb_dialog.raise_()
        self.kb_dialog.activateWindow()

    def restore_from_tray(self):
        """Restore window when triggered from system tray."""
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def _execute_scheduled_task(self, task):
        chat = {
            "messages": [{"role": "user", "content": task.prompt}],
            "persona": task.persona or "default",
        }
        answer, is_error = core.ask_ollama(chat, self.language, persona=task.persona)
        return answer, is_error

    def on_scheduled_task_finished(self, task, answer, is_error):
        def handle():
            try:
                if self.closed:
                    return
                time_now = core.message_time_text()
                target = None
                if task.target_chat_id:
                    target = self.find_chat(task.target_chat_id)
                if not target:
                    target = next((c for c in self.chats if c.get("title") == "Automated Tasks"), None)
                    if not target:
                        target = core.new_chat()
                        target["title"] = "Automated Tasks"
                        self.chats.append(target)
                target["messages"].append({
                    "role": "user",
                    "content": f"⏰ [Scheduled: {task.title}]\n{task.prompt}",
                    "time": time_now,
                })
                bot_msg = {"role": "assistant", "content": answer, "time": time_now}
                if is_error:
                    bot_msg["is_error"] = True
                target["messages"].append(bot_msg)
                self.save_history()
                self.refresh_history_list()
                if self.current_id == target.get("id"):
                    self.display_chat()
                if hasattr(self, "automation_dialog") and self.automation_dialog:
                    self.automation_dialog.populate_tasks(select_id=task.id)
            except Exception:
                pass
        self.stt.shutdown()
        if getattr(self, "live_voice_dialog", None) is not None:
            self.live_voice_dialog.close()
        self.tts.shutdown()
        self.root.destroy()

    # ---------- Voice Dictation (Offline STT) ----------
    def bind_hotkeys(self):
        self.root.bind("<Control-space>", self.on_hotkey_press)
        self.root.bind("<KeyRelease-space>", self.on_hotkey_release)
        self.root.bind("<Control-Shift-V>", lambda _e: self.toggle_dictation())
        self.root.bind("<Control-Shift-v>", lambda _e: self.toggle_dictation())
        self.root.bind("<Escape>", lambda _e: self.cancel_dictation())
        self.root.bind("<Control-e>", lambda _e: self.open_export_dialog())
        self.root.bind("<Control-E>", lambda _e: self.open_export_dialog())
        self.root.bind("<Control-Shift-e>", lambda _e: self.open_export_dialog())
        self.root.bind("<Control-Shift-E>", lambda _e: self.open_export_dialog())
        self.root.bind("<Control-p>", lambda _e: self.open_persona_studio())
        self.root.bind("<Control-P>", lambda _e: self.open_persona_studio())
        self.root.bind("<Control-Shift-p>", lambda _e: self.open_persona_studio())
        self.root.bind("<Control-Shift-P>", lambda _e: self.open_persona_studio())
        self.root.bind("<Control-l>", lambda _e: self.open_vault_dialog())
        self.root.bind("<Control-L>", lambda _e: self.open_vault_dialog())
        self.root.bind("<Control-Shift-a>", lambda _e: self.open_arena_dialog())
        self.root.bind("<Control-Shift-A>", lambda _e: self.open_arena_dialog())
        self.root.bind("<Control-t>", lambda _e: self.open_prompt_library())
        self.root.bind("<Control-T>", lambda _e: self.open_prompt_library())
        self.root.bind("<Control-Shift-w>", lambda _e: self.open_workflow_dialog())
        self.root.bind("<Control-Shift-W>", lambda _e: self.open_workflow_dialog())
        self.root.bind("<Control-Shift-s>", lambda _e: self.open_snippet_shelf())
        self.root.bind("<Control-Shift-S>", lambda _e: self.open_snippet_shelf())
        self.root.bind("<Control-Shift-d>", lambda _e: self.open_diagnostics_dialog())
        self.root.bind("<Control-Shift-D>", lambda _e: self.open_diagnostics_dialog())
        self.root.bind("<Control-Shift-i>", lambda _e: self.paste_clipboard_image())
        self.root.bind("<Control-Shift-I>", lambda _e: self.paste_clipboard_image())
        self.bind_macro_hotkeys()

    def bind_macro_hotkeys(self):
        for seq in getattr(self, "_macro_bound_sequences", []):
            try:
                self.root.unbind(seq)
            except tk.TclError:
                pass
        self._macro_bound_sequences = []
        mgr = getattr(self, "macro_manager", None)
        if not mgr:
            return
        for macro in mgr.list_macros():
            seq = shortcut_to_tk_sequence(macro.shortcut)
            if not seq:
                continue
            try:
                self.root.bind(seq, lambda _e, mid=macro.id: self.run_macro(mid))
                self._macro_bound_sequences.append(seq)
            except tk.TclError:
                pass

    def mic_button_text(self):
        if self.stt.is_listening:
            return self.t("mic_btn_listening")
        if self.stt.is_transcribing:
            return self.t("mic_btn_transcribing")
        return self.t("mic_btn")

    def toggle_dictation(self):
        if not self.stt.has_mic:
            self.show_no_mic_dialog()
            return
        if not self.stt.has_recognizer:
            self.show_no_model_dialog()
            return
        if self.stt.is_listening:
            self.stop_dictation()
        else:
            self.start_dictation()

    def start_dictation(self):
        if not self.stt.has_mic:
            self.show_no_mic_dialog()
            return
        if not self.stt.has_recognizer:
            self.show_no_model_dialog()
            return
        if self.tts.speaking:
            self.tts.stop()
        self.stt.start_listening()

    def stop_dictation(self):
        self.stt.stop_listening()

    def cancel_dictation(self):
        self.stt.cancel_listening()

    def on_hotkey_press(self, _event=None):
        if not self.stt.has_mic:
            self.show_no_mic_dialog()
            return "break"
        if not self.stt.has_recognizer:
            self.show_no_model_dialog()
            return "break"
        if not self.stt.is_listening:
            self._hotkey_pressed_time = time.monotonic()
            self.start_dictation()
        return "break"

    def on_hotkey_release(self, _event=None):
        if self.stt.is_listening and self._hotkey_pressed_time > 0:
            held = time.monotonic() - self._hotkey_pressed_time
            self._hotkey_pressed_time = 0.0
            if held >= 0.4:  # Push-to-talk release
                self.stop_dictation()
        return "break"

    def on_mic_btn_press(self, _event=None):
        self._mic_btn_press_time = time.monotonic()

    def on_mic_btn_release(self, _event=None):
        if self._mic_btn_press_time > 0:
            held = time.monotonic() - self._mic_btn_press_time
            self._mic_btn_press_time = 0.0
            if held >= 0.4 and self.stt.is_listening:
                self.stop_dictation()

    def show_no_mic_dialog(self):
        messagebox.showinfo(
            self.t("mic_err_no_mic_title"),
            self.t("mic_err_no_mic_msg"),
            parent=self.root
        )

    def show_no_model_dialog(self):
        messagebox.showinfo(
            self.t("mic_err_no_model_title"),
            self.t("mic_err_no_model_msg"),
            parent=self.root
        )

    def _build_voice_command_handlers(self):
        """Return allowlisted safe local action handlers for voice commands."""

        def _read_last_reply(_match):
            chat = self.current_chat() if hasattr(self, "current_chat") else None
            messages = chat.get("messages", []) if chat else []
            for msg in reversed(messages):
                if msg.get("role") == "assistant" and msg.get("content"):
                    return self.read_aloud(msg["content"])
            return None

        def _switch_theme(match):
            target = (match.argument or "").strip().lower()
            if target == "dark" and getattr(self, "dark_mode", False):
                return None
            if target == "light" and not getattr(self, "dark_mode", True):
                return None
            if hasattr(self, "toggle_theme"):
                return self.toggle_theme()
            return None

        def _toggle_voice(match):
            target = (match.argument or "").strip().lower()
            enabled = getattr(self, "voice_enabled", False)
            if target == "on" and enabled:
                return None
            if target == "off" and not enabled:
                return None
            if hasattr(self, "toggle_voice"):
                return self.toggle_voice()
            return None

        def _summarize(match):
            extra = (match.argument or "").strip()
            prompt = f"Please summarize: {extra}" if extra else "Please summarize our conversation so far."
            if hasattr(self, "input_box"):
                try:
                    self.input_box.delete("1.0", tk.END)
                    self.input_box.insert(tk.INSERT, prompt)
                    self.input_box.focus_set()
                except Exception:
                    try:
                        self.input_box.setPlainText(prompt)
                        self.input_box.setFocus()
                    except Exception:
                        pass
            if hasattr(self, "send_message"):
                return self.send_message()
            return prompt

        return {
            "new_chat": lambda _m: self.new_chat() if hasattr(self, "new_chat") else None,
            "read_aloud": _read_last_reply,
            "stop_speaking": lambda _m: self.tts.stop() if hasattr(self, "tts") and self.tts else None,
            "switch_theme": _switch_theme,
            "summarize": _summarize,
            "clear_chat": lambda _m: self.clear_chat() if hasattr(self, "clear_chat") else None,
            "toggle_voice": _toggle_voice,
            "open_tasks": lambda _m: self.open_automation_dialog() if hasattr(self, "open_automation_dialog") else None,
            "open_memory": lambda _m: self.open_memory_dialog() if hasattr(self, "open_memory_dialog") else None,
            "open_help": lambda _m: self.open_shortcuts_help() if hasattr(self, "open_shortcuts_help") else None,
        }

    def execute_voice_command(self, match):
        """Dispatch a parsed :class:`VoiceCommandMatch` safely on the UI thread."""
        if not match or not getattr(match, "matched", False):
            return False
        _, executed, _ = self.voice_router.dispatch(match.raw_text)
        return executed

    def poll_stt(self):
        while not self.stt.event_queue.empty():
            try:
                event_type, data = self.stt.event_queue.get_nowait()
            except queue.Empty:
                break

            if event_type == "state":
                if data == STTState.LISTENING:
                    if not self.hud_shown:
                        self.hud_container.pack(fill="x", pady=(0, 8), before=self.input_row)
                        self.hud_shown = True
                    self.waveform_hud.start_listening()
                    self.mic_btn.configure(text=self.t("mic_btn_listening"),
                                           bg=self.colors["accent2"], fg="white")
                elif data == STTState.TRANSCRIBING:
                    if not self.hud_shown:
                        self.hud_container.pack(fill="x", pady=(0, 8), before=self.input_row)
                        self.hud_shown = True
                    self.waveform_hud.start_transcribing()
                    self.mic_btn.configure(text=self.t("mic_btn_transcribing"),
                                           bg=self.colors["accent2"], fg="white")
                elif data in (STTState.IDLE, STTState.ERROR):
                    if self.hud_shown:
                        self.hud_container.pack_forget()
                        self.hud_shown = False
                    self.waveform_hud.stop()
                    self.mic_btn.configure(text=self.mic_button_text(),
                                           bg=self.colors["accent"], fg="white")
            elif event_type == "level":
                rms, bars = data
                self.waveform_hud.update_levels(rms, bars)
            elif event_type == "command":
                self.execute_voice_command(data)
            elif event_type == "result":
                text = data
                if text:
                    current = self.input_box.get("1.0", "end-1c")
                    prefix = " " if current and not current.endswith((" ", "\n")) else ""
                    self.input_box.insert(tk.INSERT, prefix + text)
                    self.input_box.see(tk.INSERT)
                    self.input_box.focus_set()

        try:
            self.root.after(35, self.poll_stt)
        except Exception:
            pass

    def t(self, key, **kwargs):
        """Look up a user-facing string in the currently selected language."""
        return get_string(self.language, key, **kwargs)

    def voice_button_text(self):
        return self.t("voice_on" if self.voice_enabled else "voice_off")
        QTimer.singleShot(0, handle)

    # ---------- Chats ----------
    def make_draft(self):
        self.draft_chat = core.new_chat()
        self.draft_chat["model"] = getattr(self, "current_model", DEFAULT_MODEL)
        if hasattr(self, "persona_combo") and self.persona_combo.count() > 0:
            current_p = self.persona_combo.currentData()
            if current_p:
                self.draft_chat["persona"] = current_p
        self.current_id = self.draft_chat["id"]

    def current_chat(self):
        if self.draft_chat and self.draft_chat.get("id") == self.current_id:
            return self.draft_chat
        return self.find_chat(self.current_id)

    def apply_language(self):
        # Set every piece of visible text from the strings dictionary.
        self.new_btn.configure(text=self.t("new_chat_btn"))
        self.history_label.configure(text=self.t("history_label"))
        self.clear_btn.configure(text=self.t("clear_chat_btn"))
        self.voice_btn.configure(text=self.voice_button_text())
        self.voice_settings_btn.configure(text=self.t("voice_settings_btn"))
        self.persona_studio_btn.configure(text=self.t("persona_studio_btn"))
        self.update_voice_window()
        self.update_persona_ui()
        self.update_vault_ui()
        self.prompts_btn.configure(text=self.t("prompts_btn"))
        self.workflow_btn.configure(text=self.t("workflow_btn"))
        self.snippets_btn.configure(text=self.t("snippets_btn"))
        self.arena_btn.configure(text=self.t("arena_btn"))
        self.diagnostics_btn.configure(text=self.t("diag_btn"))
        self.diff_btn.configure(text=self.t("diff_btn"))
        self.macros_btn.configure(text=self.t("macros_btn"))
        self.kb_btn.configure(text=self.t("kb_btn"))
        self.tree_btn.configure(text=self.t("tree_btn"))
        self.memory_btn.configure(text=self.t("mem_btn"))
        self.update_voice_window()
        self.language_btn.configure(text=self.t("language_btn", name=self.t("language_name")))
        self.theme_btn.configure(text=self.theme_button_text())
        self.header_title.configure(text=self.t("header_title"))
        self.retry_btn.configure(text=self.t("retry_conn_btn"))
        self.export_btn.configure(text=self.t("export_btn"))
        self.send_btn.configure(text=self.t("send_btn"))
        self.workspace_btn.configure(text=self.workspace_button_text())
        self.tools_btn.configure(text=self.t("tools_btn_on" if getattr(self, "tools_enabled", False) else "tools_btn_off"))
        self.attach_doc_btn.configure(text=self.attach_doc_button_text())
        self.attach_img_btn.configure(text=self.t("img_attach_btn"))
        self.clip_btn.configure(text=self.t("clip_btn"))
        self.privacy_btn.configure(text=self.privacy_button_text())
        self.mic_btn.configure(text=self.mic_button_text())
        self.waveform_hud.set_texts(
            status_text=self.t("mic_hud_listening"),
            transcribing_text=self.t("mic_hud_transcribing"),
            cancel_text=self.t("mic_cancel_btn")
        )
        key, kwargs = self._status
        self.set_status(key, **kwargs)
    def find_chat(self, chat_id):
        return next((c for c in self.chats if c.get("id") == chat_id), None)

    def refresh_history_list(self):
        self.history_list.clear()
        query = self.search_entry.text().strip() if hasattr(self, "search_entry") else ""
        if not query:
            chats_to_show = list(reversed(self.chats))
            self.history_label.setText(self.t("history_label"))
        else:
            engine = SearchEngine(self.chats)
            results = engine.search(query)
            seen_ids = set()
            ordered_chats = []
            for r in results:
                if r.chat_id not in seen_ids:
                    seen_ids.add(r.chat_id)
                    chat = self.find_chat(r.chat_id)
                    if chat:
                        ordered_chats.append(chat)
            chats_to_show = ordered_chats
            if chats_to_show:
                self.history_label.setText(self.t("search_matches_count", count=len(chats_to_show)))
            else:
                self.history_label.setText(self.t("search_no_matches"))

        for chat in chats_to_show:  # newest first or ranked by search
            base_title = core.list_title(chat.get("title", core.NEW_CHAT_TITLE))
            tags = chat.get("tags") or []
            if tags:
                tag_suffix = "  " + " ".join(f"#{t}" for t in tags[:3])
                if len(tags) > 3:
                    tag_suffix += f" +{len(tags) - 3}"
                display_text = f"{base_title}{tag_suffix}"
            else:
                display_text = base_title
            item = QListWidgetItem(display_text)
            item.setData(Qt.UserRole, chat["id"])
            tooltip = chat.get("title", "")
            if tags:
                tooltip += "\nTags: " + ", ".join(f"#{t}" for t in tags)
            item.setToolTip(tooltip)
            self.history_list.addItem(item)
            if chat["id"] == self.current_id:
                item.setSelected(True)
                self.history_list.setCurrentItem(item)

    def make_draft(self):
        persona_id = getattr(self, "current_persona_id", None)
        if not persona_id and hasattr(self, "current_persona"):
            p = self.current_persona()
            persona_id = getattr(p, "id", "default")
        persona_id = persona_id or "default"
        self.draft_chat = {"id": str(uuid.uuid4()), "title": "New Chat", "messages": [],
                           "persona_id": persona_id}
        self.current_id = self.draft_chat["id"]
        if hasattr(self, "update_persona_ui"):
            self.update_persona_ui()

    def new_chat(self):
        # A blank chat is temporary. It must not create a history entry until a message is sent.
        self.tts.stop()
        self.attachments = []
        self.render_attachment_chips()
        self.make_draft()
        self.refresh_history_list()
        self.display_chat()
        self.input_box.setFocus()

    def select_chat(self, item):
        chat_id = item.data(Qt.UserRole)
        chat = self.find_chat(chat_id)
        if chat is not None and chat_id != self.current_id:
            self.tts.stop()
            self.current_id = chat_id
            self.draft_chat = None
            self.current_persona_id = chat.get("persona_id", "default")
            self.update_persona_ui()
            self.display_chat()

    def show_chat_menu(self, pos):
        item = self.history_list.itemAt(pos)
        if item is None:
            return None
        chat_id = item.data(Qt.UserRole)  # the menu acts on the chat that was clicked, not on its row
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        menu.addAction(self.t("chat_menu_export"), lambda: self.export_chat_dialog(chat_id))
        menu.addAction(self.t("chat_menu_tags"), lambda: self.manage_chat_tags(chat_id))
        menu.addSeparator()
        menu.addAction(self.t("chat_menu_rename"), lambda: self.rename_chat(chat_id))
        menu.addAction(self.t("chat_menu_delete"), lambda: self.delete_chat(chat_id))
        menu.popup(self.history_list.viewport().mapToGlobal(pos))
        return menu

    def export_chat_dialog(self, chat_id):
        chat = self.find_chat(chat_id)
        if not chat:
            return
        c = self.colors
        menu = tk.Menu(self.root, tearoff=0, bg=c["panel"], fg=c["text"],
                       activebackground=c["accent"], activeforeground="white")
        # The menu remembers the chat's id (not its row), so it acts on the chat that was clicked.
        menu.add_command(label=self.t("chat_menu_export"),
                         command=lambda cid=chat["id"]: self.open_export_dialog(cid))
        menu.add_command(label="🎭  " + self.t("persona_studio_btn"),
                         command=self.open_persona_studio)
        menu.add_command(label="🔒  " + self.t("vault_btn"),
                         command=self.open_vault_dialog)
        menu.add_command(label="⚔️  " + self.t("arena_btn"),
                         command=self.open_arena_dialog)
        menu.add_separator()
        menu.add_command(label=self.t("chat_menu_rename"),
                         command=lambda cid=chat["id"]: self.rename_chat(cid))
        menu.add_command(label=self.t("chat_menu_delete"),
                         command=lambda cid=chat["id"]: self.delete_chat(cid))
        default_title = chat.get("title", "chat")
        clean_title = "".join(c for c in default_title if c.isalnum() or c in (" ", "_", "-")).strip() or "chat"
        default_file = os.path.join(os.path.expanduser("~"), f"{clean_title}.md")
        filter_str = "Markdown (*.md);;HTML (*.html);;JSON (*.json);;Plain Text (*.txt)"
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            self.t("export_dialog_title"),
            default_file,
            filter_str
        )
        if not file_path:
            return
        ext = os.path.splitext(file_path)[1].lower().lstrip(".")
        if not ext:
            if "html" in selected_filter.lower():
                ext = "html"
            elif "json" in selected_filter.lower():
                ext = "json"
            elif "txt" in selected_filter.lower():
                ext = "txt"
            else:
                ext = "md"
            file_path = f"{file_path}.{ext}"

        try:
            export_chat(chat, ext, file_path, dark_mode=self.dark_mode)
            QMessageBox.information(
                self,
                self.t("export_success_title"),
                self.t("export_success_msg", path=file_path)
            )
        except Exception as error:
            QMessageBox.warning(
                self,
                "Export Error",
                self.t("export_error_msg", error=str(error))
            )

    def ask_chat_title(self, initial):
        """Returns the text entered, or None if it was cancelled."""
        dialog = QInputDialog(self)
        dialog.setWindowTitle(self.t("rename_dialog_title"))
        dialog.setLabelText(self.t("rename_dialog_prompt"))
        dialog.setTextValue(initial)
        dialog.setOkButtonText(self.t("rename_save_btn"))
        dialog.setCancelButtonText(self.t("rename_cancel_btn"))
        return dialog.textValue() if dialog.exec() == QDialog.Accepted else None

    def confirm(self, title, message):
        return QMessageBox.question(self, title, message) == QMessageBox.Yes

    def manage_chat_tags(self, chat_id):
        chat = self.find_chat(chat_id)
        if chat is None:
            return
        existing = ", ".join(chat.get("tags", []))
        raw_input, ok = QInputDialog.getText(
            self,
            self.t("tags_dialog_title"),
            self.t("tags_dialog_prompt"),
            text=existing,
        )
        if not ok:
            return
        new_tags = []
        for part in raw_input.split(","):
            norm = core.normalize_tag(part)
            if norm and norm not in new_tags:
                new_tags.append(norm)
        if new_tags:
            chat["tags"] = new_tags
        else:
            chat.pop("tags", None)
        self.save_history()
        self.refresh_history_list()

    def rename_chat(self, chat_id):
        chat = self.find_chat(chat_id)
        if chat is None:
            return
        new_title = self.ask_chat_title(chat.get("title", ""))
        if new_title is None:
            return  # cancelled
        new_title = core.tidy_title(new_title)
        if not new_title or new_title == chat.get("title"):
            return  # an empty name is ignored: the old title stays
        chat["title"] = new_title
        chat["is_custom_title"] = True
        self.save_history()
        self.refresh_history_list()

    def delete_chat(self, chat_id):
        chat = self.find_chat(chat_id)
        if chat is None:
            return
        if not self.confirm(self.t("delete_chat_title"),
                            self.t("delete_chat_message", title=chat.get("title", ""))):
            return
        if getattr(self, "is_streaming", False) and getattr(self, "current_stream_chat_id", None) == chat_id:
            self.stop_generating()
        was_open = chat_id == self.current_id
        self.chats = [saved for saved in self.chats if saved.get("id") != chat_id]  # only this chat goes
        if was_open:
            self.tts.stop()
            self.make_draft()  # deleting the open chat leaves a fresh empty one
        self.save_history()
        self.refresh_history_list()
        if was_open:
            self.display_chat()

    def ask_chat_title(self, initial):
        """Small themed dialog. Returns the text entered, or None if it was cancelled."""
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("rename_dialog_title"))
        win.configure(bg=c["bg"])
        win.resizable(False, False)
        win.transient(self.root)
        result = {"value": None}

        tk.Label(win, text=self.t("rename_dialog_prompt"), bg=c["bg"], fg=c["text"],
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", padx=20, pady=(16, 4))
        entry = tk.Entry(win, width=40, font=("Segoe UI", 11), relief="flat", bg=c["entry"],
                         fg=c["text"], insertbackground=c["text"])
        entry.insert(0, initial)
        entry.pack(fill="x", padx=20, pady=(0, 12), ipady=6)

        def accept(_event=None):
            result["value"] = entry.get()
            win.destroy()

        def cancel(_event=None):
            win.destroy()

        buttons = tk.Frame(win, bg=c["bg"])
        buttons.pack(fill="x", padx=20, pady=(0, 16))
        Button(buttons, text=self.t("rename_save_btn"), command=accept, relief="flat",
                  bg=c["accent"], fg="white", activebackground=c["accent2"],
                  activeforeground="white", cursor="hand2", padx=16, pady=6).pack(side="right")
        Button(buttons, text=self.t("rename_cancel_btn"), command=cancel, relief="flat",
                  bg=c["danger"], fg=c["accent2"], activebackground=c["danger"],
                  activeforeground=c["text"], cursor="hand2", padx=16, pady=6).pack(side="right", padx=(0, 8))
        entry.bind("<Return>", accept)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)

        # Open next to the main window and keep focus here until it is closed.
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            win.wait_visibility()
            win.grab_set()
        except tk.TclError:
            pass
        entry.focus_set()
        entry.select_range(0, "end")
        entry.icursor("end")
        self.root.wait_window(win)
        return result["value"]

    # ---------- Multi-Format Conversation Exporter ----------
    def open_export_dialog(self, chat_id=None):
        if chat_id is not None:
            chat = self.find_chat(chat_id)
        else:
            chat = self.current_chat()

        if not chat:
            chat = {"id": "draft", "title": "New Chat", "messages": []}

        meta = extract_chat_metadata(chat)
        clean_title = sanitize_filename(meta["title"])
        c = self.colors

        win = tk.Toplevel(self.root)
        win.title(self.t("export_dialog_title"))
        win.configure(bg=c["bg"])
        win.resizable(False, False)
        win.transient(self.root)

        # Header section
        header_frame = tk.Frame(win, bg=c["panel"], padx=20, pady=16)
        header_frame.pack(fill="x")

        title_lbl = tk.Label(header_frame, text=self.t("export_dialog_title"),
                             bg=c["panel"], fg=c["text"], font=("Segoe UI", 13, "bold"), anchor="w")
        title_lbl.pack(fill="x")

        sub_text = self.t("export_dialog_subtitle", title=meta["title"])
        sub_lbl = tk.Label(header_frame, text=sub_text,
                           bg=c["panel"], fg=c["muted"], font=("Segoe UI", 9), anchor="w")
        sub_lbl.pack(fill="x", pady=(2, 6))

        stats_text = self.t("export_summary_info", messages=meta["total_messages"],
                            words=meta["total_words"], tokens=meta["tokens_approx"])
        stats_lbl = tk.Label(header_frame, text=f"📊  {stats_text}",
                             bg=c["panel"], fg=c["accent"], font=("Segoe UI", 9, "bold"), anchor="w")
        stats_lbl.pack(fill="x")

        if not meta["total_messages"]:
            empty_lbl = tk.Label(header_frame, text=self.t("export_empty_notice"),
                                 bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8, "italic"), anchor="w")
            empty_lbl.pack(fill="x", pady=(4, 0))

        # Main content area
        body_frame = tk.Frame(win, bg=c["bg"], padx=20, pady=14)
        body_frame.pack(fill="both", expand=True)

        # Formats section
        tk.Label(body_frame, text=self.t("export_format_label"), bg=c["bg"], fg=c["accent"],
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", pady=(0, 6))

        format_var = tk.StringVar(value="pdf")

        formats = [
            ("pdf", self.t("export_format_pdf")),
            ("md", self.t("export_format_md")),
            ("html", self.t("export_format_html")),
            ("json", self.t("export_format_json")),
        ]

        # Destination path setup
        default_dir = os.path.expanduser("~/Documents")
        if not os.path.isdir(default_dir):
            default_dir = os.path.expanduser("~")
        init_file_path = os.path.join(default_dir, f"{clean_title}.pdf")

        path_var = tk.StringVar(value=init_file_path)

        def on_format_change():
            cur = path_var.get().strip()
            if not cur:
                return
            root_p, ext = os.path.splitext(cur)
            if ext.lower() in (".pdf", ".md", ".html", ".htm", ".json"):
                new_fmt = format_var.get()
                path_var.set(f"{root_p}.{new_fmt}")

        for val, label_text in formats:
            rb = tk.Radiobutton(body_frame, text=label_text, value=val, variable=format_var,
                                bg=c["bg"], fg=c["text"], selectcolor=c["entry"],
                                activebackground=c["bg"], activeforeground=c["text"],
                                font=("Segoe UI", 9), anchor="w", command=on_format_change)
            rb.pack(fill="x", pady=2)

        # Separator line
        sep1 = tk.Frame(body_frame, height=1, bg=c["border"])
        sep1.pack(fill="x", pady=12)

        # Options section
        tk.Label(body_frame, text=self.t("export_options_label"), bg=c["bg"], fg=c["accent"],
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", pady=(0, 6))

        opt_meta_var = tk.BooleanVar(value=True)
        opt_time_var = tk.BooleanVar(value=True)
        opt_syntax_var = tk.BooleanVar(value=True)

        cb_meta = tk.Checkbutton(body_frame, text=self.t("export_opt_metadata"), variable=opt_meta_var,
                                 bg=c["bg"], fg=c["text"], selectcolor=c["entry"],
                                 activebackground=c["bg"], activeforeground=c["text"],
                                 font=("Segoe UI", 9), anchor="w")
        cb_meta.pack(fill="x", pady=2)

        cb_time = tk.Checkbutton(body_frame, text=self.t("export_opt_timestamps"), variable=opt_time_var,
                                 bg=c["bg"], fg=c["text"], selectcolor=c["entry"],
                                 activebackground=c["bg"], activeforeground=c["text"],
                                 font=("Segoe UI", 9), anchor="w")
        cb_time.pack(fill="x", pady=2)

        cb_syntax = tk.Checkbutton(body_frame, text=self.t("export_opt_syntax"), variable=opt_syntax_var,
                                   bg=c["bg"], fg=c["text"], selectcolor=c["entry"],
                                   activebackground=c["bg"], activeforeground=c["text"],
                                   font=("Segoe UI", 9), anchor="w")
        cb_syntax.pack(fill="x", pady=2)

        # Separator line
        sep2 = tk.Frame(body_frame, height=1, bg=c["border"])
        sep2.pack(fill="x", pady=12)

        # Destination path section
        tk.Label(body_frame, text=self.t("export_dest_label"), bg=c["bg"], fg=c["text"],
                 font=("Segoe UI", 10, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

        dest_row = tk.Frame(body_frame, bg=c["bg"])
        dest_row.pack(fill="x", pady=(0, 8))

        path_entry = tk.Entry(dest_row, textvariable=path_var, font=("Segoe UI", 9), relief="flat",
                              bg=c["entry"], fg=c["text"], insertbackground=c["text"])
        path_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(0, 8))

        def browse_destination():
            fmt = format_var.get()
            ext_map = {
                "pdf": (".pdf", [("PDF Document", "*.pdf"), ("All Files", "*.*")]),
                "md": (".md", [("Markdown File", "*.md"), ("All Files", "*.*")]),
                "html": (".html", [("HTML File", "*.html;*.htm"), ("All Files", "*.*")]),
                "json": (".json", [("JSON File", "*.json"), ("All Files", "*.*")]),
            }
            def_ext, types = ext_map.get(fmt, (".pdf", [("All Files", "*.*")]))
            current_path = path_var.get().strip()
            init_dir = os.path.dirname(current_path) if current_path else default_dir
            init_file = os.path.basename(current_path) if current_path else f"{clean_title}{def_ext}"
            picked = filedialog.asksaveasfilename(
                parent=win,
                title=self.t("export_dialog_title"),
                initialdir=init_dir,
                initialfile=init_file,
                defaultextension=def_ext,
                filetypes=types
            )
            if picked:
                path_var.set(picked)

        browse_btn = Button(dest_row, text=self.t("export_browse_btn"), command=browse_destination,
                            relief="flat", bg=c["panel"], fg=c["text"], activebackground=c["border"],
                            activeforeground=c["text"], cursor="hand2", padx=12, pady=4)
        browse_btn.pack(side="right")

        # Bottom Buttons
        btn_row = tk.Frame(win, bg=c["bg"], padx=20, pady=16)
        btn_row.pack(fill="x")

        def cancel(_e=None):
            win.destroy()

        def do_export(_e=None):
            target_path = (path_entry.get() or path_var.get()).strip()
            if not target_path:
                return
            selected_fmt = format_var.get()
            ext = os.path.splitext(target_path)[1].lower().lstrip(".")
            if ext in ("pdf", "md", "markdown", "html", "htm", "json"):
                selected_fmt = "html" if ext == "htm" else ("md" if ext == "markdown" else ext)
            options = {
                "include_metadata": opt_meta_var.get(),
                "include_timestamps": opt_time_var.get(),
                "syntax_highlight": opt_syntax_var.get(),
                "theme": "dark" if self.dark_mode else "light"
            }
            try:
                exporter = ConversationExporter(chat, options)
                out_path = exporter.export_to_file(selected_fmt, target_path)
                win.destroy()
                messagebox.showinfo(
                    self.t("export_success_title"),
                    self.t("export_success_msg", path=out_path),
                    parent=self.root
                )
            except Exception as ex:
                messagebox.showerror(
                    self.t("export_error_title"),
                    self.t("export_error_msg", error=str(ex)),
                    parent=win
                )

        export_action_btn = Button(btn_row, text=self.t("export_action_btn"), command=do_export,
                                   relief="flat", bg=c["accent"], fg="white", activebackground=c["accent2"],
                                   activeforeground="white", cursor="hand2", padx=18, pady=8,
                                   font=("Segoe UI", 9, "bold"))
        export_action_btn.pack(side="right")

        cancel_action_btn = Button(btn_row, text=self.t("export_cancel_btn"), command=cancel,
                                   relief="flat", bg=c["danger"], fg=c["accent2"], activebackground=c["danger"],
                                   activeforeground=c["text"], cursor="hand2", padx=16, pady=8,
                                   font=("Segoe UI", 9, "bold"))
        cancel_action_btn.pack(side="right", padx=(0, 8))

        win.format_var = format_var
        win.path_entry = path_entry
        win.path_var = path_var
        win.export_btn = export_action_btn
        win.cancel_btn = cancel_action_btn
        win.do_export = do_export

        win.bind("<Return>", do_export)
        win.bind("<Escape>", cancel)
        win.protocol("WM_DELETE_WINDOW", cancel)

        # Center on root
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        try:
            win.grab_set()
        except tk.TclError:
            pass
        return win

    # ---------- Persona Studio & Custom AI Personas ----------
    def update_persona_ui(self):
        chat = self.current_chat()
        pid = chat.get("persona_id", self.current_persona_id) if chat else self.current_persona_id
        persona = self.persona_manager.get_persona(pid)
        if hasattr(self, "persona_header_btn") and self.persona_header_btn.winfo_exists():
            self.persona_header_btn.configure(text=f"{persona.avatar}  {persona.name} ▾")

    def set_persona_for_current_chat(self, persona_id):
        self.current_persona_id = persona_id
        chat = self.current_chat()
        if chat:
            chat["persona_id"] = persona_id
            self.save_history()
        self.update_persona_ui()

    def show_persona_quick_menu(self, _event=None):
        c = self.colors
        menu = tk.Menu(self.root, tearoff=0, bg=c["panel"], fg=c["text"],
                       activebackground=c["accent"], activeforeground="white")

        chat = self.current_chat()
        current_pid = chat.get("persona_id", self.current_persona_id) if chat else self.current_persona_id

        for persona in self.persona_manager.list_personas():
            prefix = "✓ " if persona.id == current_pid else "   "
            label = f"{prefix}{persona.avatar}  {persona.name}"
            menu.add_command(
                label=label,
                command=lambda pid=persona.id: self.set_persona_for_current_chat(pid)
            )

        menu.add_separator()
        menu.add_command(
            label="🎭  " + self.t("persona_studio_btn") + "…",
            command=self.open_persona_studio
        )

        try:
            x = self.persona_header_btn.winfo_rootx()
            y = self.persona_header_btn.winfo_rooty() + self.persona_header_btn.winfo_height() + 2
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def workspace_button_text(self):
        return self.t("ws_header_btn", name=self.workspace_manager.get_active_profile().name)

    def switch_workspace(self, name_or_id):
        ws = self.workspace_manager.switch_profile(name_or_id)
        self.current_persona_id = ws.persona_id
        chat = self.current_chat()
        if chat is not None:
            chat["persona_id"] = ws.persona_id
            if chat in self.chats:
                self.save_history()
        self.workspace_btn.configure(text=self.workspace_button_text())
        self.update_persona_ui()
        self.set_status("ws_switched_status", name=ws.name)
        return ws

    def show_workspace_quick_menu(self, _event=None):
        c = self.colors
        menu = tk.Menu(self.root, tearoff=0, bg=c["panel"], fg=c["text"],
                       activebackground=c["accent"], activeforeground="white")
        active = self.workspace_manager.get_active_profile()
        for prof in self.workspace_manager.list_profiles():
            prefix = "✓ " if prof.id == active.id else "   "
            menu.add_command(
                label=f"{prefix}{prof.name}",
                command=lambda pid=prof.id: self.switch_workspace(pid),
            )
        menu.add_separator()
        menu.add_command(label=self.t("ws_menu_manage"), command=self.open_workspace_dialog)
        try:
            x = self.workspace_btn.winfo_rootx()
            y = self.workspace_btn.winfo_rooty() + self.workspace_btn.winfo_height() + 2
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def open_workspace_dialog(self):
        if getattr(self, "workspace_win", None) and self.workspace_win.winfo_exists():
            self.workspace_win.lift()
            self.workspace_win.focus_force()
            return self.workspace_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("ws_dialog_title"))
        win.configure(bg=c["bg"])
        win.geometry("680x460")
        win.transient(self.root)
        self.workspace_win = win

        outer = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        outer.pack(fill="both", expand=True)

        left = tk.Frame(outer, bg=c["sidebar"], width=210)
        left.pack(side="left", fill="y", padx=(0, 12))
        lb = tk.Listbox(left, bg=c["sidebar"], fg=c["text"], relief="flat",
                        font=("Segoe UI", 10), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, padx=6, pady=6)

        form = tk.Frame(outer, bg=c["bg"])
        form.pack(side="left", fill="both", expand=True)

        def make_entry(label_key):
            tk.Label(form, text=self.t(label_key), bg=c["bg"], fg=c["muted"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
            e = tk.Entry(form, bg=c["entry"], fg=c["text"], insertbackground=c["text"],
                         relief="flat", font=("Segoe UI", 10))
            e.pack(fill="x", pady=(2, 8), ipady=4)
            return e

        name_entry = make_entry("ws_name_label")
        model_entry = make_entry("ws_model_label")
        persona_entry = make_entry("ws_persona_label")

        row_num = tk.Frame(form, bg=c["bg"])
        row_num.pack(fill="x", pady=(0, 8))
        left_n = tk.Frame(row_num, bg=c["bg"])
        left_n.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(left_n, text=self.t("ws_temp_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        temp_entry = tk.Entry(left_n, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        temp_entry.pack(fill="x", ipady=4)

        right_n = tk.Frame(row_num, bg=c["bg"])
        right_n.pack(side="left", fill="x", expand=True)
        tk.Label(right_n, text=self.t("ws_ctx_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ctx_entry = tk.Entry(right_n, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        ctx_entry.pack(fill="x", ipady=4)

        tk.Label(form, text=self.t("ws_notes_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        notes_text = tk.Text(form, height=4, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 9))
        notes_text.pack(fill="x", pady=(2, 10))

        selected_id = [self.workspace_manager.get_active_profile().id]

        def refresh_list(select_id=None):
            lb.delete(0, "end")
            active_id = self.workspace_manager.get_active_profile().id
            profs = self.workspace_manager.list_profiles()
            target_idx = 0
            for idx, prof in enumerate(profs):
                mark = "✓ " if prof.id == active_id else "   "
                lb.insert("end", f"{mark}{prof.name}")
                if select_id and prof.id == select_id:
                    target_idx = idx
            if profs:
                lb.selection_set(target_idx)
                load_form(profs[target_idx])

        def load_form(prof):
            selected_id[0] = prof.id
            for ent, val in ((name_entry, prof.name), (model_entry, prof.default_model),
                             (persona_entry, prof.persona_id), (temp_entry, str(prof.temperature)),
                             (ctx_entry, str(prof.num_ctx))):
                ent.delete(0, "end")
                ent.insert(0, val)
            notes_text.delete("1.0", "end")
            notes_text.insert("1.0", prof.pinned_notes)

        def on_select(_evt=None):
            sel = lb.curselection()
            if sel:
                profs = self.workspace_manager.list_profiles()
                if sel[0] < len(profs):
                    load_form(profs[sel[0]])

        lb.bind("<<ListboxSelect>>", on_select)

        def do_new():
            selected_id[0] = None
            name_entry.delete(0, "end")
            model_entry.delete(0, "end")
            persona_entry.delete(0, "end")
            persona_entry.insert(0, "default")
            temp_entry.delete(0, "end")
            temp_entry.insert(0, "0.6")
            ctx_entry.delete(0, "end")
            ctx_entry.insert(0, "4096")
            notes_text.delete("1.0", "end")
            name_entry.focus_set()

        def do_save():
            try:
                kwargs = {
                    "name": name_entry.get().strip(),
                    "default_model": model_entry.get().strip(),
                    "persona_id": persona_entry.get().strip() or "default",
                    "temperature": float(temp_entry.get().strip()),
                    "num_ctx": int(ctx_entry.get().strip()),
                    "pinned_notes": notes_text.get("1.0", "end-1c").strip(),
                }
                if selected_id[0]:
                    prof = self.workspace_manager.update_profile(selected_id[0], **kwargs)
                else:
                    prof = self.workspace_manager.create_profile(**kwargs)
                refresh_list(select_id=prof.id)
                self.workspace_btn.configure(text=self.workspace_button_text())
                return prof
            except Exception as exc:
                messagebox.showerror(self.t("ws_error_title"), str(exc), parent=win)
                return None

        def do_activate():
            if not selected_id[0]:
                prof = do_save()
                if not prof:
                    return None
                target = prof.id
            else:
                target = selected_id[0]
            ws = self.switch_workspace(target)
            refresh_list(select_id=ws.id)
            return ws

        def do_delete():
            if not selected_id[0]:
                return
            try:
                self.workspace_manager.delete_profile(selected_id[0])
                self.workspace_btn.configure(text=self.workspace_button_text())
                refresh_list()
            except Exception as exc:
                messagebox.showerror(self.t("ws_error_title"), str(exc), parent=win)

        btns = tk.Frame(form, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("ws_switch_btn"), command=do_activate, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("ws_save_btn"), command=do_save, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("ws_new_btn"), command=do_new, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("ws_delete_btn"), command=do_delete, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left")

        refresh_list(select_id=selected_id[0])
        win.name_entry = name_entry
        win.model_entry = model_entry
        win.persona_entry = persona_entry
        win.temp_entry = temp_entry
        win.ctx_entry = ctx_entry
        win.notes_text = notes_text
        win.do_new = do_new
        win.do_save = do_save
        win.do_activate = do_activate
        win.do_delete = do_delete
        return win

    def open_persona_studio(self):
        if self.persona_win is not None and self.persona_win.winfo_exists():
            self.persona_win.lift()
            self.persona_win.focus_set()
            return self.persona_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("persona_studio_title"))
        win.configure(bg=c["bg"])
        win.geometry("860x640")
        win.minsize(780, 560)
        win.transient(self.root)
        self.persona_win = win

        def on_close():
            self.persona_win = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)

        chat = self.current_chat()
        active_chat_pid = chat.get("persona_id", self.current_persona_id) if chat else self.current_persona_id
        selected_pid = [active_chat_pid]

        # Top Header
        hdr = tk.Frame(win, bg=c["panel"], padx=20, pady=12)
        hdr.pack(fill="x")
        tk.Label(hdr, text=self.t("persona_studio_title"), font=("Segoe UI", 14, "bold"),
                 bg=c["panel"], fg=c["text"], anchor="w").pack(fill="x")
        tk.Label(hdr, text=self.t("persona_studio_subtitle"), font=("Segoe UI", 9),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x", pady=(2, 0))

        # Main Body Split: Left (List & Category) and Right (Editor)
        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        left_pane = tk.Frame(body, bg=c["bg"], width=270)
        left_pane.pack(side="left", fill="both", padx=(0, 12))
        left_pane.pack_propagate(False)

        right_pane = tk.Frame(body, bg=c["panel"], padx=16, pady=14)
        right_pane.pack(side="right", fill="both", expand=True)

        # Category Filter
        cat_frame = tk.Frame(left_pane, bg=c["bg"])
        cat_frame.pack(fill="x", pady=(0, 8))
        tk.Label(cat_frame, text=self.t("persona_category_label"), font=("Segoe UI", 9, "bold"),
                 bg=c["bg"], fg=c["muted"]).pack(side="left")

        cat_choice = tk.StringVar(value="All")
        categories = ["All", "General", "Coding", "Writing", "Analysis", "Education", "Custom"]
        cat_menu = tk.OptionMenu(cat_frame, cat_choice, *categories, command=lambda _c: refresh_list())
        cat_menu.configure(bg=c["panel"], fg=c["text"], relief="flat", highlightthickness=0, font=("Segoe UI", 8))
        cat_menu["menu"].configure(bg=c["panel"], fg=c["text"])
        cat_menu.pack(side="right", fill="x", expand=True, padx=(6, 0))

        # Listbox with Scrollbar
        list_frame = tk.Frame(left_pane, bg=c["bg"])
        list_frame.pack(fill="both", expand=True)

        scroll = tk.Scrollbar(list_frame, orient="vertical")
        persona_listbox = tk.Listbox(list_frame, relief="flat", borderwidth=0,
                                     font=("Segoe UI", 9), activestyle="none",
                                     bg=c["panel"], fg=c["text"],
                                     selectbackground=c["accent"], selectforeground="white",
                                     yscrollcommand=scroll.set)
        scroll.configure(command=persona_listbox.yview)
        scroll.pack(side="right", fill="y")
        persona_listbox.pack(side="left", fill="both", expand=True)

        # Toolbar below list
        tool_frame = tk.Frame(left_pane, bg=c["bg"])
        tool_frame.pack(fill="x", pady=(10, 0))

        btn_new = Button(tool_frame, text=self.t("persona_new_btn"), command=lambda: start_new_persona(),
                         relief="flat", bg=c["accent"], fg="white", activebackground=c["accent2"],
                         activeforeground="white", cursor="hand2", font=("Segoe UI", 8, "bold"), pady=5)
        btn_new.pack(side="left", fill="x", expand=True, padx=(0, 4))

        btn_imp = Button(tool_frame, text=self.t("persona_import_btn"), command=lambda: do_import(),
                         relief="flat", bg=c["panel"], fg=c["text"], activebackground=c["border"],
                         activeforeground=c["text"], cursor="hand2", font=("Segoe UI", 8), pady=5)
        btn_imp.pack(side="left", fill="x", expand=True, padx=(0, 4))

        btn_exp = Button(tool_frame, text=self.t("persona_export_btn"), command=lambda: do_export(),
                         relief="flat", bg=c["panel"], fg=c["text"], activebackground=c["border"],
                         activeforeground=c["text"], cursor="hand2", font=("Segoe UI", 8), pady=5)
        btn_exp.pack(side="left", fill="x", expand=True)

        # --- RIGHT PANE ---
        top_row = tk.Frame(right_pane, bg=c["panel"])
        top_row.pack(fill="x", pady=(0, 6))

        av_box = tk.Frame(top_row, bg=c["panel"])
        av_box.pack(side="left", padx=(0, 8))
        tk.Label(av_box, text=self.t("persona_avatar_label"), font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x")
        av_entry = tk.Entry(av_box, width=5, font=("Segoe UI", 12), relief="flat",
                            bg=c["entry"], fg=c["text"], justify="center", insertbackground=c["text"])
        av_entry.pack(fill="x", ipady=3)

        name_box = tk.Frame(top_row, bg=c["panel"])
        name_box.pack(side="left", fill="x", expand=True, padx=(0, 8))
        tk.Label(name_box, text=self.t("persona_name_label"), font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x")
        name_entry = tk.Entry(name_box, font=("Segoe UI", 10), relief="flat",
                              bg=c["entry"], fg=c["text"], insertbackground=c["text"])
        name_entry.pack(fill="x", ipady=3)

        cat_box = tk.Frame(top_row, bg=c["panel"], width=120)
        cat_box.pack(side="left", padx=(0, 4))
        tk.Label(cat_box, text=self.t("persona_category_label"), font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x")
        edit_cat_var = tk.StringVar(value="General")
        edit_cat_menu = tk.OptionMenu(cat_box, edit_cat_var, *categories[1:])
        edit_cat_menu.configure(bg=c["entry"], fg=c["text"], relief="flat", highlightthickness=0, font=("Segoe UI", 8))
        edit_cat_menu["menu"].configure(bg=c["panel"], fg=c["text"])
        edit_cat_menu.pack(fill="x", ipady=1)

        # Badges row
        badge_frame = tk.Frame(right_pane, bg=c["panel"])
        badge_frame.pack(fill="x", pady=(0, 8))
        lbl_type_badge = tk.Label(badge_frame, font=("Segoe UI", 8, "bold"), padx=8, pady=2)
        lbl_type_badge.pack(side="left", padx=(0, 6))
        lbl_active_badge = tk.Label(badge_frame, text="● " + self.t("persona_active_badge"),
                                    font=("Segoe UI", 8, "bold"), bg="#10B981", fg="white", padx=8, pady=2)

        # Description
        tk.Label(right_pane, text=self.t("persona_desc_label"), font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x", pady=(2, 2))
        desc_entry = tk.Entry(right_pane, font=("Segoe UI", 9), relief="flat",
                              bg=c["entry"], fg=c["text"], insertbackground=c["text"])
        desc_entry.pack(fill="x", ipady=3, pady=(0, 8))

        # System Prompt
        tk.Label(right_pane, text=self.t("persona_prompt_label"), font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x", pady=(0, 2))

        prompt_frame = tk.Frame(right_pane, bg=c["panel"])
        prompt_frame.pack(fill="both", expand=True, pady=(0, 8))
        prompt_scroll = tk.Scrollbar(prompt_frame, orient="vertical")
        prompt_text = tk.Text(prompt_frame, wrap="word", font=("Segoe UI", 9), relief="flat",
                              bg=c["entry"], fg=c["text"], insertbackground=c["text"],
                              yscrollcommand=prompt_scroll.set, height=6)
        prompt_scroll.configure(command=prompt_text.yview)
        prompt_scroll.pack(side="right", fill="y")
        prompt_text.pack(side="left", fill="both", expand=True)

        # Model Options
        opts_row = tk.Frame(right_pane, bg=c["panel"])
        opts_row.pack(fill="x", pady=(0, 8))

        temp_frame = tk.Frame(opts_row, bg=c["panel"])
        temp_frame.pack(side="left", fill="x", expand=True, padx=(0, 12))
        lbl_temp = tk.Label(temp_frame, font=("Segoe UI", 8, "bold"), bg=c["panel"], fg=c["muted"], anchor="w")
        lbl_temp.pack(fill="x")
        temp_scale = tk.Scale(temp_frame, from_=0.0, to=1.5, resolution=0.05, orient="horizontal",
                              showvalue=False, highlightthickness=0, bd=0, bg=c["panel"],
                              command=lambda val: lbl_temp.configure(text=self.t("persona_temp_label", value=f"{float(val):.2f}")))
        temp_scale.pack(fill="x")

        ctx_frame = tk.Frame(opts_row, bg=c["panel"], width=130)
        ctx_frame.pack(side="right")
        tk.Label(ctx_frame, text="Context (Tokens):", font=("Segoe UI", 8, "bold"),
                 bg=c["panel"], fg=c["muted"], anchor="w").pack(fill="x")
        ctx_entry = tk.Entry(ctx_frame, width=12, font=("Segoe UI", 9), relief="flat",
                             bg=c["entry"], fg=c["text"], insertbackground=c["text"])
        ctx_entry.pack(fill="x", ipady=3)

        # Action Buttons
        act_row = tk.Frame(right_pane, bg=c["panel"])
        act_row.pack(fill="x", pady=(6, 0))

        btn_use = Button(act_row, text=self.t("persona_use_btn"), command=lambda: apply_to_chat(),
                         relief="flat", bg=c["accent"], fg="white", activebackground=c["accent2"],
                         activeforeground="white", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        btn_use.pack(side="left", padx=(0, 8))

        btn_save = Button(act_row, text=self.t("persona_save_btn"), command=lambda: save_current_persona(),
                          relief="flat", bg=c["accent2"], fg="white", activebackground=c["accent"],
                          activeforeground="white", cursor="hand2", font=("Segoe UI", 9, "bold"), padx=12, pady=6)
        btn_save.pack(side="left", padx=(0, 8))

        btn_clone = Button(act_row, text=self.t("persona_clone_btn"), command=lambda: clone_current_persona(),
                           relief="flat", bg=c["border"], fg=c["text"], activebackground=c["accent"],
                           activeforeground="white", cursor="hand2", font=("Segoe UI", 9), padx=10, pady=6)
        btn_clone.pack(side="left", padx=(0, 8))

        btn_del = Button(act_row, text=self.t("persona_delete_btn"), command=lambda: delete_current_persona(),
                         relief="flat", bg=c["danger"], fg=c["accent2"], activebackground=c["danger"],
                         activeforeground=c["text"], cursor="hand2", font=("Segoe UI", 9), padx=10, pady=6)
        btn_del.pack(side="right")

        # Bottom Frame
        bot_frame = tk.Frame(win, bg=c["bg"], padx=16, pady=10)
        bot_frame.pack(fill="x")
        Button(bot_frame, text=self.t("persona_close_btn"), command=on_close,
               relief="flat", bg=c["panel"], fg=c["text"], activebackground=c["border"],
               activeforeground=c["text"], cursor="hand2", padx=16, pady=5).pack(side="right")

        # Display and State Logic
        current_displayed_personas = []

        def load_persona(p: Persona):
            selected_pid[0] = p.id
            av_entry.delete(0, "end")
            av_entry.insert(0, p.avatar)

            name_entry.delete(0, "end")
            name_entry.insert(0, p.name)

            edit_cat_var.set(p.category if p.category in categories[1:] else "General")

            desc_entry.delete(0, "end")
            desc_entry.insert(0, p.description)

            prompt_text.configure(state="normal")
            prompt_text.delete("1.0", "end")
            prompt_text.insert("1.0", p.system_prompt)

            temp_scale.set(p.temperature)
            lbl_temp.configure(text=self.t("persona_temp_label", value=f"{p.temperature:.2f}"))

            ctx_entry.delete(0, "end")
            if p.num_ctx:
                ctx_entry.insert(0, str(p.num_ctx))

            # Status Badges
            if p.is_builtin:
                lbl_type_badge.configure(text=self.t("persona_builtin_badge"), bg="#4B5563", fg="white")
                btn_save.configure(state="disabled")
                btn_del.configure(state="disabled")
                prompt_text.configure(state="disabled")
                name_entry.configure(state="disabled")
                av_entry.configure(state="disabled")
                desc_entry.configure(state="disabled")
            else:
                lbl_type_badge.configure(text=self.t("persona_custom_badge"), bg=c["accent"], fg="white")
                btn_save.configure(state="normal")
                btn_del.configure(state="normal")
                prompt_text.configure(state="normal")
                name_entry.configure(state="normal")
                av_entry.configure(state="normal")
                desc_entry.configure(state="normal")

            # Active in Chat badge
            current_active = self.current_chat().get("persona_id", self.current_persona_id) if self.current_chat() else self.current_persona_id
            if p.id == current_active:
                lbl_active_badge.pack(side="left")
            else:
                lbl_active_badge.pack_forget()

        def refresh_list(select_id=None):
            nonlocal current_displayed_personas
            target_id = select_id or selected_pid[0]
            cat = cat_choice.get()
            current_displayed_personas = self.persona_manager.list_personas(category=cat)

            persona_listbox.delete(0, "end")
            sel_idx = 0
            for idx, p in enumerate(current_displayed_personas):
                badge = " (Custom)" if not p.is_builtin else ""
                persona_listbox.insert("end", f"  {p.avatar}  {p.name}{badge}")
                if p.id == target_id:
                    sel_idx = idx

            if current_displayed_personas:
                persona_listbox.selection_clear(0, "end")
                persona_listbox.selection_set(sel_idx)
                persona_listbox.see(sel_idx)
                load_persona(current_displayed_personas[sel_idx])

        def on_list_select(_event=None):
            selection = persona_listbox.curselection()
            if selection and 0 <= selection[0] < len(current_displayed_personas):
                load_persona(current_displayed_personas[selection[0]])

        persona_listbox.bind("<<ListboxSelect>>", on_list_select)

        def start_new_persona():
            selected_pid[0] = "new"
            av_entry.configure(state="normal")
            av_entry.delete(0, "end")
            av_entry.insert(0, "✨")

            name_entry.configure(state="normal")
            name_entry.delete(0, "end")
            name_entry.insert(0, "New Custom Persona")

            edit_cat_var.set("Custom")

            desc_entry.configure(state="normal")
            desc_entry.delete(0, "end")
            desc_entry.insert(0, "Custom AI persona instructions and settings.")

            prompt_text.configure(state="normal")
            prompt_text.delete("1.0", "end")
            prompt_text.insert("1.0", "You are an expert AI persona. Provide thoughtful, well-crafted responses.")

            temp_scale.set(0.6)
            ctx_entry.delete(0, "end")
            ctx_entry.insert(0, "4096")

            lbl_type_badge.configure(text=self.t("persona_custom_badge"), bg=c["accent"], fg="white")
            lbl_active_badge.pack_forget()
            btn_save.configure(state="normal")
            btn_del.configure(state="disabled")

        def save_current_persona():
            name = name_entry.get().strip()
            avatar = av_entry.get().strip() or "🤖"
            cat = edit_cat_var.get().strip() or "General"
            desc = desc_entry.get().strip()
            prompt = prompt_text.get("1.0", "end").strip()
            temp = temp_scale.get()
            ctx_raw = ctx_entry.get().strip()
            num_ctx = int(ctx_raw) if ctx_raw.isdigit() else None

            if selected_pid[0] == "new":
                new_p = Persona(
                    id=f"custom_{uuid.uuid4().hex[:8]}",
                    name=name,
                    avatar=avatar,
                    category=cat,
                    description=desc,
                    system_prompt=prompt,
                    temperature=temp,
                    num_ctx=num_ctx,
                    is_builtin=False,
                )
                try:
                    added = self.persona_manager.add_persona(new_p)
                    refresh_list(select_id=added.id)
                except Exception as ex:
                    messagebox.showerror("Error", self.t("persona_validation_error", error=str(ex)), parent=win)
            else:
                updates = {
                    "name": name,
                    "avatar": avatar,
                    "category": cat,
                    "description": desc,
                    "system_prompt": prompt,
                    "temperature": temp,
                    "num_ctx": num_ctx,
                }
                try:
                    updated = self.persona_manager.update_persona(selected_pid[0], updates)
                    refresh_list(select_id=updated.id)
                except Exception as ex:
                    messagebox.showerror("Error", self.t("persona_validation_error", error=str(ex)), parent=win)

        def clone_current_persona():
            try:
                cloned = self.persona_manager.duplicate_persona(selected_pid[0])
                refresh_list(select_id=cloned.id)
            except Exception as ex:
                messagebox.showerror("Error", str(ex), parent=win)

        def delete_current_persona():
            p = self.persona_manager.get_persona(selected_pid[0])
            if p.is_builtin:
                return
            if not messagebox.askyesno(self.t("persona_delete_confirm_title"),
                                       self.t("persona_delete_confirm_msg", name=p.name), parent=win):
                return
            self.persona_manager.delete_persona(selected_pid[0])
            if self.current_persona_id == selected_pid[0]:
                self.set_persona_for_current_chat("default")
            refresh_list(select_id="default")

        def apply_to_chat():
            self.set_persona_for_current_chat(selected_pid[0])
            p = self.persona_manager.get_persona(selected_pid[0])
            lbl_active_badge.pack(side="left")
            messagebox.showinfo(self.t("persona_studio_title"),
                                self.t("persona_switched_notice", name=f"{p.avatar} {p.name}"), parent=win)

        def do_import():
            path = filedialog.askopenfilename(
                parent=win,
                title=self.t("persona_import_title"),
                filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")]
            )
            if not path:
                return
            count, errors = self.persona_manager.import_from_file(path)
            if errors:
                err_text = "\n".join(errors[:5])
                messagebox.showwarning("Import Warning", self.t("persona_import_error", error=err_text), parent=win)
            if count > 0:
                messagebox.showinfo("Import Success", self.t("persona_import_success", count=count), parent=win)
                refresh_list()

        def do_export():
            path = filedialog.asksaveasfilename(
                parent=win,
                title=self.t("persona_export_title"),
                initialfile="jugnu_personas_export.json",
                defaultextension=".json",
                filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")]
            )
            if not path:
                return
            try:
                self.persona_manager.export_to_file(path)
                messagebox.showinfo("Export Success", self.t("persona_export_success", path=path), parent=win)
            except Exception as ex:
                messagebox.showerror("Export Error", self.t("persona_export_error", error=str(ex)), parent=win)

        # Store testable hooks on win
        win.persona_listbox = persona_listbox
        win.btn_use = btn_use
        win.btn_save = btn_save
        win.btn_clone = btn_clone
        win.btn_del = btn_del
        win.name_entry = name_entry
        win.av_entry = av_entry
        win.prompt_text = prompt_text
        win.temp_scale = temp_scale
        win.refresh_list = refresh_list
        win.load_persona = load_persona
        win.start_new_persona = start_new_persona
        win.save_current_persona = save_current_persona
        win.clone_current_persona = clone_current_persona
        win.delete_current_persona = delete_current_persona
        win.apply_to_chat = apply_to_chat

        # Initial populate
        refresh_list(select_id=active_chat_pid)

        # Center on root
        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - win.winfo_reqheight()) // 3
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")

        return win

    def update_vault_ui(self):
        if hasattr(self, "vault_btn"):
            is_locked = getattr(self, "vault", None) and self.vault.is_vault_enabled() and self.vault.is_locked
            self.vault_btn.configure(text=self.t("vault_btn_locked" if is_locked else "vault_btn"))

    def poll_vault(self):
        if getattr(self, "vault", None):
            if self.vault.check_auto_lock():
                self.on_vault_auto_locked()
            try:
                self.vault.check_scheduled_backup()
            except Exception:
                pass
        self.root.after(5000, self.poll_vault)

    def on_vault_auto_locked(self):
        self.chats = []
        self.current_id = None
        self.make_draft()
        self.refresh_history_list()
        self.display_chat()
        self.update_vault_ui()
        self.open_unlock_vault_dialog()

    def open_unlock_vault_dialog(self):
        if not (getattr(self, "vault", None) and self.vault.is_vault_enabled() and self.vault.is_locked):
            return None
        if getattr(self, "unlock_win", None) and self.unlock_win.winfo_exists():
            self.unlock_win.lift()
            self.unlock_win.focus_force()
            return self.unlock_win

        c = self.colors
        win = tk.Toplevel(self.root)
        self.unlock_win = win
        win.title("🔒 " + self.t("vault_dialog_title"))
        win.geometry("380x180")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=c["panel"])

        tk.Label(win, text="🔒  " + self.t("vault_dialog_title"),
                 font=("Segoe UI", 11, "bold"), bg=c["panel"], fg=c["text"]).pack(pady=(14, 4))
        tk.Label(win, text=self.t("vault_passphrase_label"),
                 font=("Segoe UI", 9), bg=c["panel"], fg=c["muted"]).pack()

        pass_entry = tk.Entry(win, show="*", font=("Segoe UI", 10), bg=c["entry"], fg=c["text"],
                              insertbackground=c["text"], relief="flat", justify="center")
        pass_entry.pack(fill="x", padx=40, pady=8)
        pass_entry.focus_set()

        err_lbl = tk.Label(win, text="", font=("Segoe UI", 8), bg=c["panel"], fg=c["accent2"])
        err_lbl.pack(pady=(0, 4))

        def do_unlock(_event=None):
            try:
                self.vault.unlock(pass_entry.get())
                self.chats = self.load_history()
                if self.chats:
                    self.current_id = self.chats[-1]["id"]
                    self.current_persona_id = self.chats[-1].get("persona_id", "default")
                else:
                    self.make_draft()
                self.refresh_history_list()
                self.display_chat()
                self.update_vault_ui()
                win.destroy()
            except Exception:
                err_lbl.configure(text=self.t("vault_unlock_error"))
                pass_entry.delete(0, "end")

        pass_entry.bind("<Return>", do_unlock)
        row = tk.Frame(win, bg=c["panel"])
        row.pack(pady=4)
        Button(row, text=self.t("vault_unlock_btn"), command=do_unlock,
               bg=c["accent"], fg="white", relief="flat", padx=12, pady=4, cursor="hand2").pack(side="left", padx=4)
        Button(row, text=self.t("persona_close_btn"), command=win.destroy,
               bg=c["border"], fg=c["text"], relief="flat", padx=10, pady=4, cursor="hand2").pack(side="left", padx=4)

        win.pass_entry = pass_entry
        win.do_unlock = do_unlock
        win.err_lbl = err_lbl
        return win

    def open_vault_dialog(self):
        if getattr(self, "vault", None) and self.vault.is_vault_enabled() and self.vault.is_locked:
            return self.open_unlock_vault_dialog()
        if getattr(self, "vault_win", None) and self.vault_win.winfo_exists():
            self.vault_win.lift()
            self.vault_win.focus_force()
            return self.vault_win

        c = self.colors
        win = tk.Toplevel(self.root)
        self.vault_win = win
        win.title("🔒 " + self.t("vault_dialog_title"))
        win.geometry("480x510")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=c["panel"])

        is_enc = self.vault.is_vault_enabled()
        tk.Label(win, text="🔒  " + self.t("vault_dialog_title"),
                 font=("Segoe UI", 12, "bold"), bg=c["panel"], fg=c["text"]).pack(anchor="w", padx=18, pady=(12, 4))

        status_lbl = tk.Label(win, text=self.t("vault_status_enabled" if is_enc else "vault_status_disabled"),
                              font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["accent"] if is_enc else c["muted"])
        status_lbl.pack(anchor="w", padx=18, pady=(0, 8))

        # Encryption frame
        enc_card = tk.LabelFrame(win, text=" " + self.t("vault_btn") + " ",
                                 font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["text"], padx=10, pady=8)
        enc_card.pack(fill="x", padx=18, pady=(0, 8))

        if not is_enc:
            tk.Label(enc_card, text=self.t("vault_passphrase_label"), bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
            p1_entry = tk.Entry(enc_card, show="*", bg=c["entry"], fg=c["text"], relief="flat")
            p1_entry.pack(fill="x", pady=(2, 4))
            tk.Label(enc_card, text=self.t("vault_confirm_pass_label"), bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")
            p2_entry = tk.Entry(enc_card, show="*", bg=c["entry"], fg=c["text"], relief="flat")
            p2_entry.pack(fill="x", pady=(2, 6))

            def do_enable():
                p1, p2 = p1_entry.get(), p2_entry.get()
                if p1 != p2:
                    messagebox.showerror(self.t("vault_dialog_title"), self.t("vault_pass_mismatch"), parent=win)
                    return
                if len(p1.strip()) < 4:
                    messagebox.showerror(self.t("vault_dialog_title"), self.t("vault_pass_short"), parent=win)
                    return
                try:
                    self.vault.enable_vault(p1.strip(), self.chats)
                    self.save_history()
                    self.update_vault_ui()
                    win.destroy()
                    messagebox.showinfo(self.t("vault_dialog_title"), self.t("vault_status_enabled"), parent=self.root)
                except Exception as ex:
                    messagebox.showerror(self.t("vault_dialog_title"), str(ex), parent=win)

            Button(enc_card, text=self.t("vault_enable_btn"), command=do_enable,
                   bg=c["accent"], fg="white", relief="flat", padx=10, pady=4, cursor="hand2").pack(anchor="w")
            win.p1_entry = p1_entry
            win.p2_entry = p2_entry
            win.do_enable = do_enable
        else:
            row_enc = tk.Frame(enc_card, bg=c["panel"])
            row_enc.pack(fill="x", pady=2)
            def do_lock():
                self.vault.lock()
                win.destroy()
                self.on_vault_auto_locked()
            Button(row_enc, text=self.t("vault_lock_now_btn"), command=do_lock,
                   bg=c["accent2"], fg="white", relief="flat", padx=10, pady=4, cursor="hand2").pack(side="left", padx=(0, 6))

            def do_disable():
                pwd = simpledialog.askstring(self.t("vault_dialog_title"), self.t("vault_passphrase_label"), show="*", parent=win)
                if not pwd:
                    return
                try:
                    self.vault.disable_vault(pwd)
                    self.chats = self.load_history()
                    self.save_history()
                    self.update_vault_ui()
                    win.destroy()
                    messagebox.showinfo(self.t("vault_dialog_title"), self.t("vault_status_disabled"), parent=self.root)
                except Exception:
                    messagebox.showerror(self.t("vault_dialog_title"), self.t("vault_unlock_error"), parent=win)
            Button(row_enc, text=self.t("vault_disable_btn"), command=do_disable,
                   bg=c["danger"], fg=c["accent2"], relief="flat", padx=10, pady=4, cursor="hand2").pack(side="left")
            win.do_lock = do_lock
            win.do_disable = do_disable

        # Auto-lock frame
        lock_card = tk.LabelFrame(win, text=" " + self.t("vault_autolock_label") + " ",
                                  font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["text"], padx=10, pady=6)
        lock_card.pack(fill="x", padx=18, pady=(0, 8))
        lock_var = tk.IntVar(value=self.vault.auto_lock_minutes)
        for mins, key in [(5, "vault_autolock_5"), (15, "vault_autolock_15"), (30, "vault_autolock_30"), (0, "vault_autolock_never")]:
            def set_m(m=mins):
                self.vault.auto_lock_minutes = m
            tk.Radiobutton(lock_card, text=self.t(key), variable=lock_var, value=mins,
                           command=set_m, bg=c["panel"], fg=c["text"],
                           activebackground=c["panel"], selectcolor=c["sidebar"]).pack(side="left", padx=4)

        # Backups & Maintenance frame
        bk_card = tk.LabelFrame(win, text=" " + self.t("vault_backup_section") + " ",
                                font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["text"], padx=10, pady=8)
        bk_card.pack(fill="x", padx=18, pady=(0, 8))

        sched_row = tk.Frame(bk_card, bg=c["panel"])
        sched_row.pack(fill="x", pady=(0, 6))
        tk.Label(sched_row, text=self.t("vault_schedule_label"), bg=c["panel"], fg=c["text"]).pack(side="left")
        sched_var = tk.StringVar(value=self.vault.backup_schedule)
        om = tk.OptionMenu(sched_row, sched_var, "daily", "weekly", "manual",
                           command=lambda val: setattr(self.vault, "backup_schedule", val))
        om.configure(bg=c["entry"], fg=c["text"], relief="flat", highlightthickness=0)
        om.pack(side="left", padx=6)
        tk.Label(sched_row, text=self.t("vault_retention_label", count=self.vault.retention_count),
                 bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(side="right")

        btn_grid = tk.Frame(bk_card, bg=c["panel"])
        btn_grid.pack(fill="x", pady=2)

        def do_backup_now():
            try:
                p = self.vault.create_backup()
                messagebox.showinfo(self.t("vault_dialog_title"), self.t("vault_backup_success", path=p), parent=win)
            except Exception as ex:
                messagebox.showerror(self.t("vault_dialog_title"), str(ex), parent=win)

        def do_restore():
            p = filedialog.askopenfilename(title=self.t("vault_restore_btn"),
                                           initialdir=self.vault.backup_dir,
                                           filetypes=[("Vault / History", "*.enc *.json"), ("All Files", "*.*")], parent=win)
            if not p:
                return
            pw = None
            if p.endswith(".enc"):
                pw = simpledialog.askstring(self.t("vault_dialog_title"), self.t("vault_passphrase_label"), show="*", parent=win)
                if not pw:
                    return
            try:
                self.vault.restore_backup(p, passphrase=pw)
                self.chats = self.load_history()
                if self.chats:
                    self.current_id = self.chats[-1]["id"]
                else:
                    self.make_draft()
                self.refresh_history_list()
                self.display_chat()
                self.update_vault_ui()
                win.destroy()
                messagebox.showinfo(self.t("vault_dialog_title"), self.t("vault_restore_success"), parent=self.root)
            except Exception as ex:
                messagebox.showerror(self.t("vault_dialog_title"), str(ex), parent=win)

        def do_verify():
            ok, msg = self.vault.verify_integrity()
            if ok:
                messagebox.showinfo(self.t("vault_integrity_title"), f"✅ {msg}", parent=win)
            else:
                messagebox.showerror(self.t("vault_integrity_title"), f"❌ {msg}", parent=win)

        def do_vacuum():
            try:
                o, n = self.vault.vacuum()
                messagebox.showinfo(self.t("vault_dialog_title"), self.t("vault_vacuum_success", old_size=o, new_size=n), parent=win)
            except Exception as ex:
                messagebox.showerror(self.t("vault_dialog_title"), str(ex), parent=win)

        Button(btn_grid, text=self.t("vault_backup_now_btn"), command=do_backup_now,
               bg=c["accent"], fg="white", relief="flat", padx=6, pady=4, cursor="hand2").pack(side="left", padx=2)
        Button(btn_grid, text=self.t("vault_restore_btn"), command=do_restore,
               bg=c["accent"], fg="white", relief="flat", padx=6, pady=4, cursor="hand2").pack(side="left", padx=2)
        Button(btn_grid, text=self.t("vault_integrity_btn"), command=do_verify,
               bg=c["panel"], fg=c["text"], relief="flat", padx=6, pady=4, cursor="hand2").pack(side="left", padx=2)
        Button(btn_grid, text=self.t("vault_vacuum_btn"), command=do_vacuum,
               bg=c["panel"], fg=c["text"], relief="flat", padx=6, pady=4, cursor="hand2").pack(side="left", padx=2)
        Button(win, text="Sync Bundle Wizard", command=self.open_sync_backup_wizard,
               bg=c["accent2"], fg="white", relief="flat", padx=12, pady=4, cursor="hand2").pack(pady=(6, 0))

        Button(win, text=self.t("persona_close_btn"), command=win.destroy,
               bg=c["border"], fg=c["text"], relief="flat", padx=14, pady=5, cursor="hand2").pack(pady=(6, 8))

        win.do_backup_now = do_backup_now
        win.do_restore = do_restore
        win.do_verify = do_verify
        win.do_vacuum = do_vacuum
        return win

    def _last_assistant_text(self) -> str:
        chat = next((c for c in self.chats if c.get("id") == self.current_id), None)
        for msg in reversed((chat or {}).get("messages", [])):
            if msg.get("role") == "assistant" and msg.get("content"):
                return str(msg["content"])
        return ""

    def copy_last_table_csv(self):
        """Copy Markdown tables from the active assistant reply as CSV."""
        tables = extract_tables(self._last_assistant_text())
        if not tables:
            messagebox.showinfo("Extract Table", "No Markdown tables found in the last reply.", parent=self.root)
            return ""
        csv_text = tables_to_csv(tables)
        self.root.clipboard_clear()
        self.root.clipboard_append(csv_text)
        return csv_text

    def export_last_checklist(self, path=None):
        """Export checklist items from the active assistant reply to Markdown."""
        items = extract_checklist(self._last_assistant_text())
        if not items:
            messagebox.showinfo("Extract Checklist", "No checklist items found in the last reply.", parent=self.root)
            return None
        target = path or filedialog.asksaveasfilename(defaultextension=".md", filetypes=[("Markdown", "*.md")], parent=self.root)
        return _atomic_write(target, checklist_to_markdown(items) + "\n") if target else None

    def save_last_code_blocks(self, out_dir=None):
        """Save all fenced code blocks from the active assistant reply into a folder."""
        blocks = extract_code_blocks(self._last_assistant_text())
        if not blocks:
            messagebox.showinfo("Save Code Blocks", "No code blocks found in the last reply.", parent=self.root)
            return []
        target = out_dir or filedialog.askdirectory(parent=self.root)
        return save_code_blocks(blocks, target) if target else []
    def open_sync_backup_wizard(self):
        """Open the Backup & Restore wizard for encrypted multi-store sync bundles."""
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title("Encrypted Backup & Sync Wizard")
        win.geometry("460x420")
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=c["panel"])

        tk.Label(win, text="Backup & Restore Wizard", font=("Segoe UI", 12, "bold"),
                 bg=c["panel"], fg=c["text"]).pack(anchor="w", padx=16, pady=(12, 4))
        store_vars = {name: tk.BooleanVar(value=True) for name in STORE_FILES}
        grid = tk.Frame(win, bg=c["panel"])
        grid.pack(fill="x", padx=16, pady=4)
        for i, (name, var) in enumerate(store_vars.items()):
            tk.Checkbutton(grid, text=name, variable=var, bg=c["panel"], fg=c["text"],
                           selectcolor=c["entry"]).grid(row=i // 2, column=i % 2, sticky="w", padx=6, pady=2)

        strategy_var = tk.StringVar(value=STRATEGIES[2])
        tk.Label(win, text="Conflict Strategy:", bg=c["panel"], fg=c["muted"]).pack(anchor="w", padx=16, pady=(8, 0))
        tk.OptionMenu(win, strategy_var, *STRATEGIES).pack(fill="x", padx=16, pady=(2, 6))

        tk.Label(win, text="Bundle Passphrase:", bg=c["panel"], fg=c["muted"]).pack(anchor="w", padx=16)
        pw_entry = tk.Entry(win, show="*", bg=c["entry"], fg=c["text"], relief="flat")
        pw_entry.pack(fill="x", padx=16, pady=(2, 8))

        def _selected():
            return [n for n, v in store_vars.items() if v.get()]

        def _export():
            path = filedialog.asksaveasfilename(defaultextension=".jgb", filetypes=[("JUGNU Bundle", "*.jgb *.enc")], parent=win)
            if not path:
                return
            try:
                res = export_bundle(path, pw_entry.get(), stores=_selected())
                messagebox.showinfo("Export Complete", f"Exported {len(res['manifest'])} store(s) to {path}", parent=win)
            except Exception as ex:
                messagebox.showerror("Export Error", str(ex), parent=win)

        def _verify():
            path = filedialog.askopenfilename(filetypes=[("JUGNU Bundle", "*.jgb *.enc"), ("All", "*.*")], parent=win)
            if not path:
                return
            try:
                b = verify_bundle(path, pw_entry.get())
                messagebox.showinfo("Bundle Verified", f"Schema v{b['schema_version']} valid ({len(b['manifest'])} store(s)).", parent=win)
            except Exception as ex:
                messagebox.showerror("Verification Failed", str(ex), parent=win)

        def _restore(dry_run: bool):
            path = filedialog.askopenfilename(filetypes=[("JUGNU Bundle", "*.jgb *.enc"), ("All", "*.*")], parent=win)
            if not path:
                return
            try:
                res = restore_bundle(path, pw_entry.get(), stores=_selected(), strategy=strategy_var.get(), dry_run=dry_run)
                t = res["totals"]
                summary = f"+{t['added']} added, ~{t['updated']} updated, !{t['conflicts']} conflicts, ={t['kept']} kept"
                if dry_run:
                    messagebox.showinfo("Dry-Run Preview", summary, parent=win)
                else:
                    self.chats = self.load_history()
                    self.refresh_history_list()
                    self.display_chat()
                    messagebox.showinfo("Restore Complete", summary, parent=win)
            except Exception as ex:
                messagebox.showerror("Restore Error", str(ex), parent=win)

        btns = tk.Frame(win, bg=c["panel"])
        btns.pack(fill="x", padx=16, pady=10)
        Button(btns, text="Export", command=_export, bg=c["accent"], fg="white", relief="flat", padx=8, pady=4).pack(side="left", padx=2)
        Button(btns, text="Verify", command=_verify, bg=c["panel"], fg=c["text"], relief="flat", padx=8, pady=4).pack(side="left", padx=2)
        Button(btns, text="Preview", command=lambda: _restore(True), bg=c["accent2"], fg="white", relief="flat", padx=8, pady=4).pack(side="left", padx=2)
        Button(btns, text="Restore", command=lambda: _restore(False), bg=c["accent"], fg="white", relief="flat", padx=8, pady=4).pack(side="left", padx=2)
        return win
    def get_context_budget_summary(self, max_tokens=None) -> str:
        """Return live context-window usage breakdown for the active chat."""
        chat = next((c for c in self.chats if c.get("id") == self.current_id), None)
        history = chat.get("messages", []) if chat else []
        window = max_tokens or get_model_context_window(getattr(self, "current_model", None))
        packed = pack_context(getattr(self, "system_prompt", ""), history, max_tokens=window)
        return format_context_budget(packed["budget"])

    def open_arena_dialog(self):
        """Open the Multi-Model Side-by-Side Arena Comparison modal."""
        if getattr(self, "arena_win", None) and self.arena_win.winfo_exists():
            self.arena_win.lift()
            self.arena_win.focus_force()
            return self.arena_win

        c = self.colors
        win = tk.Toplevel(self.root)
        self.arena_win = win
        win.title("⚔️ " + self.t("arena_title"))
        win.geometry("960x680")
        win.minsize(820, 540)
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=c["panel"])

        # Models list
        models = list_local_models()
        model_a_var = tk.StringVar(value=models[0] if models else "")
        model_b_var = tk.StringVar(value=models[1] if len(models) > 1 else (models[0] if models else ""))

        # Top Header Frame
        hdr = tk.Frame(win, bg=c["panel"])
        hdr.pack(fill="x", padx=18, pady=(12, 6))
        tk.Label(hdr, text="⚔️  " + self.t("arena_title"),
                 font=("Segoe UI", 13, "bold"), bg=c["panel"], fg=c["text"]).pack(anchor="w")
        tk.Label(hdr, text=self.t("arena_subtitle"),
                 font=("Segoe UI", 9), bg=c["panel"], fg=c["muted"]).pack(anchor="w")

        # Selectors Bar
        sel_row = tk.Frame(win, bg=c["sidebar"], padx=10, pady=6)
        sel_row.pack(fill="x", padx=18, pady=(0, 8))

        tk.Label(sel_row, text=self.t("arena_model_a") + ":", bg=c["sidebar"], fg=c["text"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 4))
        om_a = tk.OptionMenu(sel_row, model_a_var, *models)
        om_a.configure(bg=c["entry"], fg=c["text"], relief="flat", highlightthickness=0)
        om_a.pack(side="left", padx=(0, 16))

        tk.Label(sel_row, text="⚡ VS ⚡", bg=c["sidebar"], fg=c["accent2"], font=("Segoe UI", 10, "bold")).pack(side="left", padx=12)

        tk.Label(sel_row, text=self.t("arena_model_b") + ":", bg=c["sidebar"], fg=c["text"], font=("Segoe UI", 9, "bold")).pack(side="left", padx=(12, 4))
        om_b = tk.OptionMenu(sel_row, model_b_var, *models)
        om_b.configure(bg=c["entry"], fg=c["text"], relief="flat", highlightthickness=0)
        om_b.pack(side="left")

        # Split Panes Container
        panes_box = tk.Frame(win, bg=c["panel"])
        panes_box.pack(fill="both", expand=True, padx=18, pady=(0, 8))
        panes_box.columnconfigure(0, weight=1, uniform="arena_col")
        panes_box.columnconfigure(1, weight=1, uniform="arena_col")
        panes_box.rowconfigure(0, weight=1)

        def make_pane(col: int, model_var: tk.StringVar, pane_letter: str):
            frame = tk.LabelFrame(panes_box, text=f" {self.t('arena_model_a' if pane_letter == 'A' else 'arena_model_b')} ",
                                  font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["text"], padx=8, pady=6)
            frame.grid(row=0, column=col, sticky="nsew", padx=4)

            top_bar = tk.Frame(frame, bg=c["panel"])
            top_bar.pack(fill="x", pady=(0, 4))
            lbl_name = tk.Label(top_bar, textvariable=model_var, font=("Segoe UI", 9, "bold"), bg=c["panel"], fg=c["accent"])
            lbl_name.pack(side="left")
            lbl_status = tk.Label(top_bar, text=self.t("arena_status_idle"), font=("Segoe UI", 8), bg=c["panel"], fg=c["muted"])
            lbl_status.pack(side="right")

            txt = tk.Text(frame, wrap="word", font=("Segoe UI", 10), bg=c["entry"], fg=c["text"],
                          insertbackground=c["text"], relief="flat", highlightthickness=1,
                          highlightbackground=c["border"], height=12)
            txt.pack(fill="both", expand=True, pady=(0, 6))

            hud = tk.Frame(frame, bg=c["sidebar"], padx=6, pady=4)
            hud.pack(fill="x", pady=(0, 6))
            lbl_ttft = tk.Label(hud, text="TTFT: —", font=("Segoe UI", 8), bg=c["sidebar"], fg=c["text"])
            lbl_ttft.pack(side="left", padx=4)
            lbl_tps = tk.Label(hud, text="Speed: —", font=("Segoe UI", 8), bg=c["sidebar"], fg=c["text"])
            lbl_tps.pack(side="left", padx=4)
            lbl_lat = tk.Label(hud, text="Latency: —", font=("Segoe UI", 8), bg=c["sidebar"], fg=c["text"])
            lbl_lat.pack(side="left", padx=4)
            lbl_tok = tk.Label(hud, text="Tokens: —", font=("Segoe UI", 8), bg=c["sidebar"], fg=c["text"])
            lbl_tok.pack(side="left", padx=4)

            btn_win = Button(frame, text=self.t("arena_winner_btn"), state="disabled",
                             bg=c["accent"], fg="white", activebackground=c["accent2"], relief="flat", pady=4, cursor="hand2")
            btn_win.pack(fill="x")

            return {
                "txt": txt, "status": lbl_status, "ttft": lbl_ttft,
                "tps": lbl_tps, "lat": lbl_lat, "tok": lbl_tok, "btn_win": btn_win
            }

        pane_a = make_pane(0, model_a_var, "A")
        pane_b = make_pane(1, model_b_var, "B")

        # Bottom Controls
        bottom_frame = tk.Frame(win, bg=c["panel"])
        bottom_frame.pack(fill="x", padx=18, pady=(0, 10))

        tk.Label(bottom_frame, text=self.t("arena_prompt_placeholder"),
                 bg=c["panel"], fg=c["muted"], font=("Segoe UI", 8)).pack(anchor="w")

        prompt_box = tk.Text(bottom_frame, height=2, wrap="word", font=("Segoe UI", 10),
                             bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat",
                             highlightthickness=1, highlightbackground=c["border"])
        prompt_box.pack(fill="x", pady=(2, 6))
        prompt_box.focus_set()

        ctrl_row = tk.Frame(bottom_frame, bg=c["panel"])
        ctrl_row.pack(fill="x")

        def update_pane_ui(pane_data: dict, metric: ArenaMetric):
            if not win.winfo_exists():
                return
            if metric.error:
                pane_data["status"].configure(text=self.t("arena_status_error", error=metric.error[:24]), fg=c["accent2"])
            elif metric.status == "generating":
                pane_data["status"].configure(text=self.t("arena_status_streaming"), fg=c["accent"])
            elif metric.status == "completed":
                pane_data["status"].configure(text=self.t("arena_status_completed"), fg="#10B981")

            pane_data["ttft"].configure(text=self.t("arena_ttft_label", val=metric.ttft) if metric.ttft > 0 else "TTFT: —")
            pane_data["tps"].configure(text=self.t("arena_tps_label", val=metric.tps) if metric.tps > 0 else "Speed: —")
            pane_data["lat"].configure(text=self.t("arena_latency_label", val=metric.total_latency) if metric.total_latency > 0 else "Latency: —")
            pane_data["tok"].configure(text=self.t("arena_tokens_label", val=metric.token_count) if metric.token_count > 0 else "Tokens: —")

        def on_chunk_a(delta: str, metric: ArenaMetric):
            def step():
                pane_a["txt"].insert("end", delta)
                pane_a["txt"].see("end")
                update_pane_ui(pane_a, metric)
            self.root.after(0, step)

        def on_chunk_b(delta: str, metric: ArenaMetric):
            def step():
                pane_b["txt"].insert("end", delta)
                pane_b["txt"].see("end")
                update_pane_ui(pane_b, metric)
            self.root.after(0, step)

        def on_complete():
            def step():
                btn_run.configure(state="normal")
                btn_stop.configure(state="disabled")
                update_pane_ui(pane_a, self.arena_session.metrics_a)
                update_pane_ui(pane_b, self.arena_session.metrics_b)
                if not self.arena_session.metrics_a.error and self.arena_session.text_a:
                    pane_a["btn_win"].configure(state="normal")
                if not self.arena_session.metrics_b.error and self.arena_session.text_b:
                    pane_b["btn_win"].configure(state="normal")
            self.root.after(0, step)

        def do_run(_event=None):
            prompt = prompt_box.get("1.0", "end").strip()
            if not prompt:
                return
            pane_a["txt"].delete("1.0", "end")
            pane_b["txt"].delete("1.0", "end")
            pane_a["btn_win"].configure(state="disabled")
            pane_b["btn_win"].configure(state="disabled")
            btn_run.configure(state="disabled")
            btn_stop.configure(state="normal")

            self.arena_session = ArenaSession(model_a_var.get(), model_b_var.get())
            persona = self.persona_manager.get_persona(self.current_persona_id)
            sys_prompt = build_system_prompt(self.language, local_datetime_text(),
                                             persona_prompt=persona.system_prompt)
            self.arena_session.dispatch(prompt, sys_prompt, on_chunk_a, on_chunk_b, on_complete)

        def do_stop():
            if self.arena_session:
                self.arena_session.cancel()
            btn_run.configure(state="normal")
            btn_stop.configure(state="disabled")

        def choose_winner(choice: str):
            if not self.arena_session:
                return
            result = self.arena_session.select_winner(choice)
            prompt = self.arena_session.prompt

            chat = self.current_chat()
            if not chat:
                self.make_draft()
                chat = self.current_chat()

            user_msg = {"role": "user", "content": prompt, "time": message_time_text()}
            asst_msg = {
                "role": "assistant",
                "content": result["content"],
                "time": message_time_text(),
            }
            chat["messages"].extend([user_msg, asst_msg])

            if chat.get("title") in ("New Chat", "", None):
                chat["title"] = prompt[:30].strip() or "Arena Chat"

            self.save_history()
            self.refresh_history_list()
            self.display_chat()
            win.destroy()
            messagebox.showinfo(self.t("arena_title"),
                                self.t("arena_winner_toast", model=result["arena"]["model"]),
                                parent=self.root)

        pane_a["btn_win"].configure(command=lambda: choose_winner("A"))
        pane_b["btn_win"].configure(command=lambda: choose_winner("B"))

        btn_run = Button(ctrl_row, text=self.t("arena_run_btn"), command=do_run,
                         bg=c["accent"], fg="white", activebackground=c["accent2"],
                         relief="flat", padx=12, pady=5, cursor="hand2")
        btn_run.pack(side="left", padx=(0, 6))

        btn_stop = Button(ctrl_row, text=self.t("arena_stop_btn"), command=do_stop, state="disabled",
                          bg=c["accent2"], fg="white", activebackground=c["danger"],
                          relief="flat", padx=10, pady=5, cursor="hand2")
        btn_stop.pack(side="left", padx=(0, 6))

        Button(ctrl_row, text=self.t("persona_close_btn"), command=win.destroy,
               bg=c["border"], fg=c["text"], relief="flat", padx=12, pady=5, cursor="hand2").pack(side="right")

        win.prompt_box = prompt_box
        win.btn_run = btn_run
        win.btn_stop = btn_stop
        win.pane_a = pane_a
        win.pane_b = pane_b
        win.do_run = do_run
        win.do_stop = do_stop
        win.choose_winner = choose_winner
        win.model_a_var = model_a_var
        win.model_b_var = model_b_var
        return win

    def open_prompt_library(self):
        """Open the Reusable Prompt Template Library dialog."""
        if getattr(self, "prompt_win", None) and self.prompt_win.winfo_exists():
            self.prompt_win.lift()
            self.prompt_win.focus_force()
            return self.prompt_win

        def insert_into_input(text: str):
            existing = self.input_box.get("1.0", "end-1c")
            prefix = "\n" if existing.strip() else ""
            self.input_box.insert(tk.INSERT, prefix + text)
            self.input_box.see(tk.INSERT)
            self.input_box.focus_set()

        self.prompt_win = PromptLibraryDialog(
            self.root,
            manager=self.prompt_library,
            colors=self.colors,
            t_fn=self.t,
            on_insert=insert_into_input,
            button_cls=Button,
        )
        return self.prompt_win

    def open_workflow_dialog(self):
        """Open the Multi-Step Prompt Chaining & AI Pipeline Builder dialog."""
        if getattr(self, "workflow_win", None) and self.workflow_win.winfo_exists():
            self.workflow_win.lift()
            self.workflow_win.focus_force()
            return self.workflow_win

        def insert_output(text: str):
            existing = self.input_box.get("1.0", "end-1c")
            prefix = "\n" if existing.strip() else ""
            self.input_box.insert(tk.INSERT, prefix + text)
            self.input_box.see(tk.INSERT)
            self.input_box.focus_set()

        persona = self.persona_manager.get_persona(self.current_persona_id)
        sys_prompt = build_system_prompt(self.language, local_datetime_text(),
                                         persona_prompt=persona.system_prompt)
        self.workflow_win = WorkflowPipelineDialog(
            self.root,
            manager=self.workflow_manager,
            persona_manager=self.persona_manager,
            base_system_prompt=sys_prompt,
            colors=self.colors,
            t_fn=self.t,
            on_insert=insert_output,
            button_cls=Button,
        )
        return self.workflow_win

    def open_snippet_shelf(self):
        """Open the Smart Code & Answer Snippet Shelf dialog."""
        if getattr(self, "snippet_win", None) and self.snippet_win.winfo_exists():
            self.snippet_win.lift()
            self.snippet_win.focus_force()
            self.snippet_win.refresh_list(keep_selection=True)
            return self.snippet_win

        def insert_snippet(text: str):
            existing = self.input_box.get("1.0", "end-1c")
            prefix = "\n" if existing.strip() else ""
            self.input_box.insert(tk.INSERT, prefix + text)
            self.input_box.see(tk.INSERT)
            self.input_box.focus_set()

        self.snippet_win = SnippetShelfDialog(
            self.root,
            manager=self.snippet_shelf,
            colors=self.colors,
            t_fn=self.t,
            on_insert=insert_snippet,
            button_cls=Button,
        )
        return self.snippet_win

    def pin_message_snippet(self, text, button=None):
        """Pin an assistant answer or its primary code block to the Snippet Shelf."""
        chat = self.current_chat()
        cid = chat.get("id") if chat else None
        snip = self.snippet_shelf.pin_from_message(text, source_chat_id=cid)
        self.set_status("snippet_saved_status", title=snip.title)
        if getattr(self, "snippet_win", None) and self.snippet_win.winfo_exists():
            self.snippet_win.refresh_list(select_id=snip.id)
        if button is not None:
            try:
                button.configure(text=self.t("snippet_pinned_bubble_btn"),
                                 fg="#10B981" if self.dark_mode else "#059669")
                self.root.after(1500, lambda: button.winfo_exists() and button.configure(
                    text=self.t("snippet_pin_bubble_btn"), fg=self.colors["muted"]
                ))
            except tk.TclError:
                pass
        return snip

    def open_diagnostics_dialog(self):
        """Open the Offline Model Health, Latency Benchmark & Resource Profiler dialog."""
        if getattr(self, "diagnostics_win", None) and self.diagnostics_win.winfo_exists():
            self.diagnostics_win.lift()
            self.diagnostics_win.focus_force()
            return self.diagnostics_win

        self.diagnostics_win = DiagnosticsDialog(
            self.root,
            manager=self.diagnostics_manager,
            colors=self.colors,
            t_fn=self.t,
            button_cls=Button,
        )
        return self.diagnostics_win

    def open_diff_viewer_dialog(self, original_text="", suggested_text=""):
        """Open Side-by-Side & Unified Diff Reviewer dialog for AI-suggested edits."""
        if getattr(self, "diff_win", None) and self.diff_win.winfo_exists():
            win = self.diff_win
            win.lift()
            win.focus_force()
            if original_text or suggested_text:
                if original_text:
                    win.orig_text.delete("1.0", "end")
                    win.orig_text.insert("1.0", original_text)
                if suggested_text:
                    win.new_text.delete("1.0", "end")
                    win.new_text.insert("1.0", suggested_text)
                win.compute_diff()
            return win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("diff_title"))
        win.configure(bg=c["bg"])
        win.geometry("900x640")
        win.transient(self.root)
        self.diff_win = win

        top = tk.Frame(win, bg=c["bg"], padx=14, pady=10)
        top.pack(fill="x")

        editors = tk.Frame(win, bg=c["bg"], padx=14)
        editors.pack(fill="x")
        left_col = tk.Frame(editors, bg=c["bg"])
        left_col.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right_col = tk.Frame(editors, bg=c["bg"])
        right_col.pack(side="left", fill="both", expand=True)

        tk.Label(left_col, text=self.t("diff_orig_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        orig_text = tk.Text(left_col, height=7, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Consolas", 9), wrap="none")
        orig_text.pack(fill="x", pady=(2, 6))
        orig_text.insert("1.0", original_text)

        tk.Label(right_col, text=self.t("diff_new_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        new_text = tk.Text(right_col, height=7, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Consolas", 9), wrap="none")
        new_text.pack(fill="x", pady=(2, 6))
        new_text.insert("1.0", suggested_text)

        ctrl = tk.Frame(win, bg=c["bg"], padx=14, pady=4)
        ctrl.pack(fill="x")

        view_mode = ["side"]
        state = {"session": None}

        hunks_bar = tk.Frame(win, bg=c["bg"], padx=14)
        hunks_bar.pack(fill="x")

        diff_out = tk.Text(win, height=13, bg=c["panel"], fg=c["text"], relief="flat", font=("Consolas", 9), wrap="none")
        diff_out.pack(fill="both", expand=True, padx=14, pady=(6, 10))
        diff_out.configure(state="disabled")

        def render_diff():
            sess = state["session"]
            diff_out.configure(state="normal")
            diff_out.delete("1.0", "end")
            if not sess or not sess.hunks:
                diff_out.insert("1.0", self.t("diff_no_changes"))
            elif view_mode[0] == "unified":
                diff_out.insert("1.0", sess.unified_diff_text)
            else:
                diff_out.insert("1.0", sess.format_side_by_side())
            diff_out.configure(state="disabled")

        def rebuild_hunk_toggles():
            for w in hunks_bar.winfo_children():
                w.destroy()
            sess = state["session"]
            if not sess:
                return
            for hunk in sess.hunks:
                var = tk.BooleanVar(value=hunk.accepted)
                cb = tk.Checkbutton(
                    hunks_bar,
                    text=f"Hunk #{hunk.index}",
                    variable=var,
                    bg=c["bg"], fg=c["text"], selectcolor=c["panel"],
                    activebackground=c["bg"], activeforeground=c["accent"],
                    command=lambda idx=hunk.index, v=var: toggle_hunk(idx, v.get()),
                )
                cb.pack(side="left", padx=(0, 8))

        def toggle_hunk(idx, accepted):
            sess = state["session"]
            if sess:
                sess.accept_hunk(idx, bool(accepted))
                render_diff()

        def compute_diff():
            sess = build_diff_session(orig_text.get("1.0", "end-1c"), new_text.get("1.0", "end-1c"))
            state["session"] = sess
            win.session = sess
            rebuild_hunk_toggles()
            render_diff()
            return sess

        def set_view_mode(mode):
            view_mode[0] = "unified" if mode == "unified" else "side"
            render_diff()

        def accept_all():
            if state["session"]:
                state["session"].accept_all()
                rebuild_hunk_toggles()
                render_diff()

        def reject_all():
            if state["session"]:
                state["session"].reject_all()
                rebuild_hunk_toggles()
                render_diff()

        def copy_patched():
            sess = state["session"] or compute_diff()
            patched = sess.build_patched_text()
            self.root.clipboard_clear()
            self.root.clipboard_append(patched)
            self.set_status("diff_copied_status")
            return patched

        Button(ctrl, text=self.t("diff_compare_btn"), command=compute_diff, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=5).pack(side="left", padx=(0, 6))
        Button(ctrl, text=self.t("diff_view_side_btn"), command=lambda: set_view_mode("side"), bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=5).pack(side="left", padx=(0, 6))
        Button(ctrl, text=self.t("diff_view_unified_btn"), command=lambda: set_view_mode("unified"), bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=5).pack(side="left", padx=(0, 6))
        Button(ctrl, text=self.t("diff_accept_all_btn"), command=accept_all, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=8, pady=5).pack(side="left", padx=(0, 6))
        Button(ctrl, text=self.t("diff_reject_all_btn"), command=reject_all, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=8, pady=5).pack(side="left", padx=(0, 6))
        Button(ctrl, text=self.t("diff_copy_patched_btn"), command=copy_patched, bg=c["accent2"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=5).pack(side="right")

        win.orig_text = orig_text
        win.new_text = new_text
        win.diff_text = diff_out
        win.compute_diff = compute_diff
        win.set_view_mode = set_view_mode
        win.toggle_hunk = toggle_hunk
        win.copy_patched = copy_patched
        win.session = None
        if original_text or suggested_text:
            compute_diff()
        return win

    def run_macro(self, key, clipboard_override=None, selection_override=None, send=True):
        macro = self.macro_manager.get_macro(key)
        if macro is None:
            raise ValueError(f"Macro '{key}' not found.")
        if selection_override is not None:
            selection = selection_override
        else:
            try:
                selection = self.input_box.get("sel.first", "sel.last")
            except tk.TclError:
                selection = self.input_box.get("1.0", "end-1c").strip()
        if clipboard_override is not None:
            clipboard = clipboard_override
        else:
            try:
                clipboard = self.root.clipboard_get()
            except tk.TclError:
                clipboard = ""
        rendered = macro.render(clipboard=clipboard, selection=selection)
        if macro.persona_id:
            self.current_persona_id = macro.persona_id
            chat = self.current_chat()
            if chat is not None:
                chat["persona_id"] = macro.persona_id
            self.update_persona_ui()
        if macro.model:
            chat = self.current_chat()
            if chat is not None:
                chat["model_override"] = macro.model
        self.input_box.delete("1.0", "end")
        self.input_box.insert("1.0", rendered)
        self.set_status("macro_ran_status", name=macro.name)
        if send and rendered:
            self.send_message()
        return rendered

    def open_macros_dialog(self):
        if getattr(self, "macros_win", None) and self.macros_win.winfo_exists():
            self.macros_win.lift()
            self.macros_win.focus_force()
            return self.macros_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("macros_title"))
        win.configure(bg=c["bg"])
        win.geometry("720x500")
        win.transient(self.root)
        self.macros_win = win

        outer = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        outer.pack(fill="both", expand=True)
        left = tk.Frame(outer, bg=c["sidebar"], width=220)
        left.pack(side="left", fill="y", padx=(0, 12))
        lb = tk.Listbox(left, bg=c["sidebar"], fg=c["text"], relief="flat",
                        font=("Segoe UI", 10), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, padx=6, pady=6)

        form = tk.Frame(outer, bg=c["bg"])
        form.pack(side="left", fill="both", expand=True)

        def make_entry(label_key):
            tk.Label(form, text=self.t(label_key), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
            e = tk.Entry(form, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
            e.pack(fill="x", pady=(2, 7), ipady=4)
            return e

        name_entry = make_entry("macro_name_label")
        shortcut_entry = make_entry("macro_shortcut_label")
        persona_entry = make_entry("macro_persona_label")
        model_entry = make_entry("macro_model_label")

        tk.Label(form, text=self.t("macro_prefix_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        prefix_text = tk.Text(form, height=5, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Consolas", 9))
        prefix_text.pack(fill="x", pady=(2, 10))

        selected_id = [None]

        def load_form(macro):
            selected_id[0] = macro.id
            for ent, val in ((name_entry, macro.name), (shortcut_entry, macro.shortcut),
                             (persona_entry, macro.persona_id), (model_entry, macro.model)):
                ent.delete(0, "end")
                ent.insert(0, val)
            prefix_text.delete("1.0", "end")
            prefix_text.insert("1.0", macro.prompt_prefix)

        def refresh_list(select_id=None):
            lb.delete(0, "end")
            macros = self.macro_manager.list_macros()
            target_idx = 0
            for idx, m in enumerate(macros):
                sc = f" [{m.shortcut}]" if m.shortcut else ""
                lb.insert("end", f"{m.name}{sc}")
                if select_id and m.id == select_id:
                    target_idx = idx
            if macros:
                lb.selection_set(target_idx)
                load_form(macros[target_idx])

        def on_select(_evt=None):
            sel = lb.curselection()
            macros = self.macro_manager.list_macros()
            if sel and sel[0] < len(macros):
                load_form(macros[sel[0]])

        lb.bind("<<ListboxSelect>>", on_select)

        def do_new():
            selected_id[0] = None
            for ent in (name_entry, shortcut_entry, model_entry):
                ent.delete(0, "end")
            persona_entry.delete(0, "end")
            persona_entry.insert(0, "default")
            prefix_text.delete("1.0", "end")
            name_entry.focus_set()

        def do_save():
            try:
                kwargs = {
                    "name": name_entry.get().strip(),
                    "shortcut": shortcut_entry.get().strip(),
                    "persona_id": persona_entry.get().strip() or "default",
                    "model": model_entry.get().strip(),
                    "prompt_prefix": prefix_text.get("1.0", "end-1c").strip(),
                }
                if selected_id[0]:
                    m = self.macro_manager.update_macro(selected_id[0], **kwargs)
                else:
                    m = self.macro_manager.create_macro(**kwargs)
                self.bind_macro_hotkeys()
                refresh_list(select_id=m.id)
                return m
            except Exception as exc:
                messagebox.showerror(self.t("macro_error_title"), str(exc), parent=win)
                return None

        def do_run(send=True):
            target = selected_id[0]
            if not target:
                m = do_save()
                if not m:
                    return None
                target = m.id
            rendered = self.run_macro(target, send=send)
            if win.winfo_exists():
                win.destroy()
            return rendered

        def do_delete():
            if not selected_id[0]:
                return
            try:
                self.macro_manager.delete_macro(selected_id[0])
                self.bind_macro_hotkeys()
                refresh_list()
            except Exception as exc:
                messagebox.showerror(self.t("macro_error_title"), str(exc), parent=win)

        def do_import():
            path = filedialog.askopenfilename(parent=win, filetypes=[("JSON", "*.json")])
            if path:
                try:
                    self.macro_manager.import_json(path)
                    self.bind_macro_hotkeys()
                    refresh_list()
                except Exception as exc:
                    messagebox.showerror(self.t("macro_error_title"), str(exc), parent=win)

        def do_export():
            path = filedialog.asksaveasfilename(parent=win, defaultextension=".json", filetypes=[("JSON", "*.json")])
            if path:
                self.macro_manager.export_json(path, include_builtin=True)

        btns = tk.Frame(form, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("macro_run_btn"), command=do_run, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=6).pack(side="left", padx=(0, 4))
        Button(btns, text=self.t("macro_save_btn"), command=do_save, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=6).pack(side="left", padx=(0, 4))
        Button(btns, text=self.t("macro_new_btn"), command=do_new, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=8, pady=6).pack(side="left", padx=(0, 4))
        Button(btns, text=self.t("macro_delete_btn"), command=do_delete, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=8, pady=6).pack(side="left", padx=(0, 4))
        Button(btns, text=self.t("macro_import_btn"), command=do_import, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 8), padx=6, pady=6).pack(side="right", padx=(4, 0))
        Button(btns, text=self.t("macro_export_btn"), command=do_export, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 8), padx=6, pady=6).pack(side="right")

        refresh_list()
        win.name_entry = name_entry
        win.shortcut_entry = shortcut_entry
        win.persona_entry = persona_entry
        win.model_entry = model_entry
        win.prefix_text = prefix_text
        win.do_new = do_new
        win.do_save = do_save
        win.do_run = do_run
        win.do_delete = do_delete
        return win

    def open_kb_dialog(self):
        """Open Local Semantic Vector Knowledge Base & RAG manager dialog."""
        if getattr(self, "kb_win", None) and self.kb_win.winfo_exists():
            self.kb_win.lift()
            self.kb_win.focus_force()
            return self.kb_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("kb_title"))
        win.configure(bg=c["bg"])
        win.geometry("740x540")
        win.transient(self.root)
        self.kb_win = win

        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        tk.Label(body, text=self.t("kb_collection_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        col_entry = tk.Entry(body, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        col_entry.pack(fill="x", pady=(2, 8), ipady=4)
        col_entry.insert(0, "default")

        tk.Label(body, text=self.t("kb_folder_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        row_path = tk.Frame(body, bg=c["bg"])
        row_path.pack(fill="x", pady=(2, 8))
        path_entry = tk.Entry(row_path, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        path_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))

        def browse_folder():
            folder = filedialog.askdirectory(parent=win)
            if folder:
                path_entry.delete(0, "end")
                path_entry.insert(0, folder)

        Button(row_path, text=self.t("kb_browse_btn"), command=browse_folder, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=4).pack(side="right")

        kb_enabled_var = tk.BooleanVar(value=self.kb_enabled)
        tk.Checkbutton(
            body,
            text=self.t("kb_toggle_label"),
            variable=kb_enabled_var,
            bg=c["bg"], fg=c["text"], selectcolor=c["panel"],
            activebackground=c["bg"], activeforeground=c["accent"],
            command=lambda: setattr(self, "kb_enabled", bool(kb_enabled_var.get())),
        ).pack(anchor="w", pady=(0, 8))

        st = self.rag_engine.stats()
        init_status = f"Collections: {', '.join(st['collections']) or 'none'} | Files: {st['files']} | Chunks: {st['chunks']}"
        status_lbl = tk.Label(body, text=init_status if st["chunks"] else self.t("kb_empty"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9), anchor="w")
        status_lbl.pack(fill="x", pady=(0, 8))

        ctrl = tk.Frame(body, bg=c["bg"])
        ctrl.pack(fill="x", pady=(0, 10))

        def finish_index(res=None, err=None):
            if err:
                status_lbl.configure(text=f"Error: {err}")
                messagebox.showerror(self.t("kb_error_title"), str(err), parent=win)
                return None
            msg = self.t(
                "kb_status_indexed",
                indexed=res["indexed_files"],
                added=res["added_chunks"],
                skipped=res["skipped_unchanged"],
                mode=res["mode"],
            )
            if win.winfo_exists():
                status_lbl.configure(text=msg)
            return res

        def do_index(background=True):
            target = path_entry.get().strip()
            col = col_entry.get().strip() or "default"
            if not target:
                return None
            if not background:
                try:
                    res = self.rag_engine.index_path_source(target, collection=col)
                    return finish_index(res=res)
                except Exception as exc:
                    return finish_index(err=exc)

            status_lbl.configure(text=f"Indexing {target}…")

            def worker():
                try:
                    res = self.rag_engine.index_path_source(
                        target,
                        collection=col,
                        progress_cb=lambda idx, total, fp: self.root.after(
                            0,
                            lambda i=idx, t=total, f=os.path.basename(fp): win.winfo_exists() and status_lbl.configure(
                                text=f"Indexing ({i}/{t}): {f}"
                            ),
                        ),
                    )
                    self.root.after(0, lambda: finish_index(res=res))
                except Exception as exc:
                    self.root.after(0, lambda e=exc: finish_index(err=e))

            threading.Thread(target=worker, daemon=True).start()
            return None

        def do_clear():
            col = col_entry.get().strip() or None
            removed = self.rag_engine.clear(collection=col)
            status_lbl.configure(text=self.t("kb_status_cleared", count=removed))
            output_text.configure(state="normal")
            output_text.delete("1.0", "end")
            output_text.configure(state="disabled")
            return removed

        Button(ctrl, text=self.t("kb_index_btn"), command=do_index, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 8))
        Button(ctrl, text=self.t("kb_clear_btn"), command=do_clear, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left")

        tk.Label(body, text=self.t("kb_search_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        srow = tk.Frame(body, bg=c["bg"])
        srow.pack(fill="x", pady=(2, 8))
        search_entry = tk.Entry(srow, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))

        output_text = tk.Text(body, height=10, bg=c["panel"], fg=c["text"], relief="flat", font=("Consolas", 9))
        output_text.pack(fill="both", expand=True)
        output_text.configure(state="disabled")

        def do_search():
            q = search_entry.get().strip()
            col = col_entry.get().strip() or None
            res = self.rag_engine.search(q, collection=col)
            output_text.configure(state="normal")
            output_text.delete("1.0", "end")
            if not res["results"]:
                output_text.insert("1.0", self.t("kb_empty"))
            else:
                lines = [f"{r.citation_id} ({r.source_label}) [{r.score}]\n{r.chunk.text}" for r in res["results"]]
                output_text.insert("1.0", f"[Mode: {res['mode']}]\n\n" + "\n\n---\n\n".join(lines))
            output_text.configure(state="disabled")
            return res

        Button(srow, text=self.t("kb_search_btn"), command=do_search, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=4).pack(side="right")

        win.collection_entry = col_entry
        win.path_entry = path_entry
        win.search_entry = search_entry
        win.output_text = output_text
        win.status_lbl = status_lbl
        win.kb_enabled_var = kb_enabled_var
        win.do_index = do_index
        win.do_clear = do_clear
        win.do_search = do_search
        return win

    def switch_message_branch(self, node_id, delta):
        chat = self.current_chat()
        if not chat:
            return
        tree = ensure_chat_tree(chat)
        tree.switch_sibling(node_id, delta)
        sync_chat_tree(chat, tree)
        if chat in self.chats:
            self.save_history()
        self.display_chat()
        self.set_status("tree_switched_status")

    def fork_from_message(self, node_id):
        chat = self.current_chat()
        if not chat:
            return
        tree = ensure_chat_tree(chat)
        tree.fork_at(node_id)
        sync_chat_tree(chat, tree)
        if chat in self.chats:
            self.save_history()
        self.display_chat()
        self.set_status("tree_fork_done_status")

    def edit_and_fork_message(self, node_id, new_text=None, trigger_send=True):
        chat = self.current_chat()
        if not chat:
            return None
        tree = ensure_chat_tree(chat)
        if node_id not in tree.nodes:
            return None
        orig = tree.nodes[node_id]
        if new_text is None:
            new_text = simpledialog.askstring(
                self.t("tree_edit_prompt_title"),
                self.t("tree_edit_fork_btn") + ":",
                initialvalue=orig.content,
                parent=self.root,
            )
        if not new_text or not new_text.strip():
            return None
        new_node = tree.edit_and_fork(node_id, new_text.strip(), timestamp=message_time_text())
        sync_chat_tree(chat, tree)
        if chat in self.chats:
            self.save_history()
        self.display_chat()
        if trigger_send and orig.role == "user" and not self.busy:
            self.busy = True
            self.send_btn.configure(state="disabled")
            self.set_status("status_thinking")
            threading.Thread(target=self.ask_ollama, args=(chat["id"],), daemon=True).start()
        return new_node

    def open_tree_explorer_dialog(self):
        """Open interactive Conversation Tree Explorer dialog."""
        if getattr(self, "tree_win", None) and self.tree_win.winfo_exists():
            self.tree_win.lift()
            self.tree_win.focus_force()
            return self.tree_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("tree_title"))
        win.configure(bg=c["bg"])
        win.geometry("680x440")
        win.transient(self.root)
        self.tree_win = win

        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        lb = tk.Listbox(body, bg=c["panel"], fg=c["text"], relief="flat",
                        font=("Consolas", 9), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, pady=(0, 10))

        nodes_map = []

        def refresh_tree():
            lb.delete(0, "end")
            nodes_map.clear()
            chat = self.current_chat()
            if not chat:
                return
            tree = ensure_chat_tree(chat)
            for item in tree.list_branches():
                indent = "  " * item["depth"]
                active = "● " if item["active"] else "○ "
                sib = f" [{item['sibling']}]" if item["has_siblings"] else ""
                lb.insert("end", f"{active}{indent}{item['role']}{sib}: {item['preview']}")
                nodes_map.append(item["id"])

        def selected_node_id():
            sel = lb.curselection()
            if sel and sel[0] < len(nodes_map):
                return nodes_map[sel[0]]
            return None

        def do_checkout():
            nid = selected_node_id()
            chat = self.current_chat()
            if nid and chat:
                tree = ensure_chat_tree(chat)
                tree.checkout(nid)
                sync_chat_tree(chat, tree)
                if chat in self.chats:
                    self.save_history()
                self.display_chat()
                self.set_status("tree_switched_status")
                refresh_tree()

        def do_fork():
            nid = selected_node_id()
            if nid:
                self.fork_from_message(nid)
                refresh_tree()

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("tree_checkout_btn"), command=do_checkout, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 8))
        Button(btns, text=self.t("tree_fork_btn"), command=do_fork, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left")

        refresh_tree()
        win.listbox = lb
        win.nodes_map = nodes_map
        win.refresh_tree = refresh_tree
        win.do_checkout = do_checkout
        win.do_fork = do_fork
        return win

    def _refresh_image_preview_bar(self):
        c = self.colors
        for child in self.image_preview_bar.winfo_children():
            child.destroy()
        imgs = getattr(self, "pending_images", [])
        if not imgs:
            self.image_preview_bar.pack_forget()
            if hasattr(self, "attach_img_btn"):
                self.attach_img_btn.configure(bg=c["sidebar"], fg=c["muted"])
            return

        self.image_preview_bar.configure(bg=c["panel"], padx=10, pady=6)
        self.image_preview_bar.pack(fill="x", pady=(0, 6), before=self.input_row)
        if hasattr(self, "attach_img_btn"):
            self.attach_img_btn.configure(bg=c["panel"], fg=c["accent"])

        for im in imgs:
            kb = max(1, im.byte_size // 1024)
            tk.Label(
                self.image_preview_bar,
                text=f"🖼 {im.filename} ({kb} KB)",
                bg=c["panel"], fg=c["text"], font=("Segoe UI", 9, "bold"),
            ).pack(side="left", padx=(0, 8))
        Button(
            self.image_preview_bar,
            text=self.t("img_paste_btn"),
            command=self.paste_clipboard_image,
            bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 8, "bold"), padx=8, pady=2,
        ).pack(side="left", padx=(0, 6))
        Button(
            self.image_preview_bar,
            text=self.t("img_clear_btn"),
            command=self.clear_pending_images,
            bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 8, "bold"), padx=8, pady=2,
        ).pack(side="right")

    def attach_image_file(self, path, warn_ui=False):
        im = load_image_file(path)
        self.pending_images = [im]
        self._refresh_image_preview_bar()
        kb = max(1, im.byte_size // 1024)
        self.set_status("img_attached_status", name=im.filename, size_kb=kb)
        active_ws = self.workspace_manager.get_active_profile() if getattr(self, "workspace_manager", None) else None
        route = resolve_vision_model(active_ws.default_model if active_ws else "")
        if route.get("warning") and not route.get("ok") and warn_ui:
            messagebox.showwarning(self.t("img_vision_warning_title"), route["warning"], parent=self.root)
        elif route.get("warning"):
            self.status.configure(text="• " + route["warning"])
        return im

    def attach_image_dialog(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[("Image Files", "*.png;*.jpg;*.jpeg;*.webp"), ("All Files", "*.*")],
        )
        if not path:
            return None
        try:
            return self.attach_image_file(path, warn_ui=True)
        except Exception as exc:
            messagebox.showerror(self.t("img_error_title"), str(exc), parent=self.root)
            return None

    def paste_clipboard_image(self):
        try:
            im = load_clipboard_image()
            self.pending_images = [im]
            self._refresh_image_preview_bar()
            kb = max(1, im.byte_size // 1024)
            self.set_status("img_attached_status", name=im.filename, size_kb=kb)
            return im
        except Exception as exc:
            messagebox.showerror(self.t("img_error_title"), str(exc), parent=self.root)
            return None

    def clear_pending_images(self):
        self.pending_images = []
        self._refresh_image_preview_bar()
        self.set_status("img_cleared_status")

    def toggle_tools_enabled(self):
        self.tools_enabled = not getattr(self, "tools_enabled", False)
        if not self.tools_enabled and getattr(self, "tool_loop", None):
            self.tool_loop.allow_read_only_session = False
        c = self.colors
        if hasattr(self, "tools_btn"):
            self.tools_btn.configure(
                text=self.t("tools_btn_on" if self.tools_enabled else "tools_btn_off"),
                bg=c["accent2"] if self.tools_enabled else c["panel"],
                fg="white" if self.tools_enabled else c["text"],
            )
        return self.tools_enabled

    def show_tool_approval_modal(self, tool_name, args, is_read_only, on_done=None):
        """Display explicit Tool Approval Gate modal (Approve Once / Read-Only / Deny)."""
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("tool_approval_title"))
        win.configure(bg=c["panel"])
        win.geometry("460x220")
        win.transient(self.root)
        win.grab_set()

        access = "Read-Only" if is_read_only else "Code Execution"
        body = self.t("tool_approval_body", tool=tool_name, access=access, args=json.dumps(args or {}, ensure_ascii=False))
        tk.Label(win, text=self.t("tool_approval_title"), bg=c["panel"], fg=c["accent2"], font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Label(win, text=body, bg=c["panel"], fg=c["text"], font=("Consolas", 9), justify="left", wraplength=420).pack(anchor="w", padx=16, pady=(0, 14))

        decision = ["deny"]
        row = tk.Frame(win, bg=c["panel"])
        row.pack(fill="x", padx=16)

        def pick(val):
            decision[0] = val
            if win.winfo_exists():
                win.destroy()
            if on_done:
                on_done(val)

        Button(row, text=self.t("tool_approve_once_btn"), command=lambda: pick("allow_once"), bg=c["accent"], fg="white", relief="flat", padx=10, pady=5).pack(side="left", padx=(0, 6))
        if is_read_only:
            Button(row, text=self.t("tool_allow_ro_btn"), command=lambda: pick("allow_read_only"), bg=c["sidebar"], fg=c["text"], relief="flat", padx=10, pady=5).pack(side="left", padx=(0, 6))
        Button(row, text=self.t("tool_deny_btn"), command=lambda: pick("deny"), bg=c["danger"], fg=c["accent2"], relief="flat", padx=10, pady=5).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", lambda: pick("deny"))
        win.pick = pick
        win.decision_ref = decision
        return win

    def request_tool_approval(self, tool_name, args, is_read_only):
        """Thread-safe approval gate bridging worker thread to Tkinter main thread."""
        done = threading.Event()
        holder = ["deny"]

        def _open():
            self.show_tool_approval_modal(
                tool_name,
                args,
                is_read_only,
                on_done=lambda val: (holder.__setitem__(0, val), done.set()),
            )

        self.root.after(0, _open)
        done.wait()
        return holder[0]

    def open_memory_dialog(self):
        """Open Long-Term User Memory Inspector dialog (search, edit, pin, delete, pause)."""
        if getattr(self, "memory_win", None) and self.memory_win.winfo_exists():
            self.memory_win.lift()
            self.memory_win.focus_force()
            return self.memory_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("mem_title"))
        win.configure(bg=c["bg"])
        win.geometry("720x500")
        win.transient(self.root)
        self.memory_win = win

        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        enabled_var = tk.BooleanVar(value=self.memory_store.enabled)
        tk.Checkbutton(
            body,
            text=self.t("mem_toggle_label"),
            variable=enabled_var,
            bg=c["bg"], fg=c["text"], selectcolor=c["panel"],
            activebackground=c["bg"], activeforeground=c["accent"],
            command=lambda: self.memory_store.set_enabled(bool(enabled_var.get())),
        ).pack(anchor="w", pady=(0, 8))

        tk.Label(body, text=self.t("mem_search_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        search_entry = tk.Entry(body, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        search_entry.pack(fill="x", pady=(2, 8), ipady=4)

        lb = tk.Listbox(body, height=9, bg=c["panel"], fg=c["text"], relief="flat",
                        font=("Segoe UI", 9), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, pady=(0, 8))

        tk.Label(body, text=self.t("mem_cat_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        cat_entry = tk.Entry(body, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        cat_entry.pack(fill="x", pady=(2, 6), ipady=4)
        cat_entry.insert(0, "preference")

        tk.Label(body, text=self.t("mem_fact_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        fact_entry = tk.Entry(body, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        fact_entry.pack(fill="x", pady=(2, 10), ipady=4)

        mem_ids = []
        selected_id = [None]

        def refresh_list():
            lb.delete(0, "end")
            mem_ids.clear()
            items = self.memory_store.list_memories(query=search_entry.get().strip() or None)
            for item in items:
                pin = "📌 " if item.pinned else ""
                lb.insert("end", f"{pin}[{item.category}] {item.fact}")
                mem_ids.append(item.id)

        def on_select(_evt=None):
            sel = lb.curselection()
            if sel and sel[0] < len(mem_ids):
                m = self.memory_store.get_memory(mem_ids[sel[0]])
                if m:
                    selected_id[0] = m.id
                    cat_entry.delete(0, "end")
                    cat_entry.insert(0, m.category)
                    fact_entry.delete(0, "end")
                    fact_entry.insert(0, m.fact)

        lb.bind("<<ListboxSelect>>", on_select)
        search_entry.bind("<KeyRelease>", lambda _e: refresh_list())

        def do_save():
            fact = fact_entry.get().strip()
            cat = cat_entry.get().strip() or "general"
            try:
                if selected_id[0] and self.memory_store.get_memory(selected_id[0]):
                    entry = self.memory_store.update_memory(selected_id[0], fact=fact, category=cat)
                else:
                    entry = self.memory_store.remember(fact, category=cat)
                selected_id[0] = None
                fact_entry.delete(0, "end")
                refresh_list()
                return entry
            except Exception as exc:
                messagebox.showerror(self.t("mem_error_title"), str(exc), parent=win)
                return None

        def do_pin():
            sel = lb.curselection()
            mid = mem_ids[sel[0]] if (sel and sel[0] < len(mem_ids)) else selected_id[0]
            if mid:
                self.memory_store.toggle_pin(mid)
                refresh_list()

        def do_forget():
            sel = lb.curselection()
            mid = mem_ids[sel[0]] if (sel and sel[0] < len(mem_ids)) else selected_id[0]
            if mid:
                self.memory_store.forget(mid)
                selected_id[0] = None
                fact_entry.delete(0, "end")
                refresh_list()

        def do_clear():
            self.memory_store.clear()
            selected_id[0] = None
            fact_entry.delete(0, "end")
            refresh_list()

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("mem_add_btn"), command=do_save, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("mem_pin_btn"), command=do_pin, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("mem_delete_btn"), command=do_forget, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("mem_clear_btn"), command=do_clear, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="right")

        refresh_list()
        win.enabled_var = enabled_var
        win.search_entry = search_entry
        win.listbox = lb
        win.mem_ids = mem_ids
        win.cat_entry = cat_entry
        win.fact_entry = fact_entry
        win.refresh_list = refresh_list
        win.do_save = do_save
        win.do_pin = do_pin
        win.do_forget = do_forget
        win.do_clear = do_clear
        return win

    def poll_clipboard(self):
        try:
            current = self.root.clipboard_get()
            if isinstance(current, str) and current.strip() and current != self._last_clip_seen:
                self._last_clip_seen = current
                self.clipboard_history.add(current, source="system")
        except Exception:
            pass
        try:
            self.root.after(1500, self.poll_clipboard)
        except Exception:
            pass

    def open_clipboard_dialog(self):
        """Open Smart Clipboard History & Quick-Paste dialog."""
        if getattr(self, "clip_win", None) and self.clip_win.winfo_exists():
            self.clip_win.lift()
            self.clip_win.focus_force()
            return self.clip_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("clip_title"))
        win.configure(bg=c["bg"])
        win.geometry("680x460")
        win.transient(self.root)
        self.clip_win = win

        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        tk.Label(body, text=self.t("clip_search_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        srow = tk.Frame(body, bg=c["bg"])
        srow.pack(fill="x", pady=(2, 8))
        search_entry = tk.Entry(srow, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        regex_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            srow, text=self.t("clip_regex_label"), variable=regex_var,
            bg=c["bg"], fg=c["text"], selectcolor=c["panel"],
            activebackground=c["bg"], command=lambda: refresh_list(),
        ).pack(side="right")

        lb = tk.Listbox(body, bg=c["panel"], fg=c["text"], relief="flat",
                        font=("Consolas", 9), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, pady=(0, 10))

        item_ids = []

        def refresh_list():
            lb.delete(0, "end")
            item_ids.clear()
            try:
                items = self.clipboard_history.list_items(
                    query=search_entry.get().strip() or None,
                    use_regex=bool(regex_var.get()),
                )
            except ValueError:
                items = []
            for it in items:
                pin = "📌 " if it.pinned else ""
                prev = it.text.replace("\n", " ")[:85]
                lb.insert("end", f"{pin}{prev}")
                item_ids.append(it.id)

        search_entry.bind("<KeyRelease>", lambda _e: refresh_list())

        def selected_id():
            sel = lb.curselection()
            if sel and sel[0] < len(item_ids):
                return item_ids[sel[0]]
            return item_ids[0] if len(item_ids) == 1 else None

        def do_insert():
            cid = selected_id()
            item = self.clipboard_history.get_item(cid) if cid else None
            if not item:
                return None
            current = self.input_box.get("1.0", "end-1c")
            prefix = " " if current and not current.endswith((" ", "\n")) else ""
            self.input_box.insert(tk.INSERT, prefix + item.text)
            self.input_box.focus_set()
            if win.winfo_exists():
                win.destroy()
            return item.text

        def do_pin():
            cid = selected_id()
            if cid:
                self.clipboard_history.toggle_pin(cid)
                refresh_list()

        def do_delete():
            cid = selected_id()
            if cid:
                self.clipboard_history.delete(cid)
                refresh_list()

        def do_capture():
            try:
                txt = self.root.clipboard_get()
            except Exception:
                txt = ""
            if txt and txt.strip():
                self.clipboard_history.add(txt, source="capture")
                refresh_list()

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("clip_insert_btn"), command=do_insert, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_pin_btn"), command=do_pin, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_capture_btn"), command=do_capture, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_delete_btn"), command=do_delete, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="right")

        refresh_list()
        win.search_entry = search_entry
        win.regex_var = regex_var
        win.listbox = lb
        win.item_ids = item_ids
        win.refresh_list = refresh_list
        win.do_insert = do_insert
        win.do_pin = do_pin
        win.do_delete = do_delete
        win.do_capture = do_capture
        return win

    def attach_doc_button_text(self):
        base = self.t("doc_attach_btn")
        doc = getattr(self, "attached_doc", None)
        if doc:
            return f"{base} ({len(doc.chunks)})"
        return base

    def _refresh_attach_doc_button(self):
        c = self.colors
        doc = getattr(self, "attached_doc", None)
        if hasattr(self, "attach_doc_btn"):
            self.attach_doc_btn.configure(
                text=self.attach_doc_button_text(),
                bg=c["panel"] if doc else c["sidebar"],
                fg=c["accent"] if doc else c["muted"],
            )

    def open_attach_doc_dialog(self):
        """Open dialog to attach a local HTML file or documentation URL for citation grounding."""
        if getattr(self, "doc_win", None) and self.doc_win.winfo_exists():
            self.doc_win.lift()
            self.doc_win.focus_force()
            return self.doc_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("doc_dialog_title"))
        win.configure(bg=c["bg"])
        win.geometry("520x210")
        win.transient(self.root)
        self.doc_win = win

        body = tk.Frame(win, bg=c["bg"], padx=16, pady=14)
        body.pack(fill="both", expand=True)

        tk.Label(body, text=self.t("doc_prompt_label"), bg=c["bg"], fg=c["text"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w")

        row = tk.Frame(body, bg=c["bg"], pady=8)
        row.pack(fill="x")
        entry = tk.Entry(row, bg=c["entry"], fg=c["text"], insertbackground=c["text"],
                         relief="flat", font=("Segoe UI", 10))
        entry.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        if getattr(self, "attached_doc", None):
            entry.insert(0, self.attached_doc.source)

        def browse_file():
            path = filedialog.askopenfilename(
                parent=win,
                filetypes=[("HTML Files", "*.html;*.htm"), ("All Files", "*.*")],
            )
            if path:
                entry.delete(0, "end")
                entry.insert(0, path)

        Button(row, text=self.t("doc_browse_btn"), command=browse_file,
               bg=c["sidebar"], fg=c["text"], relief="flat",
               font=("Segoe UI", 9, "bold"), padx=10, pady=6).pack(side="right")

        status_text = (
            self.t("doc_attached_status", title=self.attached_doc.title, count=len(self.attached_doc.chunks))
            if getattr(self, "attached_doc", None)
            else self.t("doc_cleared_status")
        )
        status_lbl = tk.Label(body, text=status_text, bg=c["bg"], fg=c["muted"],
                              font=("Segoe UI", 9), anchor="w")
        status_lbl.pack(fill="x", pady=(0, 10))

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill="x")

        def do_load():
            target = entry.get().strip()
            if not target:
                return None
            try:
                doc = read_document(target)
            except Exception as exc:
                messagebox.showerror(self.t("doc_error_title"), str(exc), parent=win)
                return None
            self.attached_doc = doc
            self._refresh_attach_doc_button()
            self.set_status("doc_attached_status", title=doc.title, count=len(doc.chunks))
            status_lbl.configure(text=self.t("doc_attached_status", title=doc.title, count=len(doc.chunks)))
            if win.winfo_exists():
                win.destroy()
            return doc

        def do_clear():
            self.attached_doc = None
            self._refresh_attach_doc_button()
            self.set_status("doc_cleared_status")
            entry.delete(0, "end")
            status_lbl.configure(text=self.t("doc_cleared_status"))

        Button(btns, text=self.t("doc_load_btn"), command=do_load,
               bg=c["accent"], fg="white", relief="flat",
               font=("Segoe UI", 10, "bold"), padx=14, pady=6).pack(side="left", padx=(0, 8))
        Button(btns, text=self.t("doc_clear_btn"), command=do_clear,
               bg=c["sidebar"], fg=c["text"], relief="flat",
               font=("Segoe UI", 10), padx=12, pady=6).pack(side="left")

        win.path_entry = entry
        win.do_load = do_load
        win.do_clear = do_clear
        return win

    def poll_clipboard(self):
        try:
            current = self.root.clipboard_get()
            if isinstance(current, str) and current.strip() and current != self._last_clip_seen:
                self._last_clip_seen = current
                self.clipboard_history.add(current, source="system")
        except Exception:
            pass
        try:
            self.root.after(1500, self.poll_clipboard)
        except Exception:
            pass

    def open_clipboard_dialog(self):
        """Open Smart Clipboard History & Quick-Paste dialog."""
        if getattr(self, "clip_win", None) and self.clip_win.winfo_exists():
            self.clip_win.lift()
            self.clip_win.focus_force()
            return self.clip_win

        c = self.colors
        win = tk.Toplevel(self.root)
        win.title(self.t("clip_title"))
        win.configure(bg=c["bg"])
        win.geometry("680x460")
        win.transient(self.root)
        self.clip_win = win

        body = tk.Frame(win, bg=c["bg"], padx=14, pady=12)
        body.pack(fill="both", expand=True)

        tk.Label(body, text=self.t("clip_search_label"), bg=c["bg"], fg=c["muted"], font=("Segoe UI", 9, "bold")).pack(anchor="w")
        srow = tk.Frame(body, bg=c["bg"])
        srow.pack(fill="x", pady=(2, 8))
        search_entry = tk.Entry(srow, bg=c["entry"], fg=c["text"], insertbackground=c["text"], relief="flat", font=("Segoe UI", 10))
        search_entry.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 8))
        regex_var = tk.BooleanVar(value=False)
        tk.Checkbutton(
            srow, text=self.t("clip_regex_label"), variable=regex_var,
            bg=c["bg"], fg=c["text"], selectcolor=c["panel"],
            activebackground=c["bg"], command=lambda: refresh_list(),
        ).pack(side="right")

        lb = tk.Listbox(body, bg=c["panel"], fg=c["text"], relief="flat",
                        font=("Consolas", 9), selectbackground=c["accent"], selectforeground="white")
        lb.pack(fill="both", expand=True, pady=(0, 10))

        item_ids = []

        def refresh_list():
            lb.delete(0, "end")
            item_ids.clear()
            try:
                items = self.clipboard_history.list_items(
                    query=search_entry.get().strip() or None,
                    use_regex=bool(regex_var.get()),
                )
            except ValueError:
                items = []
            for it in items:
                pin = "📌 " if it.pinned else ""
                prev = it.text.replace("\n", " ")[:85]
                lb.insert("end", f"{pin}{prev}")
                item_ids.append(it.id)

        search_entry.bind("<KeyRelease>", lambda _e: refresh_list())

        def selected_id():
            sel = lb.curselection()
            if sel and sel[0] < len(item_ids):
                return item_ids[sel[0]]
            return item_ids[0] if len(item_ids) == 1 else None

        def do_insert():
            cid = selected_id()
            item = self.clipboard_history.get_item(cid) if cid else None
            if not item:
                return None
            current = self.input_box.get("1.0", "end-1c")
            prefix = " " if current and not current.endswith((" ", "\n")) else ""
            self.input_box.insert(tk.INSERT, prefix + item.text)
            self.input_box.focus_set()
            if win.winfo_exists():
                win.destroy()
            return item.text

        def do_pin():
            cid = selected_id()
            if cid:
                self.clipboard_history.toggle_pin(cid)
                refresh_list()

        def do_delete():
            cid = selected_id()
            if cid:
                self.clipboard_history.delete(cid)
                refresh_list()

        def do_capture():
            try:
                txt = self.root.clipboard_get()
            except Exception:
                txt = ""
            if txt and txt.strip():
                self.clipboard_history.add(txt, source="capture")
                refresh_list()

        btns = tk.Frame(body, bg=c["bg"])
        btns.pack(fill="x")
        Button(btns, text=self.t("clip_insert_btn"), command=do_insert, bg=c["accent"], fg="white", relief="flat", font=("Segoe UI", 9, "bold"), padx=12, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_pin_btn"), command=do_pin, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_capture_btn"), command=do_capture, bg=c["sidebar"], fg=c["text"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="left", padx=(0, 6))
        Button(btns, text=self.t("clip_delete_btn"), command=do_delete, bg=c["sidebar"], fg=c["danger"], relief="flat", font=("Segoe UI", 9), padx=10, pady=6).pack(side="right")

        refresh_list()
        win.search_entry = search_entry
        win.regex_var = regex_var
        win.listbox = lb
        win.item_ids = item_ids
        win.refresh_list = refresh_list
        win.do_insert = do_insert
        win.do_pin = do_pin
        win.do_delete = do_delete
        win.do_capture = do_capture
        return win

    def clear_chat(self):
        chat = self.current_chat()
        if not chat or not chat.get("messages"):
            return  # Nothing saved to clear; leave the empty draft alone.
        if not self.confirm(self.t("clear_dialog_title"), self.t("clear_dialog_message")):
            return
        if getattr(self, "is_streaming", False) and getattr(self, "current_stream_chat_id", None) == chat.get("id"):
            self.stop_generating()
        self.tts.stop()
        self.attachments = []
        self.render_attachment_chips()
        self.chats = [saved for saved in self.chats if saved.get("id") != chat.get("id")]
        self.make_draft()
        self.save_history()
        self.refresh_history_list()
        self.display_chat()

    # ---------- Messages ----------
    def clear_messages(self):
        self.bubbles = []
        while self.messages_layout.count() > 1:  # keep the stretch at the end
            widget = self.messages_layout.takeAt(0).widget()
            if widget is not None:
                widget.deleteLater()

    def display_chat(self):
        self.read_buttons = []
        self._bubble_photos = []
        self.bubble_items.clear()
        for child in self.messages_frame.winfo_children():
            child.destroy()
        self.clear_messages()
        self.refresh_history_list()
        chat = self.current_chat()
        if not chat:
            self.show_welcome()
            self.root.after(50, lambda: self.canvas.yview_moveto(1.0))
            return
        tree = ensure_chat_tree(chat)
        nodes = tree.active_path_nodes()
        if not nodes:
            self.show_welcome()
        else:
            for node in nodes:
                self.add_bubble(
                    node.role,
                    node.content,
                    timestamp=node.timestamp,
                    node_id=node.id,
                    sibling_info=tree.sibling_info(node.id),
                    images=node.images,
                    trace=node.trace,
                )
        self.root.after(50, lambda: self.canvas.yview_moveto(1.0))
        if hasattr(self, "persona_combo"):
            persona_id = (chat.get("persona") if chat else None) or "default"
            idx = self.persona_combo.findData(persona_id)
            if idx >= 0:
                self.persona_combo.blockSignals(True)
                self.persona_combo.setCurrentIndex(idx)
                self.persona_combo.blockSignals(False)
        tree = self.get_chat_tree(chat)
        nodes = tree.get_active_path()
        if not nodes:
            self.show_welcome()
        for idx, node in enumerate(nodes):
            siblings_info = tree.get_siblings(node.id)
            metrics = getattr(node, "metrics", None)
            self.add_bubble(node.role, node.content, timestamp=node.timestamp,
                            metrics=metrics, node_id=node.id, siblings_info=siblings_info,
                            message_index=idx)
        self.scroll_to_bottom()

    def get_chat_tree(self, chat):
        if not chat:
            return ConversationTree()
        messages = chat.get("messages", [])
        if "tree" not in chat or not isinstance(chat["tree"], dict):
            tree = ConversationTree.from_linear_messages(messages)
            chat["tree"] = tree.to_dict()
            return tree

        tree = ConversationTree.from_dict(chat["tree"])
        active_msgs = tree.get_active_messages()
        # If messages array was directly mutated (e.g. in test fixtures or scripts), resync tree
        if len(messages) != len(active_msgs) or any(
            m.get("content") != am.get("content") or m.get("role") != am.get("role")
            for m, am in zip(messages, active_msgs)
        ):
            tree = ConversationTree.from_linear_messages(messages)
            chat["tree"] = tree.to_dict()

        return tree

    def show_welcome(self):
        # Welcome splash shown on launch and for each empty New Chat.
        welcome = QWidget()
        layout = QVBoxLayout(welcome)
        layout.setContentsMargins(0, 24, 0, 0)
        layout.setSpacing(6)
        pixmap = QPixmap(os.path.join(HERE, "jugnu_bot.png"))
        if pixmap.isNull():
            # Friendly fallback if the companion image hasn't been copied beside the script.
            image = QLabel("🤖", objectName="welcomeEmoji")
        else:
            image = QLabel()
            image.setPixmap(pixmap.scaled(360, 260, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        for widget in (image, QLabel(self.t("welcome_title"), objectName="welcomeTitle"),
                       QLabel("Just an Unusually Genius Neural Utility", objectName="welcomeTagline"),
                       QLabel(self.t("welcome_prompt"), objectName="welcomePrompt")):
            layout.addWidget(widget, 0, Qt.AlignHCenter)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, welcome)

    def add_bubble(self, role, text, timestamp=None, metrics=None, node_id=None, siblings_info=(0, 1, []), message_index=None):
        if not self.bubbles and self.messages_layout.count() > 1:
            self.clear_messages()  # the first message replaces the welcome splash
        if message_index is None:
            message_index = len(self.bubbles)
        bubble = Bubble(self, role, text, timestamp, metrics=metrics, node_id=node_id, siblings_info=siblings_info, message_index=message_index)
        bubble.fit(max_bubble_width(self.scroll.viewport().width()))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        holder = QWidget()
        holder.setLayout(row)
        if role == "user":
            row.addStretch(1)
            row.addWidget(bubble)
        else:
            row.addWidget(bubble)
            row.addStretch(1)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, holder)
        self.bubbles.append(bubble)
        return bubble

    def fit_bubbles(self):
        width = max_bubble_width(self.scroll.viewport().width())
        for bubble in self.bubbles:
            bubble.fit(width)

    # ---------- Sending ----------
    def start_task(self, work, slot):
        """Run `work()` on a QThread; `slot(result)` then runs on the GUI thread."""
        self.tasks = [task for task in self.tasks if task.isRunning()]
        task = Task(work)
        task.done.connect(slot)
        self.tasks.append(task)
        task.start()

    def wait_for_tasks(self, msecs):
        """Wait up to `msecs` for running requests. True when none is left."""
        return all(task.wait(msecs) for task in self.tasks)

    def warm_up(self):
        if self.closed:
            return  # the window was closed before the delayed warm-up started
        self.start_task(core.warm_up, self.on_warmed)

    def on_warmed(self, ok):
        self.set_status("status_ready" if ok else "status_offline")

    # ---------- Attachments ----------
    def pick_attachments(self):
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            self.t("attach_dialog_title"),
            "",
            "All Files (*);;Text/Code Files (*.py *.js *.ts *.txt *.md *.json *.html *.css)",
        )
        if not file_paths:
            return
        for file_path in file_paths:
            try:
                if any(os.path.abspath(a.path) == os.path.abspath(file_path) for a in self.attachments):
                    continue
                doc = ingest_file(file_path)
                self.attachments.append(doc)
            except AttachmentError as err:
                QMessageBox.warning(self, self.t("attach_error_title"), str(err))
        self.render_attachment_chips()

    def pick_image_attachments(self):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
            if getattr(self, "clipboard_history", None):
                self._last_clip_seen = text
                self.clipboard_history.add(text, source="copy")
            success_fg = "#10B981" if self.dark_mode else "#059669"
            button.configure(text="✓ Copied!", fg=success_fg)
            def revert():
                try:
                    button.configure(text="⧉ Copy", fg=self.colors["muted"], bg=button.master["bg"])
                except tk.TclError:
                    pass
            self.root.after(1500, revert)
        except Exception:
            pass

    # ---------- Markdown in assistant bubbles ----------
    def markdown_fonts(self):
        """Fonts for the Markdown styles. Built once and kept, because Tk drops unreferenced fonts."""
        fonts = getattr(self, "_markdown_fonts", None)
        if fonts is None:
            family, size = self.bubble_font.cget("family"), self.bubble_font.cget("size")
            installed = set(tkfont.families(self.root))
            mono = next((name for name in ("Consolas", "Cascadia Mono", "Menlo", "DejaVu Sans Mono",
                                           "Courier New") if name in installed),
                        tkfont.nametofont("TkFixedFont", root=self.root).actual("family"))

            def make(**options):
                return tkfont.Font(root=self.root, **options)

            fonts = self._markdown_fonts = {
                "bold": make(family=family, size=size, weight="bold"),
                "italic": make(family=family, size=size, slant="italic"),
                "bolditalic": make(family=family, size=size, weight="bold", slant="italic"),
                "h1": make(family=family, size=size + 4, weight="bold"),
                "h2": make(family=family, size=size + 2, weight="bold"),
                "h3": make(family=family, size=size + 1, weight="bold"),
                "mono": make(family=mono, size=size),
                "codehead": make(family=family, size=size - 1, weight="bold"),
            }
        return fonts

    def configure_markdown_tags(self, txt):
        """Give a bubble's tk.Text the look of each Markdown style, in the current theme."""
        c, f = self.colors, self.markdown_fonts()
        # Tags created later win over earlier ones, so inline code and code blocks come last.
        txt.tag_configure("bold", font=f["bold"])
        txt.tag_configure("italic", font=f["italic"])
        txt.tag_configure("bolditalic", font=f["bolditalic"])
        txt.tag_configure("strike", overstrike=True)
        txt.tag_configure("h1", font=f["h1"], foreground=c["accent"], spacing1=4, spacing3=2)
        txt.tag_configure("h2", font=f["h2"], foreground=c["accent"], spacing1=4, spacing3=2)
        txt.tag_configure("h3", font=f["h3"], foreground=c["accent"], spacing1=2, spacing3=1)
        txt.tag_configure("quote", foreground=c["muted"], lmargin1=4, lmargin2=16)
        for level in range(5):
            indent = 4 + level * 18
            txt.tag_configure("li%d" % level, lmargin1=indent, lmargin2=indent + 14)
        txt.tag_configure("rule", foreground=c["border"])
        txt.tag_configure("link", foreground=c["accent"], underline=True)
        txt.tag_configure("linkurl", foreground=c["muted"])
        txt.tag_configure("icode", font=f["mono"], background=c["inline_code"])
        txt.tag_configure("codehead", background=c["code"], foreground=c["muted"], font=f["codehead"],
                          lmargin1=10, lmargin2=10, spacing1=2)
        txt.tag_configure("code", background=c["code"], foreground=c["text"], font=f["mono"],
                          lmargin1=10, lmargin2=10, rmargin=10, wrap="char")

    def make_code_copy_button(self, txt, code):
        """The Copy button shown at the top of a code block; it copies exactly that code."""
        c = self.colors
        button = tk.Button(txt, text=self.t("code_copy_btn"), font=("Segoe UI", 8, "bold"),
                           relief="flat", bd=0, highlightthickness=0, bg=c["code"], fg=c["muted"],
                           activebackground=c["border"], activeforeground=c["accent"],
                           cursor="hand2", padx=6, pady=1)
        button.configure(command=lambda: self.copy_code(code, button))
        button.bind("<Enter>", lambda _e: button.configure(fg=c["accent"]))
        button.bind("<Leave>", lambda _e: button.configure(fg=c["muted"]))
        return button

    def copy_code(self, code, button):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(code)
            self.root.update()
            if getattr(self, "clipboard_history", None):
                self._last_clip_seen = code
                self.clipboard_history.add(code, source="code_copy")
            button.configure(text=self.t("code_copied_btn"),
                             fg="#10B981" if self.dark_mode else "#059669")
            from multimodal import validate_image_path, process_and_encode_image
        except ImportError:
            return
        file_paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Attach Images",
            "",
            "Images (*.png *.jpg *.jpeg *.webp);;All Files (*)",
        )
        if not file_paths:
            return
        for path in file_paths:
            if not validate_image_path(path):
                continue
            try:
                b64, (w, h) = process_and_encode_image(path)
                name = os.path.basename(path)
                if not hasattr(self, "attached_images"):
                    self.attached_images = []
                self.attached_images.append({
                    "name": name,
                    "path": path,
                    "base64": b64,
                    "width": w,
                    "height": h,
                })
            except Exception as e:
                QMessageBox.warning(self, "Image Error", f"Could not process image: {e}")
        self.render_attachment_chips()

    def remove_image_attachment(self, index):
        if hasattr(self, "attached_images") and 0 <= index < len(self.attached_images):
            del self.attached_images[index]
        self.render_attachment_chips()

    def remove_attachment(self, index):
        if 0 <= index < len(self.attachments):
            del self.attachments[index]
        self.render_attachment_chips()

    def render_attachment_chips(self):
        while self.attachments_layout.count():
            item = self.attachments_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        has_docs = bool(getattr(self, "attachments", None))
        has_imgs = bool(getattr(self, "attached_images", None))

        if not has_docs and not has_imgs:
            self.attachments_container.setVisible(False)
            return

        self.attachments_container.setVisible(True)
        if has_docs:
            for idx, doc in enumerate(self.attachments):
                chip = QFrame()
                chip.setObjectName("attachmentChip")
                chip_layout = QHBoxLayout(chip)
                chip_layout.setContentsMargins(8, 4, 8, 4)
                chip_layout.setSpacing(6)

                trunc_tag = " (truncated)" if doc.is_truncated else ""
                label = QLabel(f"📄 {doc.filename} ({doc.formatted_size}){trunc_tag}")
                chip_layout.addWidget(label)

                del_btn = QPushButton("✕")
                del_btn.setFixedSize(18, 18)
                del_btn.setCursor(Qt.PointingHandCursor)
                del_btn.setToolTip("Remove attachment")
                del_btn.clicked.connect(lambda checked=False, i=idx: self.remove_attachment(i))
                chip_layout.addWidget(del_btn)

                self.attachments_layout.addWidget(chip)

        if has_imgs:
            for idx, img in enumerate(self.attached_images):
                chip = QFrame()
                chip.setObjectName("attachmentChip")
                chip_layout = QHBoxLayout(chip)
                chip_layout.setContentsMargins(8, 4, 8, 4)
                chip_layout.setSpacing(6)

                label = QLabel(f"📷 {img['name']} ({img.get('width', 0)}x{img.get('height', 0)})")
                chip_layout.addWidget(label)

                del_btn = QPushButton("✕")
                del_btn.setFixedSize(18, 18)
                del_btn.setCursor(Qt.PointingHandCursor)
                del_btn.setToolTip("Remove image")
                del_btn.clicked.connect(lambda checked=False, i=idx: self.remove_image_attachment(i))
                chip_layout.addWidget(del_btn)

                self.attachments_layout.addWidget(chip)

        self.attachments_layout.addStretch(1)

    def send_message(self):
        if self.busy:
            return
        user_text = self.input_box.toPlainText().strip()
        has_attachments = bool(getattr(self, "attachments", None))
        has_images = bool(getattr(self, "attached_images", None))
        if not user_text and not has_attachments and not has_images:
            return
        self.tts.stop()  # A new message interrupts any reply still being read aloud.
        chat = self.current_chat()
        if not chat:
            self.make_draft()
            chat = self.current_chat()
        if self.draft_chat and chat.get("id") == self.draft_chat.get("id"):
            self.chats.append(self.draft_chat)
            self.draft_chat = None
        if chat.get("title") == core.NEW_CHAT_TITLE:
            if core.local_answer(user_text, self.language) is not None:
                chat["title"] = user_text[:core.MAX_LIST_TITLE]
            elif user_text:
                chat["title"] = generate_heuristic_title(user_text)
            elif has_attachments:
                chat["title"] = f"Attachment: {self.attachments[0].filename}"[:core.MAX_LIST_TITLE]
            elif has_images:
                chat["title"] = f"Image: {self.attached_images[0]['name']}"[:core.MAX_LIST_TITLE]
            else:
                chat["title"] = "Chat"[:core.MAX_LIST_TITLE]
        time_now = core.message_time_text()

        prompt_with_attachments = (
            assemble_prompt_with_attachments(user_text, self.attachments)
            if has_attachments
            else user_text
        )
        self.attachments = []
        user_msg = {"role": "user", "content": prompt_with_attachments, "time": time_now}
        if has_images:
            user_msg["images"] = [img["base64"] for img in self.attached_images]
            self.attached_images = []
        self.render_attachment_chips()

        tree = self.get_chat_tree(chat)
        active_path = tree.get_active_path()
        parent_id = active_path[-1].id if active_path else None
        user_node = tree.add_node("user", prompt_with_attachments, parent_id=parent_id, timestamp=time_now)
        chat["tree"] = tree.to_dict()
        chat["messages"] = tree.get_active_messages()
        self.input_box.clear()
        siblings_info = tree.get_siblings(user_node.id)
        self.add_bubble("user", prompt_with_attachments, timestamp=time_now, node_id=user_node.id, siblings_info=siblings_info)
        self.scroll_to_bottom()
        self.refresh_history_list()
        self.save_history()
        self.busy = True
        self.send_btn.setEnabled(False)
        self.set_status("status_thinking")

        # Clock/date and arithmetic questions are answered locally—no model call required.
        if not has_attachments:
            answer = core.local_answer(user_text, self.language)
            if answer is not None:
                self.finish_answer(chat["id"], answer, False, None, user_node.id)
                return

        # Local offline extensions and custom slash commands (e.g. /todo, /scratch, /digest)
        if hasattr(self, "extension_manager") and self.extension_manager.is_slash_command(user_text):
            ext_reply = self.extension_manager.handle_command(
                user_text,
                context={
                    "chat_id": chat["id"],
                    "title": chat.get("title", ""),
                    "messages": chat.get("messages", []),
                },
            )
            if ext_reply is not None:
                self.finish_answer(chat["id"], ext_reply, False)
                return

        # RAG Context Grounding: retrieve relevant chunks from local knowledge base
        if getattr(self, "rag_enabled", True) and hasattr(self, "kb") and self.kb.chunks:
            rag_context, sources = self.kb.assemble_grounded_context(user_text, top_k=3)
            if rag_context:
                chat["messages"][-1]["rag_sources"] = sources
                chat["messages"][-1]["grounded_context"] = rag_context
        self.ask_ollama(chat["id"])

    def create_streaming_bubble(self, chat_id, timestamp=None):
        if getattr(self, "current_id", None) != chat_id:
            self.streaming_bubble_info = None
            return None

    def _legacy_tk_add_bubble(self, role, text, timestamp=None, node_id=None, sibling_info=(1, 1), images=None, trace=None):
        c = self.colors
        is_user = role == "user"
        c = getattr(self, "colors", LIGHT)
        row = tk.Frame(self.messages_frame, bg=c["bg"])
        row.pack(fill="x", pady=7, padx=8)
        bubble = tk.Frame(row, bg=c["assistant"])
        bubble.pack(side="left", padx=(0, 40))
        header = tk.Frame(bubble, bg=bubble["bg"])
        header.pack(fill="x", padx=12, pady=(8, 2))

        name_lbl = tk.Label(header, text="🤖 JUGNU", bg=bubble["bg"], fg=c["accent"],
                            font=("Segoe UI", 9, "bold"), anchor="w")
        name_lbl.pack(side="left")

        time_lbl = None
        if timestamp:
            time_lbl = tk.Label(header, text=timestamp, bg=bubble["bg"], fg=c["muted"],
                                font=("Segoe UI", 8), anchor="w")
            time_lbl.pack(side="left", padx=(8, 0))

        read_btn = None
        if hasattr(self, "tts"):
            read_btn = tk.Button(header, text="🔊", command=lambda: None,
                                 relief="flat", bd=0, font=("Segoe UI Emoji", 10), cursor="hand2",
                                 bg=bubble["bg"], fg=c["accent"], activebackground=bubble["bg"],
                                 activeforeground=c["accent2"], disabledforeground=c["muted"],
                                 state="disabled")
            read_btn.pack(side="right", padx=(4, 0))
            if hasattr(self, "read_buttons"):
                self.read_buttons.append(read_btn)

        copy_btn = tk.Button(header, text="⧉ Copy", font=("Segoe UI", 8, "bold"),
                             relief="flat", bd=0, highlightthickness=0,
                             bg=bubble["bg"], fg=c["muted"],
                             highlightbackground=bubble["bg"],
                             activebackground=c["border"], activeforeground=c["accent"],
                             cursor="hand2", padx=6, pady=1, state="disabled")
        copy_btn.pack(side="right", padx=(8, 0))

        if not is_user:
            pin_btn = Button(header, text=self.t("snippet_pin_bubble_btn"), font=("Segoe UI", 8, "bold"),
                             relief="flat", bd=0, highlightthickness=0,
                             bg=bubble["bg"], fg=c["muted"],
                             activebackground=c["border"], activeforeground=c["accent"],
                             cursor="hand2", padx=6, pady=1)
            pin_btn.pack(side="right", padx=(4, 0))
            pin_btn.configure(command=lambda t=text, b=pin_btn: self.pin_message_snippet(t, b))
            bubble.pin_btn = pin_btn
            diff_bubble_btn = Button(header, text=self.t("diff_bubble_btn"), font=("Segoe UI", 8, "bold"),
                                     relief="flat", bd=0, highlightthickness=0,
                                     bg=bubble["bg"], fg=c["muted"],
                                     activebackground=c["border"], activeforeground=c["accent"],
                                     cursor="hand2", padx=6, pady=1)
            diff_bubble_btn.pack(side="right", padx=(4, 0))
            diff_bubble_btn.configure(command=lambda t=text: self.open_diff_viewer_dialog(suggested_text=t))
            bubble.diff_btn = diff_bubble_btn

        if node_id:
            fork_btn = Button(header, text=self.t("tree_fork_btn"), font=("Segoe UI", 8, "bold"),
                              relief="flat", bd=0, highlightthickness=0,
                              bg=bubble["bg"], fg=c["muted"],
                              activebackground=c["border"], activeforeground=c["accent"],
                              cursor="hand2", padx=5, pady=1,
                              command=lambda nid=node_id: self.fork_from_message(nid))
            fork_btn.pack(side="right", padx=(4, 0))
            bubble.fork_btn = fork_btn
            if is_user:
                edit_btn = Button(header, text=self.t("tree_edit_fork_btn"), font=("Segoe UI", 8, "bold"),
                                  relief="flat", bd=0, highlightthickness=0,
                                  bg=bubble["bg"], fg=c["muted"],
                                  activebackground=c["border"], activeforeground=c["accent"],
                                  cursor="hand2", padx=5, pady=1,
                                  command=lambda nid=node_id: self.edit_and_fork_message(nid))
                edit_btn.pack(side="right", padx=(4, 0))
                bubble.edit_fork_btn = edit_btn
            pos, total = sibling_info
            if total > 1:
                next_btn = Button(header, text="▶", font=("Segoe UI", 8, "bold"), relief="flat", bd=0,
                                  bg=bubble["bg"], fg=c["accent"], cursor="hand2", padx=3, pady=1,
                                  command=lambda nid=node_id: self.switch_message_branch(nid, 1))
                next_btn.pack(side="right")
                sib_lbl = tk.Label(header, text=f"{pos}/{total}", bg=bubble["bg"], fg=c["muted"], font=("Segoe UI", 8, "bold"))
                sib_lbl.pack(side="right", padx=2)
                prev_btn = Button(header, text="◀", font=("Segoe UI", 8, "bold"), relief="flat", bd=0,
                                  bg=bubble["bg"], fg=c["accent"], cursor="hand2", padx=3, pady=1,
                                  command=lambda nid=node_id: self.switch_message_branch(nid, -1))
                prev_btn.pack(side="right")
                bubble.branch_controls = (prev_btn, sib_lbl, next_btn)

        hover_bg = c["border"]

        def on_btn_enter(_event):
            try:
                if "Copied" not in copy_btn.cget("text"):
                    copy_btn.configure(fg=c["accent"], bg=hover_bg)
            except tk.TclError:
                pass

        def on_btn_leave(_event):
            try:
                if "Copied" not in copy_btn.cget("text"):
                    copy_btn.configure(fg=c["muted"], bg=bubble["bg"])
                else:
                    copy_btn.configure(bg=bubble["bg"])
            except tk.TclError:
                pass

        copy_btn.bind("<Enter>", on_btn_enter)
        copy_btn.bind("<Leave>", on_btn_leave)

        canvas_w = self.current_canvas_width()
        if images:
            for b64_img in images:
                try:
                    photo = tk.PhotoImage(data=b64_img)
                    if photo.width() > 220 or photo.height() > 160:
                        factor = max(1, int(max(photo.width() / 220, photo.height() / 160)))
                        photo = photo.subsample(factor, factor)
                    self._bubble_photos.append(photo)
                    tk.Label(bubble, image=photo, bg=bubble["bg"]).pack(anchor="w", padx=12, pady=(2, 4))
                except tk.TclError:
                    tk.Label(bubble, text="[🖼 Attached Image]", bg=bubble["bg"], fg=c["muted"], font=("Segoe UI", 8, "italic")).pack(anchor="w", padx=12, pady=(2, 2))
        # Assistant replies are Markdown; what you type yourself is always shown exactly as typed.
        segments = None if is_user else render_markdown(text)
        measure_text = text if segments is None else self.measure_text(segments)
        calc_cols = self.compute_bubble_cols(measure_text, canvas_w)

        txt = tk.Text(bubble, font=self.bubble_font, wrap="word", width=calc_cols,
                      relief="flat", bd=0, highlightthickness=0,
                      bg=bubble["bg"], fg=c["text"],
                      selectbackground=c["accent"], selectforeground="white",
                      inactiveselectbackground=c["accent"], cursor="xterm", height=1)
        txt.pack(fill="x", padx=12, pady=(2, 10))

        if not is_user and trace:
            trace_box = tk.Frame(bubble, bg=c["panel"], padx=8, pady=6)
            trace_lines = "\n".join(
                f"• {s.get('tool')} [{'APPROVED' if s.get('approved') else 'DENIED'}]: {str(s.get('output', ''))[:160]}"
                for s in trace
            )
            trace_lbl = tk.Label(trace_box, text=trace_lines, bg=c["panel"], fg=c["muted"],
                                 font=("Consolas", 8), justify="left", anchor="w", wraplength=420)
            trace_lbl.pack(fill="x")
            trace_open = [False]

            def toggle_trace():
                trace_open[0] = not trace_open[0]
                if trace_open[0]:
                    trace_box.pack(fill="x", padx=12, pady=(0, 8))
                    trace_btn.configure(text=self.t("tool_trace_hide", count=len(trace)))
                else:
                    trace_box.pack_forget()
                    trace_btn.configure(text=self.t("tool_trace_show", count=len(trace)))

            trace_btn = Button(header, text=self.t("tool_trace_show", count=len(trace)),
                               command=toggle_trace, font=("Segoe UI", 8, "bold"),
                               relief="flat", bd=0, bg=bubble["bg"], fg=c["accent"], cursor="hand2", padx=5, pady=1)
            trace_btn.pack(side="right", padx=(4, 0))
            bubble.trace_btn = trace_btn
            bubble.trace_box = trace_box
            bubble.toggle_trace = toggle_trace

        # Forward mouse wheel events so scrolling over bubbles scrolls the canvas
        widgets_to_bind = [row, bubble, header, name_lbl, copy_btn, txt]
        if read_btn:
            widgets_to_bind.append(read_btn)
        if time_lbl:
            widgets_to_bind.append(time_lbl)
        for w in widgets_to_bind:
            w.bind("<MouseWheel>", self.on_mousewheel)
            w.bind("<Button-4>", self.on_mousewheel)
            w.bind("<Button-5>", self.on_mousewheel)

        self.streaming_bubble_info = {
            "chat_id": chat_id,
            "row": row,
            "bubble": bubble,
            "header": header,
            "txt": txt,
            "copy_btn": copy_btn,
            "read_btn": read_btn,
            "timestamp": timestamp,
        }
        if hasattr(self, "canvas"):
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
            self.canvas.yview_moveto(1.0)
        return self.streaming_bubble_info

    def append_stream_token(self, chat_id, token):
        if not token:
            return
        if getattr(self, "streaming_bubble_info", None) and self.streaming_bubble_info.get("chat_id") == chat_id:
            txt = self.streaming_bubble_info["txt"]
            try:
                txt.configure(state="normal")
                txt.insert("end", token)
                full_text = txt.get("1.0", "end - 1c")
                canvas_w = self.current_canvas_width(fallback=580)
                calc_cols = self.compute_bubble_cols(full_text, canvas_w)
                txt.configure(width=calc_cols)
                self.root.update_idletasks()
                h = self.fit_bubble_height(txt, full_text)
                txt.configure(height=h, state="disabled")
                if hasattr(self, "canvas"):
                    self.canvas.configure(scrollregion=self.canvas.bbox("all"))
                    self.canvas.yview_moveto(1.0)
            except tk.TclError:
                pass

    def finish_streaming(self, chat_id, accumulated_text, is_error=False, error_message=None):
        self.busy = False
        self.is_streaming = False
        self.current_stream_chat_id = None
        self.current_stream_response = None
        if hasattr(self, "stop_event") and self.stop_event is not None:
            self.stop_event.clear()

        # Hide Stop button and restore Send button
        if hasattr(self, "stop_gen_btn"):
            try:
                self.stop_gen_btn.pack_forget()
            except Exception:
                pass
        if hasattr(self, "send_btn"):
            try:
                self.send_btn.configure(state="normal")
            except Exception:
                pass
        if hasattr(self, "set_status"):
            self.set_status("status_ready")

    def _cancel_offline_retry(self):
        timer = getattr(self, "_offline_retry_timer", None)
        if timer:
            try:
                self.root.after_cancel(timer)
            except tk.TclError:
                pass
            self._offline_retry_timer = None

    def _sync_connection_ui(self, key):
        if key not in ("status_offline", "status_connecting", "status_ready"):
            return
        self._cancel_offline_retry()
        if not hasattr(self, "retry_btn"):
            return
        if key == "status_offline":
            self.status.configure(fg="#FDE68A", cursor="hand2")
            self.retry_btn.configure(state="normal")
            if not self.retry_btn.winfo_manager():
                self.retry_btn.pack(side="right", padx=(0, 8), pady=14)
            self._offline_retry_timer = self.root.after(OFFLINE_RECHECK_MS, self.retry_connection)
        elif key == "status_connecting":
            self.status.configure(fg="#E0E7FF", cursor="")
            self.retry_btn.configure(state="disabled")
        else:
            self.status.configure(fg="#D1FAE5", cursor="")
            if self.retry_btn.winfo_manager():
                self.retry_btn.pack_forget()

    def retry_connection(self):
        """Re-run Ollama health warm_up check without duplicate concurrent requests."""
        if getattr(self, "_warming_up", False) is True:
            return False
        self._cancel_offline_retry()
        self.set_status("status_connecting")
        self.warm_up()
        return True

    def set_status(self, key, **kwargs):
        # Store the key (not the text) so a language switch can re-translate the status line.
        self._status = (key, kwargs)
        self.status.configure(text="• " + self.t(key, **kwargs))
        self._sync_connection_ui(key)

    def warm_up(self):
        if getattr(self, "_warming_up", False) is True:
            return
        self._warming_up = True

        def task():
            target_key = "status_offline"
            try:
                result = ollama_chat([{"role": "user", "content": "Reply with OK."}],
                                     timeout=90, keep_alive="10m", options={"num_predict": 3})
                # Only "cannot reach Ollama" counts as offline; any reply at all means it is running.
                target_key = "status_offline" if result.error in (ERROR_CONNECTION, ERROR_TIMEOUT) else "status_ready"
            finally:
                self._warming_up = False
            self.root.after(0, lambda k=target_key: self.set_status(k))

        threading.Thread(target=task, daemon=True).start()

    def is_time_question(self, text):
        return detect_time_question(text)

    def extract_calc_expression(self, text):
        """
        Extracts an arithmetic expression from user input if present.
        Supports explicit commands (e.g. 'calculate 12*7', 'solve 0/0'),
        conversational math requests (e.g. 'the expression is 5/3+3', 'what is 12*7?'),
        and plain arithmetic expressions (e.g. '12*7', '5/3+3').
        Returns the expression string if detected, or None for general chat.
        """
        q = text.strip()
        if not q:
            return None
        chat = next((ct for ct in self.chats if ct.get("id") == chat_id), None)
        timestamp = message_time_text()

        # Case 1: Error or no non-whitespace text generated
        if is_error or not accumulated_text.strip():
            if getattr(self, "streaming_bubble_info", None) and self.streaming_bubble_info.get("chat_id") == chat_id:
                try:
                    self.streaming_bubble_info["row"].destroy()
                except (tk.TclError, KeyError):
                    pass
                self.streaming_bubble_info = None

            notice = error_message or get_string(self.language, "error_empty_reply")
            if chat:
                chat["messages"].append({
                    "role": "assistant",
                    "content": notice,
                    "time": timestamp,
                    "is_error": True
                })
                self.save_history()

            if chat and chat.get("id") == self.current_id:
                self.add_bubble("assistant", notice, timestamp=timestamp)
                if hasattr(self, "canvas"):
                    self.canvas.yview_moveto(1.0)
            if hasattr(self, "refresh_history_list"):
                self.refresh_history_list()
            return

        # Case 2: Generated tokens present (completed normally, stopped, or partial before error)
        final_text = accumulated_text.strip()
        if final_text and chat:
            msg = {
                "role": "assistant",
                "content": final_text,
                "time": timestamp
            }
            if is_error:
                msg["is_error"] = True
            chat["messages"].append(msg)
            self.save_history()

        # Finalize the visual bubble on screen if still viewing this chat
        if getattr(self, "streaming_bubble_info", None) and self.streaming_bubble_info.get("chat_id") == chat_id:
            info = self.streaming_bubble_info
            self.streaming_bubble_info = None
            measure_text = final_text
            try:
                txt = info["txt"]
                txt.configure(state="normal")
                txt.delete("1.0", "end")
                segments = render_markdown(final_text)
                canvas_w = self.current_canvas_width(fallback=580)
                measure_text, _ = self.fill_bubble_text(txt, final_text, segments)
                calc_cols = self.compute_bubble_cols(measure_text, canvas_w)
                txt.configure(width=calc_cols)
                self.root.update_idletasks()
                h = self.fit_bubble_height(txt, measure_text)
                txt.configure(height=h, state="disabled")
                copy_btn = info["copy_btn"]
                copy_btn.configure(
                    state="normal",
                    command=lambda t=final_text, b=copy_btn: self.copy_to_clipboard(t, b)
                )
                read_btn = info["read_btn"]
                if read_btn and hasattr(self, "tts") and self.tts.available:
                    read_btn.configure(
                        state="normal",
                        command=lambda t=final_text: self.read_aloud(t)
                    )
                if hasattr(self, "bubble_items"):
                    self.bubble_items.append((info["bubble"], txt, measure_text))
            except (tk.TclError, KeyError):
                pass

            if getattr(self, "voice_enabled", False) and not is_error:
                if hasattr(self, "tts"):
                    self.tts.speak(plain_text(final_text))

    def send_message(self, _event=None):
        if self.busy:
            return "break"
        user_text = self.input_box.get("1.0", "end").strip()
        if not user_text:
            return "break"
        user_text = self._apply_privacy_guard(user_text)
        if user_text is None:
            return "break"
        if self.stt.is_listening:
            self.stt.cancel_listening()
        self.tts.stop()  # A new message interrupts any reply still being read aloud.
        chat = self.current_chat()
        if not chat:
            self.make_draft()
            chat = self.current_chat()
        if self.draft_chat and chat.get("id") == self.draft_chat.get("id"):
            self.chats.append(self.draft_chat)
            self.draft_chat = None
        if chat.get("title") == "New Chat":
            chat["title"] = user_text[:34]
        time_now = message_time_text()
        attached_imgs = [im.base64_data for im in getattr(self, "pending_images", [])]
        tree = ensure_chat_tree(chat)
        new_node = tree.append_message("user", user_text, timestamp=time_now, images=attached_imgs)
        sync_chat_tree(chat, tree)
        if getattr(self, "memory_store", None):
            self.memory_store.extract_from_text(user_text, source_chat_id=chat.get("id", ""))
        self.pending_images = []
        if hasattr(self, "image_preview_bar"):
            self._refresh_image_preview_bar()
        self.input_box.delete("1.0", "end")
        self.add_bubble("user", user_text, timestamp=time_now, node_id=new_node.id, sibling_info=tree.sibling_info(new_node.id), images=attached_imgs)
        self.refresh_history_list()
        self.save_history()
        self.busy = True
        self.send_btn.configure(state="disabled")
        self.set_status("status_thinking")

        if hasattr(self, "refresh_history_list"):
            self.refresh_history_list()

    # ---------- Models ----------
    def load_model_setting(self):
        return core.load_model_setting(self.settings_file)

    def update_model_button_text(self):
        if hasattr(self, "model_btn"):
            current = getattr(self, "current_model", DEFAULT_MODEL)
            self.model_btn.setText(self.t("model_btn", name=current) + " ▾")

    def show_model_menu(self):
        menu = QMenu(self)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        header_action = menu.addAction(f"  {self.t('model_menu_title')}")
        header_action.setEnabled(False)
        menu.addSeparator()

        models = fetch_local_models()
        if not models:
            empty_action = menu.addAction(self.t("model_no_models_found"))
            empty_action.setEnabled(False)
        else:
            for m in models:
                mark = "✓ " if m.name == self.current_model else "   "
                action = menu.addAction(f"{mark}{m.display_name}")
                action.triggered.connect(lambda checked=False, name=m.name: self.switch_model(name))

        menu.addSeparator()
        menu.addAction(self.t("model_menu_refresh"), self.refresh_models)
        menu.addAction(self.t("model_menu_pull"), self.open_pull_dialog)
        menu.popup(self.model_btn.mapToGlobal(self.model_btn.rect().bottomLeft()))

    def refresh_models(self):
        self.start_task(fetch_local_models, lambda _models: self.show_model_menu())

    def switch_model(self, model_name):
        self.current_model = model_name
        self.update_model_button_text()
        self.save_settings()
        self.set_status("model_status_switching", name=model_name)
        def reset():
            try:
                if not getattr(self, "closed", False) and hasattr(self, "status"):
                    self.set_status("status_ready")
            except Exception:
                pass
        QTimer.singleShot(1500, reset)

    def open_pull_dialog(self):
        dialog = ModelPullDialog(self)
        dialog.exec()

    def privacy_button_text(self):
        return self.t(f"privacy_mode_{self.pii_guard.mode}")

    def toggle_privacy_mode(self):
        self.privacy_mode = self.pii_guard.cycle_mode()
        self.save_settings()
        self.privacy_btn.configure(text=self.privacy_button_text())
        self.apply_theme()

    def confirm_pii_action(self, matches):
        """Show modal warning dialog allowing 'Redact & Send', 'Send As-Is', or 'Cancel'."""
        c = self.colors
        win = tk.Toplevel(self.root)
        win.title("🛡 " + self.t("privacy_warn_title"))
        win.geometry("430x210")
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()
        win.configure(bg=c["panel"])

        choice = ["cancel"]
        summary = self.pii_guard.format_summary(matches)
        tk.Label(win, text="🛡  " + self.t("privacy_warn_title"),
                 font=("Segoe UI", 11, "bold"), bg=c["panel"], fg=c["accent2"]).pack(anchor="w", padx=18, pady=(14, 6))
        tk.Label(win, text=self.t("privacy_warn_body", summary=summary),
                 font=("Segoe UI", 9), bg=c["panel"], fg=c["text"], justify="left", wraplength=390).pack(anchor="w", padx=18, pady=(0, 14))

        row = tk.Frame(win, bg=c["panel"])
        row.pack(fill="x", padx=18)

        def pick(val: str):
            choice[0] = val
            win.destroy()

        Button(row, text=self.t("privacy_redact_send_btn"), command=lambda: pick("redact"),
               bg=c["accent"], fg="white", relief="flat", padx=10, pady=5, cursor="hand2").pack(side="left", padx=(0, 6))
        Button(row, text=self.t("privacy_send_raw_btn"), command=lambda: pick("send"),
               bg=c["sidebar"], fg=c["text"], relief="flat", padx=10, pady=5, cursor="hand2").pack(side="left", padx=(0, 6))
        Button(row, text=self.t("privacy_cancel_btn"), command=lambda: pick("cancel"),
               bg=c["danger"], fg=c["accent2"], relief="flat", padx=10, pady=5, cursor="hand2").pack(side="right")

        win.protocol("WM_DELETE_WINDOW", lambda: pick("cancel"))
        win.wait_window()
        return choice[0]

    def _apply_privacy_guard(self, user_text: str):
        if self.pii_guard.mode == "off":
            return user_text
        matches = self.pii_guard.scan(user_text)
        if not matches:
            return user_text
        if self.pii_guard.mode == "redact":
            res = self.pii_guard.redact(user_text)
            self.set_status("privacy_status_redacted", summary=self.pii_guard.format_summary(matches))
            return res.redacted_text
        action = self.confirm_pii_action(matches)
        if action == "cancel":
            return None
        if action == "redact":
            res = self.pii_guard.redact(user_text)
            self.set_status("privacy_status_redacted", summary=self.pii_guard.format_summary(matches))
            return res.redacted_text
        return user_text

    def ask_ollama(self, chat_id):
        # The worker gets a copy, so it never reads the list while the GUI changes it.
        chat_doc = self.find_chat(chat_id)
        if chat_doc is None and self.draft_chat and self.draft_chat.get("id") == chat_id:
            chat_doc = self.draft_chat
        chat = {
            "messages": [dict(m) for m in (chat_doc["messages"] if chat_doc else [])],
            "persona": chat_doc.get("persona", "default") if chat_doc else "default",
            "model": (chat_doc.get("model") if chat_doc else None) or getattr(self, "current_model", DEFAULT_MODEL),
        }
        language = self.language  # The prompt and any error text use the language chosen at send time.
        saved_chat = next((c for c in self.chats if c.get("id") == chat_id), None)
        if not saved_chat:
            # The conversation may have been cleared while the request was running.
            self.root.after(0, lambda: self.finish_answer(None, chat_id))
            return
        persona_id = saved_chat.get("persona_id", self.current_persona_id)
        persona = self.persona_manager.get_persona(persona_id)
        sys_prompt = build_system_prompt(language, local_datetime_text(), persona_prompt=persona.system_prompt)
        ws = getattr(self, "workspace_manager", None)
        active_ws = ws.get_active_profile() if ws else None
        if active_ws:
            ws_notes = active_ws.format_context_notes()
            if ws_notes:
                sys_prompt = f"{sys_prompt}\n\n{ws_notes}"
        doc = getattr(self, "attached_doc", None)
        last_user = next(
            (m.get("content", "") for m in reversed(saved_chat.get("messages", [])) if m.get("role") == "user"),
            "",
        )
        mem = getattr(self, "memory_store", None)
        if mem:
            mem_ctx = mem.format_context(last_user)
            if mem_ctx:
                sys_prompt = f"{sys_prompt}\n\n{mem_ctx}"
        rag = getattr(self, "rag_engine", None)
        if getattr(self, "kb_enabled", False) and rag and rag.chunks and last_user:
            kb_ctx = rag.format_context(last_user)
            if kb_ctx:
                sys_prompt = f"{sys_prompt}\n\n{kb_ctx}"
        if doc and doc.chunks:
            doc_ctx = doc.format_context(query=last_user)
            if doc_ctx:
                sys_prompt = f"{sys_prompt}\n\n{doc_ctx}"
        messages = build_messages(sys_prompt, saved_chat.get("messages", []))
        try:
            messages, receipt = pack_request_context(
                sys_prompt, saved_chat.get("messages", []), model=chat["model"],
                context_tokens=persona.num_ctx or 4096, output_tokens=256)
        except ContextTooLarge as error:
            self.root.after(0, lambda: self.finish_answer(str(error), chat_id, is_error=True))
            return
        self.root.after(0, lambda: self.status.setText("• " + receipt.summary()))
        # The request itself is shared with the command-line version (core.py); the wording
        # of each failure below is this window's own, so it can be translated.
        use_ws_opts = bool(active_ws and persona_id == active_ws.persona_id)
        temp = active_ws.temperature if use_ws_opts else persona.temperature
        num_ctx = active_ws.num_ctx if use_ws_opts else (persona.num_ctx or (active_ws.num_ctx if active_ws else None))
        model_options = {"num_predict": 256, "temperature": temp}
        if num_ctx:
            model_options["num_ctx"] = num_ctx
        chat_kwargs = {"timeout": 180, "keep_alive": "10m", "options": model_options}
        if active_ws and active_ws.default_model:
            chat_kwargs["model"] = active_ws.default_model
        macro_model = saved_chat.pop("model_override", None)
        model_name = macro_model or (active_ws.default_model if active_ws else "")
        has_images = any(m.get("images") for m in messages if m.get("role") == "user")
        if has_images:
            route = resolve_vision_model(model_name)
            if route.get("ok"):
                model_name = route["model"]
        if model_name:
            chat_kwargs["model"] = model_name
        trace = None
        if getattr(self, "tools_enabled", False):
            if getattr(self, "tool_loop", None) is None:
                self.tool_loop = ToolAgentLoop(workspace_root=os.getcwd(), approval_cb=self.request_tool_approval)
            result = self.tool_loop.run(messages, **chat_kwargs)
            trace = result.trace
        else:
            result = ollama_chat(messages, **chat_kwargs)
        is_error = True
        if result.ok and result.answer:
            answer, is_error = result.answer, False
        elif result.ok:
            answer = get_string(language, "error_empty_reply")
        elif result.error == ERROR_INVALID:
            answer = get_string(language, "error_invalid_response")
        elif result.error == ERROR_TIMEOUT:
            answer = get_string(language, "error_timeout")
        elif result.error == ERROR_CONNECTION:
            answer = get_string(language, "error_connection")
        else:
            answer = get_string(language, "error_generic", error=result.detail)
        self.root.after(0, lambda: self.finish_answer(answer, chat_id, is_error=is_error, trace=trace))

    def finish_answer(self, answer, chat_id=None, is_error=False, trace=None):
        chat = self.current_chat()
        if chat_id:
            chat = next((c for c in self.chats if c.get("id") == chat_id), None)
        time_now = message_time_text()
        self.root.after(0, lambda: self.finish_answer(answer, chat_id, is_error=is_error))
        self.start_task(lambda: (chat_id, *core.ask_ollama(chat, language)), self.on_answer)
        def work():
            reply = core.ask_ollama(chat, language)
            metrics = getattr(reply, "metrics", None)
            return (chat_id, reply[0], reply[1], metrics)
        self.start_task(work, self.on_answer)

    def on_answer(self, result):
        self.finish_answer(*result)

    def finish_answer(self, chat_id, answer, is_error=False, metrics=None, parent_node_id=None):
        chat = self.find_chat(chat_id)  # may be gone if it was deleted while the request ran
        time_now = core.message_time_text()
        if chat and isinstance(answer, str) and answer.strip():
            tree = ensure_chat_tree(chat)
            ans_node = tree.append_message("assistant", answer, timestamp=time_now, is_error=is_error, trace=trace)
            sync_chat_tree(chat, tree)
            self.save_history()
        else:
            ans_node = None
        # Only display if the user is still viewing the chat that received the answer.
        if chat and chat.get("id") == self.current_id:
            if ans_node:
                self.add_bubble("assistant", answer, timestamp=time_now, node_id=ans_node.id, sibling_info=tree.sibling_info(ans_node.id), trace=trace)
            else:
                self.add_bubble("assistant", answer, timestamp=time_now, trace=trace)
            self.canvas.yview_moveto(1.0)
            if self.voice_enabled:
                self.tts.speak(plain_text(answer))
            tree = self.get_chat_tree(chat)
            if not parent_node_id:
                active_path = tree.get_active_path()
                parent_id = active_path[-1].id if active_path else None
            else:
                parent_id = parent_node_id
            new_node = tree.add_node("assistant", answer, parent_id=parent_id, timestamp=time_now,
                                     is_error=is_error, metrics=metrics.to_dict() if hasattr(metrics, "to_dict") else metrics)
            chat["tree"] = tree.to_dict()
            chat["messages"] = tree.get_active_messages()
            self.save_history()
            # Only display if the user is still viewing the chat that received the answer.
            if chat_id == self.current_id:
                siblings_info = tree.get_siblings(new_node.id)
                if siblings_info[1] > 1:
                    self.display_chat()
                else:
                    self.add_bubble("assistant", answer, timestamp=time_now, metrics=metrics,
                                    node_id=new_node.id, siblings_info=siblings_info)
                    self.scroll_to_bottom()
                if self.voice_enabled:
                    self.tts.speak(plain_text(answer))
        self.busy = False
        self.send_btn.setEnabled(True)
        self.set_status("status_ready")
        self.refresh_history_list()

    def switch_message_branch(self, chat_id, node_id, new_index):
        chat = self.find_chat(chat_id)
        if not chat:
            return
        tree = self.get_chat_tree(chat)
        if tree.switch_branch(node_id, new_index):
            chat["tree"] = tree.to_dict()
            chat["messages"] = tree.get_active_messages()
            self.save_history()
            if chat_id == self.current_id:
                self.display_chat()

    def regenerate_response(self, node_id):
        if self.busy:
            return
        chat = self.current_chat()
        if not chat:
            return
        tree = self.get_chat_tree(chat)
        target_node = tree.get_node(node_id)
        if not target_node or not target_node.parent_id:
            return
        parent_id = target_node.parent_id
        sub_tree = tree.fork_tree(parent_id)
        sub_messages = sub_tree.get_active_messages()
        if not sub_messages:
            return

        self.busy = True
        self.send_btn.setEnabled(False)
        self.set_status("status_thinking")

        def work():
            fake_chat = {"messages": sub_messages}
            res = core.ask_ollama(fake_chat, self.language)
            return (chat["id"], res[0], res[1], getattr(res, "metrics", None), parent_id)

        def on_regen_done(res):
            self.finish_answer(*res)

        self.start_task(work, on_regen_done)

    def edit_user_message(self, node_id, original_text):
        if self.busy:
            return
        chat = self.current_chat()
        if not chat:
            return
        dialog = QInputDialog(self)
        dialog.setWindowTitle(self.t("edit_dialog_title"))
        dialog.setLabelText(self.t("edit_dialog_prompt"))
        dialog.setTextValue(original_text)
        if dialog.exec() != QDialog.Accepted:
            return
        new_text = dialog.textValue().strip()
        if not new_text or new_text == original_text:
            return

        tree = self.get_chat_tree(chat)
        target_node = tree.get_node(node_id)
        parent_id = target_node.parent_id if target_node else None

        time_now = core.message_time_text()
        user_node = tree.add_node("user", new_text, parent_id=parent_id, timestamp=time_now)
        chat["tree"] = tree.to_dict()
        chat["messages"] = tree.get_active_messages()
        self.save_history()
        self.display_chat()

        local_ans = core.local_answer(new_text, self.language)
        if local_ans is not None:
            self.finish_answer(chat["id"], local_ans, False, None, user_node.id)
            return

        self.busy = True
        self.send_btn.setEnabled(False)
        self.set_status("status_thinking")
        sub_tree = tree.fork_tree(user_node.id)
        sub_messages = sub_tree.get_active_messages()

        def work():
            fake_chat = {"messages": sub_messages}
            res = core.ask_ollama(fake_chat, self.language)
            return (chat["id"], res[0], res[1], getattr(res, "metrics", None), user_node.id)

        def on_edit_done(res):
            self.finish_answer(*res)

        self.start_task(work, on_edit_done)

    def fork_chat_at_node(self, node_id):
        chat = self.current_chat()
        if not chat:
            return
        tree = self.get_chat_tree(chat)
        forked_tree = tree.fork_tree(node_id)
        forked_messages = forked_tree.get_active_messages()
        if not forked_messages:
            return
        base_title = chat.get("title", "Chat")
        new_title = f"[Fork] {base_title}"[:core.MAX_LIST_TITLE]
        new_chat = {
            "id": str(uuid.uuid4()),
            "title": new_title,
            "messages": forked_messages,
            "tree": forked_tree.to_dict(),
        }
        self.chats.append(new_chat)
        self.current_id = new_chat["id"]
        self.save_history()
        self.refresh_history_list()
        self.display_chat()

    def start_ai_titling(self, chat_id, first_user_prompt):
        def work():
            return generate_ai_title(first_user_prompt)
        def slot(ai_title):
            if ai_title:
                chat = self.find_chat(chat_id)
                if chat and not chat.get("is_custom_title"):
                    chat["title"] = ai_title
                    self.save_history()
                    self.refresh_history_list()
        self.start_task(work, slot)

    def closeEvent(self, event):
        self.closed = True
        if hasattr(self, "speech_timer") and self.speech_timer:
            self.speech_timer.stop()
        if getattr(self, "live_voice_dialog", None) is not None:
            self.live_voice_dialog.close()
        self.tts.shutdown()
        if hasattr(self, "scheduler") and self.scheduler:
            self.scheduler.stop(timeout=1.0)
        if hasattr(self, "tray_icon") and self.tray_icon:
            self.tray_icon.hide()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("JUGNU")
    lock = HistoryLock(core.HISTORY_FILE)
    try:
        lock.acquire()
    except HistoryInUseError:
        QMessageBox.critical(None, "Chat history in use",
                             "Another JUGNU window is using this chat history. "
                             "Close that window before opening another.")
        return 1
    except OSError as error:
        QMessageBox.critical(None, "Chat history unavailable", f"Could not lock chat history.\n\n{error}")
        return 1
    try:
        window = JugnuWindow(history_lock=lock)
        window.show()
        code = app.exec()
        finished = window.wait_for_tasks(2000)
    finally:
        lock.release()
    if not finished:
        # A request is still waiting on Ollama. A running QThread aborts the process when it is
        # destroyed, so leave right away; the history was already saved when the message was sent.
        os._exit(code)
    return code


if __name__ == "__main__":
    sys.exit(main())

