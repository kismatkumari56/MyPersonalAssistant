"""Command-line version of JUGNU.

Only the terminal screen lives here: the greeting, the commands, and the wording
of the messages. Everything shared with the desktop app (the model, the clock, the
calculator and the request to Ollama) comes from core.py.
"""
import argparse
import json
import os
from pathlib import Path

from core import (
    ERROR_CONNECTION,
    ERROR_INVALID,
    ERROR_TIMEOUT,
    MODEL as CORE_MODEL,
    build_messages,
    calculate,
    chat,
    is_time_question,
    local_now,
)
from prompt_library import PromptLibraryManager
from pii_guard import GUARD_MODES, PIIGuard
from snippet_shelf import SnippetShelfManager
from web_reader import read_document
from workspace_profiles import WorkspaceManager
from macros import MacroManager
from rag_engine import RAGEngine
from chat_tree import ChatTree
from vision_ingest import load_image_file, resolve_vision_model
from tool_sandbox import ToolAgentLoop
from mcp_client import MCPServerManager
from memory_store import MemoryStore
from knowledge_graph import KnowledgeGraph, VALID_RELATIONS
from clipboard_history import ClipboardHistoryManager

# calculate() and is_time_question() now live in core.py; they stay importable from here.
__all__ = ["calculate", "is_time_question", "ask_ai", "run_assistant", "list_prompts", "use_prompt_template"]
from analytics import SessionAnalytics
from context_ingest import (
    AttachedDocument,
    AttachmentError,
    assemble_prompt_with_attachments,
    ingest_file,
)
from export_manager import export_chat
from models import (
    DEFAULT_MODEL,
    fetch_local_models,
    format_bytes,
    resolve_active_model,
)
from extensions import get_extension_manager
from personas import get_persona, list_personas
from rag_engine import get_knowledge_base
from model_router import ModelRouter, TASKS as ROUTER_TASKS
from bookmarks import BookmarkStore
from eval_suite import (
    DEFAULT_EVAL_CASES,
    DEFAULT_SUITE_PATH,
    EvalReport,
    compare_reports,
    create_sample_suite,
    format_comparison,
    load_eval_cases,
    run_eval_suite,
)
from scheduler import CronEvaluator, ScheduledTask, TaskStore
from search_engine import SearchEngine
from response_formatter import (
    _atomic_write,
    checklist_to_markdown,
    export_tables,
    extract_checklist,
    extract_code_blocks,
    extract_tables,
    save_code_blocks,
    tables_to_csv,
)
from usage_tracker import UsageTracker, export_usage, filter_by_date_range, format_stats_report
from batch_processor import DEFAULT_MAX_CHARS, expand_files, export_batch_results, run_batch
from sync_bundle import STORE_FILES, STRATEGIES, export_bundle, restore_bundle, verify_bundle
from context_manager import format_context_budget, get_model_context_window, pack_context
from security_shield import SecurityAuditLog
from usage_tracker import UsageTracker

# calculate() and is_time_question() now live in core.py; they stay importable from here.
__all__ = ["calculate", "is_time_question", "ask_ai", "run_assistant", "session_analytics"]

session_analytics = SessionAnalytics()

# ---------------- CONFIGURATION ----------------

SYSTEM_PROMPT = """
You are a helpful personal AI assistant.

Rules:
1. Always answer in clear and simple English only.
2. Never answer in Hindi or Hinglish.
3. Explain concepts in an easy-to-understand way.
4. Be polite, friendly, and helpful.
5. If you do not know something, say so honestly.
"""

# ---------------- GREETING ----------------

def greet():
    hour = local_now().hour

    if hour < 12:
        greeting = "Good morning!"
    elif hour < 17:
        greeting = "Good afternoon!"
    else:
        greeting = "Good evening!"

    print("\n" + "=" * 45)
    print("       MY PERSONAL AI ASSISTANT")
    print("=" * 45)
    print(greeting)
    print("I am ready to help you.")
    print("Type 'help' to see commands.")
    print("Type 'bye' to exit.")
    print("=" * 45)


# ---------------- TIME ----------------

def get_time():
    current_time = local_now().strftime("%I:%M:%S %p")
    return f"The current time is {current_time}."


# ---------------- DATE ----------------

def get_date():
    current_date = local_now().strftime("%d %B %Y")
    return f"Today's date is {current_date}."


# ---------------- AI CHAT ----------------

def ask_ai(user_message, doc_context=None, workspace=None, model_override=None, kb_context=None, history_messages=None, memory_context=None):
    sys_prompt = SYSTEM_PROMPT
    if workspace is not None:
        ws_notes = workspace.format_context_notes()
        if ws_notes:
            sys_prompt = f"{sys_prompt}\n\n{ws_notes}"
    if memory_context:
        sys_prompt = f"{sys_prompt}\n\n{memory_context}"
    if kb_context:
        sys_prompt = f"{sys_prompt}\n\n{kb_context}"
    if doc_context:
        sys_prompt = f"{sys_prompt}\n\n{doc_context}"

    convo = history_messages if history_messages else [{"role": "user", "content": user_message}]
    messages = build_messages(sys_prompt, convo)
    messages = build_messages(sys_prompt, [{"role": "user", "content": user_message}])
    if workspace is not None:
        kwargs = {"options": {"temperature": workspace.temperature, "num_ctx": workspace.num_ctx}}
        if workspace.default_model:
            kwargs["model"] = workspace.default_model
    model_name = (model_override or "").strip() or (workspace.default_model if workspace is not None else "")
    if workspace is not None or model_name:
        kwargs = {}
        if workspace is not None:
            kwargs["options"] = {"temperature": workspace.temperature, "num_ctx": workspace.num_ctx}
        if model_name:
            kwargs["model"] = model_name
        result = chat(messages, **kwargs)
    else:
        result = chat(messages)
def ask_ai(
    user_message,
    persona=None,
    model=None,
    attachments=None,
    images=None,
    doc_context=None,
    workspace=None,
    model_override=None,
    kb_context=None,
    history_messages=None,
    memory_context=None,
):
    encoded_images = []
    if images:
        try:
            from multimodal import check_vision_compatibility, process_and_encode_image
            for img in images:
                if isinstance(img, str) and not img.startswith("data:") and len(img) < 1024 and os.path.exists(img):
                    b64, _ = process_and_encode_image(img)
                    encoded_images.append(b64)
                else:
                    encoded_images.append(img)
            active_model = model_override or model or CORE_MODEL
            advisory = check_vision_compatibility(active_model, has_images=True)
            if advisory:
                return advisory
        except ImportError:
            pass

    if isinstance(persona, str):
        persona = get_persona(persona)
    system_prompt = (persona.system_prompt + "\n\n") if persona and getattr(persona, "system_prompt", None) else SYSTEM_PROMPT
    if workspace is not None:
        ws_notes = workspace.format_context_notes()
        if ws_notes:
            system_prompt = f"{system_prompt}\n\n{ws_notes}"
    if memory_context:
        system_prompt = f"{system_prompt}\n\n{memory_context}"
    if kb_context:
        system_prompt = f"{system_prompt}\n\n{kb_context}"
    if doc_context:
        system_prompt = f"{system_prompt}\n\n{doc_context}"

    options = None
    if persona is not None and hasattr(persona, "temperature"):
        options = {"temperature": persona.temperature}
    elif workspace is not None:
        options = {"temperature": workspace.temperature, "num_ctx": workspace.num_ctx}

    prompt_text = (
        assemble_prompt_with_attachments(user_message, attachments)
        if attachments
        else user_message
    )
    if history_messages:
        convo = list(history_messages)
        if encoded_images and convo and convo[-1].get("role") == "user":
            last_msg = dict(convo[-1])
            last_msg["images"] = encoded_images
            convo[-1] = last_msg
    else:
        user_msg_dict = {"role": "user", "content": prompt_text}
        if encoded_images:
            user_msg_dict["images"] = encoded_images
        convo = [user_msg_dict]

    chosen_model = (model_override or model or "").strip() or (
        workspace.default_model if workspace is not None and getattr(workspace, "default_model", None) else None
    )
    chat_kwargs = {}
    if chosen_model:
        chat_kwargs["model"] = chosen_model
    if options is not None:
        chat_kwargs["options"] = options

    result = chat(build_messages(system_prompt, convo), **chat_kwargs)

    if result.ok:
        if result.metrics:
            session_analytics.record(result.metrics)
        return result.answer

    if result.error == ERROR_CONNECTION:
        return (
            "I cannot connect to Ollama. "
            "Please make sure Ollama is running."
        )

    if result.error == ERROR_TIMEOUT:
        return (
            "The AI is taking too long to respond. "
            "Please try again."
        )

    if result.error == ERROR_INVALID:
        return "An error occurred: Ollama returned an invalid response."

    return f"An error occurred: {result.detail}"


def _load_history():
    try:
        with open("jugnu_history.json", "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


# ---------------- SHORTCUTS & PALETTE ----------------

def show_shortcuts():
    print("\n" + "=" * 55)
    print("        JUGNU POWER-USER SHORTCUTS & PALETTE")
    print("=" * 55)
    print("• Navigation & Palette:")
    print("  Ctrl+K          - Open Command Palette HUD")
    print("  Ctrl+N          - New Conversation")
    print("  Ctrl+Up / Down  - Switch Between Conversations")
    print("  Esc             - Close Dialog / Cancel")
    print("\n• Appearance & Settings:")
    print("  Ctrl+D          - Toggle Dark / Light Theme")
    print("  Ctrl+L          - Switch Language (English / Hinglish)")
    print("  Ctrl+Shift+S    - Toggle Voice Speech Output")
    print("  Ctrl+,          - Open Voice Settings Dialog")
    print("\n• Chat & Help:")
    print("  Enter           - Send Message")
    print("  Shift+Enter     - Insert Newline")
    print("  F1 or Ctrl+/    - Shortcuts Cheat Sheet")
    print("  Ctrl+Q          - Quit Application")
    print("=" * 55)


# ---------------- HELP ----------------

def show_help():
    print("\nAvailable commands:")
    print("1. time       - Show current time")
    print("2. date       - Show today's date")
    print("3. calculate  - Calculate a mathematical expression")
    print("4. /prompts   - List reusable prompt templates")
    print("5. /use <name>- Fill variables & run a prompt template")
    print("6. /privacy <off|warn|redact> - Configure Privacy & PII Guard")
    print("7. /snippets  - List saved/pinned code & answer snippets")
    print("8. /snippet save [text] - Bookmark snippet or last answer")
    print("9. /read <path|url>     - Load HTML docs/URL for citation Q&A (/read clear to reset)")
    print("10. /workspace [name]   - List or switch workspace profile context")
    print("11. help                - Show available commands")
    print("12. bye                 - Exit the assistant")
    print("10. help      - Show available commands")
    print("11. bye       - Exit the assistant")
    print("10. /workspace [name]   - List or switch workspace profile context")
    print("11. /macros             - List reusable quick-action macros")
    print("12. /macro <name> [txt] - Run a quick-action macro")
    print("13. /kb add|search|clear- Local semantic RAG Knowledge Base")
    print("14. /fork [id]          - Fork conversation from message or active turn")
    print("15. /branches           - Inspect conversation tree branches")
    print("16. /checkout <id>      - Switch active branch node")
    print("17. /image <path|clear> - Attach image for offline vision Q&A")
    print("18. /tools <on|off>     - Toggle approval-gated workspace tool loop")
    print("19. /remember <fact>    - Save a fact to long-term user memory")
    print("20. /memories [query]   - List or toggle (/memories on|off) long-term memories")
    print("21. /forget <id>        - Remove a memory entry")
    print("22. /graph [...]        - Manage local concept graph (/graph add|link|neighbors|path|search)")
    print("23. /clip [...]         - Manage local clipboard history (/clip add|search|pin|clear|<id>)")
    print("24. /extract tables|checklist|code [--lang py] [--format csv|json|md] [--out <path>]")
    print("24. /stats [day|week|month] [--export csv|json] - Usage & latency dashboard")
    print("24. /batch --files a,b --template \"...\" [--out file.md|json] - Process files in batch")
    print("24. /mcp list|test|enable|disable - Manage local stdio MCP tool servers")
    print("24. /backup export|verify|restore <file> - Encrypted backup bundle & sync")
    print("24. /context            - Show live context-window token budget breakdown")
    print("24. /security status|audit|clear - Inspect security audit log & PII guard")
    print("24. help                - Show available commands")
    print("25. bye                 - Exit the assistant")
    print("23. help                - Show available commands")
    print("24. bye                 - Exit the assistant")
    print("22. help                - Show available commands")
    print("23. bye                 - Exit the assistant")
    print("19. help                - Show available commands")
    print("20. bye                 - Exit the assistant")
    print("18. help                - Show available commands")
    print("19. bye                 - Exit the assistant")
    print("17. help                - Show available commands")
    print("18. bye                 - Exit the assistant")
    print("14. help                - Show available commands")
    print("15. bye                 - Exit the assistant")
    print("13. help                - Show available commands")
    print("14. bye                 - Exit the assistant")
    print("9. help       - Show available commands")
    print("10. bye       - Exit the assistant")
    print("7. help       - Show available commands")
    print("8. bye        - Exit the assistant")
    print("6. help       - Show available commands")
    print("7. bye        - Exit the assistant")
    print("1. time                  - Show current time")
    print("2. date                  - Show today's date")
    print("3. calculate <expr>      - Calculate a mathematical expression")
    print("16. /stats               - Show session inference performance analytics")
    print("17. /memory              - View and manage persistent user memory facts")
    print("18. /todo, /scratch, /digest - Local offline extensions & slash commands")
    print("19. /rag                 - Local knowledge base RAG index & search")
    print("18. help                 - Show available commands")
    print("19. bye                  - Exit the assistant")
    print("20. /search <query>      - Search chat history (supports tag:, #tag, persona:)")
    print("21. /export <id> [fmt]   - Export a conversation (md, html, json, txt)")
    print("22. /chats               - List saved conversations")
    print("23. /tags                - List all conversation tags")
    print("24. /tag <add|remove|list> - Manage tags on the active chat")
    print("25. /route [on|off|set|test|rules|log] - Configure task-based model routing")
    print("25. /usage [today|week|budget|reset] - Local token & compute budget tracker")
    print("25. /bookmarks [pin|unpin|tags] - Manage pinned & topic-tagged answers")
    print("25. /eval [run|init|compare] - Run LLM response quality & regression evals")
    print("\nYou can also ask any general question.")


def apply_cli_privacy_guard(guard: PIIGuard, text: str):
    """Apply configured PII Guard mode to a prompt before sending to Ollama."""
    if guard.mode == "off":
        return text
    matches = guard.scan(text)
    if not matches:
        return text
    summary = guard.format_summary(matches)
    if guard.mode == "redact":
        res = guard.redact(text)
        print(f"\n[Privacy Guard] Redacted sensitive data: {summary}")
        return res.redacted_text
    # Warn mode
    choice = input(
        f"\n[Privacy Guard] Detected sensitive data ({summary}). "
        "(R)edact & send / (S)end as-is / (C)ancel [R]: "
    ).strip().lower()
    if choice in ("c", "cancel"):
        print("\nAssistant: Cancelled prompt.")
        return None
    if choice in ("s", "send", "as-is"):
        return text
    res = guard.redact(text)
    print(f"[Privacy Guard] Redacted: {summary}")
    return res.redacted_text


def list_prompts(manager: PromptLibraryManager, query: str = ""):
    """Print available prompt templates in CLI."""
    templates = manager.list_templates(query=query or None)
    if not templates:
        print("\nAssistant: No matching prompt templates found.")
        return
    print("\nPrompt Templates:")
    for tpl in templates:
        vars_str = ", ".join(
            f"{v['name']}:{v['default']}" if v["default"] is not None else v["name"]
            for v in tpl.variables
        ) or "none"
        print(f"  - {tpl.name} [{tpl.category}] (vars: {vars_str})")
        if tpl.description:
            print(f"      {tpl.description}")


def use_prompt_template(manager: PromptLibraryManager, identifier: str, guard: PIIGuard = None):
    """Interactively fill template variables and submit rendered prompt to Ollama."""
    if not identifier.strip():
        print("\nAssistant: Usage: /use <template_name>")
        return
    tpl = manager.get_template(identifier)
    if tpl is None:
        print(f"\nAssistant: Template '{identifier}' not found. Type '/prompts' to see available templates.")
        return

    print(f"\nUsing template: {tpl.name} [{tpl.category}]")
    values = {}
    for var in tpl.variables:
        name = str(var["name"])
        default = var["default"]
        if default is not None:
            raw = input(f"  {name} [default: {default}]: ").strip()
            values[name] = raw if raw else default
        else:
            while True:
                raw = input(f"  {name} (required): ").strip()
                if raw.lower() == "/cancel":
                    print("\nAssistant: Cancelled template.")
                    return
                if raw:
                    values[name] = raw
                    break
                print("  Value is required (or type '/cancel').")

    rendered = tpl.render(values)
    print("\n--- Rendered Prompt ---")
    print(rendered)
    print("-----------------------")
    if guard is not None:
        rendered = apply_cli_privacy_guard(guard, rendered)
        if rendered is None:
            return
    print("\nAssistant: Thinking...")
    answer = ask_ai(rendered)
    print("\nAssistant:", answer)


def handle_route_command(args_str: str = "", *, router=None):
    """Execute a CLI ``/route`` subcommand and return formatted output."""
    mr = router or ModelRouter()
    tokens = (args_str or "").strip().split()
    subcmd = tokens[0].lower() if tokens else "rules"
def handle_usage_command(args_str: str = "", *, tracker=None):
    """Execute a CLI ``/usage`` subcommand and return the formatted summary."""
    ut = tracker or UsageTracker()
    tokens = (args_str or "").strip().split()
    subcmd = tokens[0].lower() if tokens else "today"
def handle_bookmarks_command(args_str: str = "", *, store=None):
    """Execute a CLI ``/bookmarks`` subcommand and return formatted output."""
    import shlex

    bm_store = store or BookmarkStore()
def handle_eval_command(
    args_str: str = "",
    *,
    active_model=None,
    active_persona=None,
    backend=None,
):
    """Execute a CLI ``/eval`` subcommand and return the formatted text output."""
    import shlex

    raw = (args_str or "").strip()
    try:
        tokens = [
            tok[1:-1] if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"') else tok
            for tok in shlex.split(raw, posix=(os.name != "nt"))
        ] if raw else []
    except ValueError as exc:
        return f"Bookmark argument error: {exc}"

    subcmd = tokens[0].lower() if tokens else "list"
    rest = tokens[1:] if tokens else []

    if subcmd in ("help", "-h", "--help"):
        return (
            "Usage:\n"
            "  /route [rules|status]            - Show routing status & task rules\n"
            "  /route on|off                    - Enable or disable auto-routing\n"
            "  /route set <task> <m1,m2> [fb1]  - Set preferred/fallback models for a task\n"
            "  /route test <prompt>             - Preview which model would be selected\n"
            "  /route log                       - Show recent routing decisions"
        )

    if subcmd in ("on", "enable"):
        mr.set_enabled(True)
        return "Model auto-routing enabled."

    if subcmd in ("off", "disable"):
        mr.set_enabled(False)
        return "Model auto-routing disabled."

    if subcmd == "set":
        if len(tokens) < 3:
            return f"Usage: /route set <{'|'.join(ROUTER_TASKS)}> <model1,model2> [fallback1,fallback2]"
        task = tokens[1].lower()
        pref = [m.strip() for m in tokens[2].split(",") if m.strip()]
        fb = [m.strip() for m in tokens[3].split(",") if m.strip()] if len(tokens) >= 4 else None
        try:
            rule = mr.set_rule(task, pref, fallback_models=fb)
            return f"Updated route for '{rule.task}': preferred={rule.preferred_models}, fallback={rule.fallback_models}"
        except ValueError as exc:
            return f"Route error: {exc}"

    if subcmd == "test":
        prompt = (args_str or "").strip()[len(tokens[0]):].strip()
        if not prompt:
            return "Usage: /route test <prompt>"
        dec = mr.select_model(prompt)
        return f"{dec.badge}\nReason: {dec.reason}"

    if subcmd == "log":
        history = mr.recent_decisions(limit=10)
        if not history:
            return "No routing decisions recorded yet."
        return "\n".join(f"  - {d.badge} ({d.latency_ms:.1f} ms) — {d.reason}" for d in history)

    return mr.format_rules()

    if subcmd in ("week", "weekly", "7d"):
        return ut.format_summary(days=7)

    if subcmd == "reset":
        count = ut.clear()
        return f"Cleared {count} usage record(s)."

    if subcmd == "budget":
        if len(tokens) == 1:
            b = ut.budget
            dur_s = (b.daily_duration_ms_limit / 1000.0) if b.daily_duration_ms_limit else 0
            return (
                f"Daily Soft Limits: tokens={b.daily_token_limit or 'off'}, "
                f"prompts={b.daily_prompt_limit or 'off'}, "
                f"compute={dur_s:.0f}s (warn at {b.warning_ratio * 100:.0f}%)"
            )
        try:
            tok_lim = int(tokens[1]) if len(tokens) >= 2 else ut.budget.daily_token_limit
            prm_lim = int(tokens[2]) if len(tokens) >= 3 else ut.budget.daily_prompt_limit
            dur_lim = float(tokens[3]) * 1000.0 if len(tokens) >= 4 else ut.budget.daily_duration_ms_limit
            b = ut.set_budget(
                daily_token_limit=tok_lim,
                daily_prompt_limit=prm_lim,
                daily_duration_ms_limit=dur_lim,
            )
            dur_s = (b.daily_duration_ms_limit / 1000.0) if b.daily_duration_ms_limit else 0
            return (
                f"Updated daily soft limits: tokens={b.daily_token_limit or 'off'}, "
                f"prompts={b.daily_prompt_limit or 'off'}, compute={dur_s:.0f}s."
            )
        except ValueError:
            return "Usage: /usage budget <daily_tokens> [daily_prompts] [daily_seconds]"

    return ut.format_summary(days=1)

    if subcmd == "tags":
        tags = bm_store.all_tags()
        return ("Bookmark Tags: " + ", ".join(f"#{t}" for t in tags)) if tags else "No bookmark tags yet."

    if subcmd == "pin":
        tags_val = None
        positional = []
        idx = 0
        while idx < len(rest):
            if rest[idx] == "--tags" and idx + 1 < len(rest):
                tags_val = rest[idx + 1]
                idx += 2
            else:
                positional.append(rest[idx])
                idx += 1
        if len(positional) < 3:
            return "Usage: /bookmarks pin <chat_id> <message_index> <excerpt> [--tags t1,t2]"
        chat_id = positional[0]
        try:
            msg_idx = int(positional[1])
        except ValueError:
            return "Bookmark message_index must be a non-negative integer."
        excerpt = " ".join(positional[2:])
        try:
            bm = bm_store.pin(chat_id=chat_id, message_index=msg_idx, excerpt=excerpt, tags=tags_val)
            tag_str = (" " + " ".join(f"#{t}" for t in bm.tags)) if bm.tags else ""
            return f"Pinned [{bm.id}] ({bm.chat_id} #{bm.message_index}){tag_str}: {bm.excerpt}"
        except ValueError as exc:
            return f"Bookmark error: {exc}"

    if subcmd == "unpin":
        if not rest:
            return "Usage: /bookmarks unpin <bookmark_id>"
        if bm_store.unpin(rest[0]):
            return f"Unpinned bookmark '{rest[0]}'."
        return f"Bookmark '{rest[0]}' not found."

    if subcmd != "list":
        rest = tokens

    tag_filter = None
    query_parts = []
    idx = 0
    while idx < len(rest):
        if rest[idx] == "--tag" and idx + 1 < len(rest):
            tag_filter = rest[idx + 1]
            idx += 2
        else:
            query_parts.append(rest[idx])
            idx += 1
    query = " ".join(query_parts).strip() or None
    items = bm_store.list_bookmarks(tag=tag_filter, query=query)
    if not items:
        return "No bookmarks found."
    lines = [f"Pinned Bookmarks ({len(items)}):"]
    for bm in items:
        tag_str = (" " + " ".join(f"#{t}" for t in bm.tags)) if bm.tags else ""
        lines.append(f"  - [{bm.id}] ({bm.chat_id} #{bm.message_index}){tag_str}: {bm.excerpt}")
    return "\n".join(lines)

    if subcmd == "init":
        target_path = rest[0] if rest else DEFAULT_SUITE_PATH
        try:
            saved = create_sample_suite(target_path)
            return f"Created starter eval suite with {len(DEFAULT_EVAL_CASES)} cases at '{saved}'."
        except Exception as exc:
            return f"Could not create eval suite: {exc}"

    if subcmd == "compare":
        if len(rest) < 2:
            return "Usage: /eval compare <baseline.json> <current.json>"
        try:
            baseline_report = EvalReport.load_json(rest[0])
            current_report = EvalReport.load_json(rest[1])
            return format_comparison(compare_reports(current_report, baseline_report))
        except Exception as exc:
            return f"Eval compare error: {exc}"

    # Treat `/eval suite.jsonl ...` as `/eval run suite.jsonl ...`
    if subcmd != "run":
        rest = tokens

    suite_path = None
    model_name = active_model
    baseline_path = None
    save_path = None

    idx = 0
    while idx < len(rest):
        tok = rest[idx]
        if tok in ("--model", "--baseline", "--save"):
            if idx + 1 >= len(rest):
                return f"Option '{tok}' requires a value. Run '/eval help' for usage."
            val = rest[idx + 1]
            if tok == "--model":
                model_name = val
            elif tok == "--baseline":
                baseline_path = val
            else:
                save_path = val
            idx += 2
        elif tok.startswith("--"):
            return f"Unknown option '{tok}'. Run '/eval help' for usage."
        elif suite_path is None:
            suite_path = tok
            idx += 1
        else:
            return f"Unexpected argument '{tok}'. Run '/eval help' for usage."

    try:
        if suite_path:
            cases = load_eval_cases(suite_path)
            suite_name = Path(suite_path).stem
        else:
            cases = list(DEFAULT_EVAL_CASES)
            suite_name = "default"
        if not cases:
            return "No evaluation cases found in suite."

        sys_prompt = (
            active_persona.system_prompt
            if active_persona is not None and getattr(active_persona, "system_prompt", None)
            else SYSTEM_PROMPT
        )
        persona_id = getattr(active_persona, "id", None) if active_persona is not None else None

        report = run_eval_suite(
            cases,
            model=model_name,
            system_prompt=sys_prompt,
            persona=persona_id,
            suite_name=suite_name,
            backend=backend,
            baseline=baseline_path,
            save_report_path=save_path,
        )
        output = report.format_summary()
        if save_path:
            output += f"\n\nSaved report to '{save_path}'."
        return output
    except Exception as exc:
        return f"Eval error: {exc}"


# ---------------- MAIN ASSISTANT ----------------

def run_assistant(
    model=None,
    persona_name="default",
    initial_files=None,
    prompt_manager: PromptLibraryManager = None,
    pii_guard: PIIGuard = None,
    snippet_manager: SnippetShelfManager = None,
    workspace_manager: WorkspaceManager = None,
    macro_manager: MacroManager = None,
    rag_engine: RAGEngine = None,
    chat_tree: ChatTree = None,
    workspace_root: str = None,
    memory_store: MemoryStore = None,
):
    active_persona = get_persona(persona_name)
    active_model = resolve_active_model(model or DEFAULT_MODEL)
    active_attachments: list[AttachedDocument] = []
def run_assistant(prompt_manager: PromptLibraryManager = None, pii_guard: PIIGuard = None,
                  snippet_manager: SnippetShelfManager = None,
                  workspace_manager: WorkspaceManager = None,
                  macro_manager: MacroManager = None,
                  rag_engine: RAGEngine = None,
                  chat_tree: ChatTree = None,
                  workspace_root: str = None,
                  memory_store: MemoryStore = None,
                  knowledge_graph: KnowledgeGraph = None,
                  clipboard_manager: ClipboardHistoryManager = None,
                  initial_files=None,
                  persona_name: str = None,
                  model: str = None):
    greet()
    active_persona = get_persona(persona_name) if persona_name else None
    active_model = resolve_active_model(model or DEFAULT_MODEL)
    active_attachments: list[AttachedDocument] = []
    manager = prompt_manager or PromptLibraryManager()
    guard = pii_guard or PIIGuard()
    shelf = snippet_manager or SnippetShelfManager()
    ws_manager = workspace_manager or WorkspaceManager()
    macros_mgr = macro_manager or MacroManager()
    kb = rag_engine or RAGEngine()
    tree = chat_tree or ChatTree()
    mem_store = memory_store or MemoryStore()
    kg = knowledge_graph or KnowledgeGraph()
    clip_mgr = clipboard_manager or ClipboardHistoryManager()
    kb_enabled = True
    tools_enabled = False
    last_answer = ""
    attached_doc = None
    pending_image = None
    if initial_files:
        for file_path in initial_files:
            try:
                doc = ingest_file(file_path)
                active_attachments.append(doc)
                print(f"[Attached: {doc.filename} ({doc.formatted_size})]")
            except AttachmentError as err:
                print(f"[Attachment error: {err}]")
    if active_persona and active_persona.id != "default":
        print(f"Active Persona: {active_persona.display_label} (temp: {active_persona.temperature})")

    def cli_tool_approval(tool_name, args, is_read_only):
        kind = "read-only" if is_read_only else "EXECUTION"
        raw = input(
            f"\n[Tool Approval - {kind}] Run '{tool_name}' with {args}? "
            "(A)pprove once / (R)ead-only session / (D)eny [D]: "
        ).strip().lower()
        if raw in ("r", "ro", "read", "readonly"):
            return "allow_read_only"
        if raw in ("a", "y", "yes", "approve"):
            return "allow_once"
        return "deny"

    tool_loop = ToolAgentLoop(
        workspace_root=workspace_root or ".",
        approval_cb=cli_tool_approval,
        mcp_manager=MCPServerManager(),
    )

    while True:
        model_part = f" ({active_model})" if active_model != DEFAULT_MODEL else ""
        attach_part = f" [{len(active_attachments)} attached]" if active_attachments else ""
        prompt_prefix = f"\nYou{model_part}{attach_part}: "
        user_input = input(prompt_prefix).strip()

        if not user_input:
            continue

        command = user_input.lower()

        # Exit
        if command in ["bye", "exit", "quit", "goodbye"]:
            print("\nAssistant: Goodbye! Have a great day.")
            break

        # Structured Response Extractor
        elif command == "/extract" or command.startswith("/extract "):
            print("\n" + handle_extract_command(user_input[8:].strip(), last_answer))
        # Usage Dashboard
        elif command == "/stats" or command.startswith("/stats "):
            print("\n" + handle_stats_command(user_input[6:].strip()))
        # Batch File Processor
        elif command == "/batch" or command.startswith("/batch "):
            print("\n" + handle_batch_command(
                user_input[6:].strip(),
                ask_fn=lambda p: ask_ai(p, persona=active_persona, model=model),
            ))
        # Local MCP Servers
        elif command == "/mcp" or command.startswith("/mcp "):
            print("\n" + handle_mcp_command(user_input[4:].strip()))
        # Context Budget Breakdown
        elif command == "/context":
            win = get_model_context_window(active_model)
            mem_ctx = mem_store.format_context("") if mem_store else ""
            packed = pack_context(SYSTEM_PROMPT, tree.active_messages(), memory=mem_ctx, max_tokens=win)
            print("\n" + format_context_budget(packed["budget"]))
        # Security & Audit
        elif command == "/security" or command.startswith("/security "):
            print("\n" + handle_security_command(user_input[9:].strip(), guard=guard))

        # Help
        elif command == "help":
            show_help()

        # Privacy Guard
        elif command == "/privacy" or command.startswith("/privacy "):
            arg = user_input[8:].strip().lower()
            if not arg:
                print(f"\n[Privacy Guard] Current mode: {guard.mode} (options: {', '.join(GUARD_MODES)})")
            elif arg in GUARD_MODES:
                guard.set_mode(arg)
                print(f"\n[Privacy Guard] Mode set to: {guard.mode}")
            else:
                print(f"\n[Privacy Guard] Unknown mode '{arg}'. Use: {', '.join(GUARD_MODES)}")

        # Prompt Library
        elif command == "/prompts" or command.startswith("/prompts "):
            list_prompts(manager, user_input[8:].strip())

        elif command == "/use" or command.startswith("/use "):
            use_prompt_template(manager, user_input[4:].strip(), guard=guard)

        # Snippet Shelf
        elif command == "/snippets" or command.startswith("/snippets "):
            q = user_input[9:].strip()
            items = shelf.list_snippets(query=q)
            if not items:
                print("\n[Snippet Shelf] No snippets saved yet.")
            else:
                print("\nSaved Snippets:")
                for s in items:
                    pin = "[PIN] " if s.pinned else ""
                    tags = (" #" + " #".join(s.tags)) if s.tags else ""
                    print(f"  - {pin}{s.title} [{s.language}]{tags}")

        elif command == "/snippet save" or command.startswith("/snippet save "):
            raw_content = user_input[13:].strip() or last_answer
            if not raw_content:
                print("\n[Snippet Shelf] Nothing to save yet. Provide text or ask a question first.")
            else:
                snip = shelf.pin_from_message(raw_content)
                print(f"\n[Snippet Shelf] Saved snippet: {snip.title} [{snip.language}]")
        # Personas list
        elif command in ["personas", "/personas"]:
            print("\nAvailable Personas:")
            for p in list_personas():
                curr = " (Active)" if p.id == active_persona.id else ""
                print(f"- {p.display_label} [{p.id}] (temp: {p.temperature}){curr}")
                print(f"  {p.description}")

        # Persona switch
        elif command.startswith("persona ") or command.startswith("/persona "):
            parts = user_input.split(maxsplit=1)
            target = parts[1].strip() if len(parts) > 1 else ""
            if not target:
                print("\nAssistant: Please specify a persona name or ID, e.g. persona code")
            else:
                active_persona = get_persona(target)
                print(f"\nAssistant: Switched persona to {active_persona.display_label} (temp: {active_persona.temperature})")

        elif command in ["persona", "/persona"]:
            print(f"\nAssistant: Current persona is {active_persona.display_label} (temp: {active_persona.temperature})")
            print(f"Description: {active_persona.description}")

        # Shortcuts / Palette
        elif command in ["/shortcuts", "/palette", "shortcuts", "palette"]:
            show_shortcuts()

        # Long-Term User Memory
        elif command == "/remember" or command.startswith("/remember "):
            fact = user_input[9:].strip()
            if not fact:
                print("\n[Memory] Usage: /remember <fact>")
            else:
                try:
                    entry = mem_store.remember(fact)
                    print(f"\n[Memory] Remembered [{entry.id}]: {entry.fact}")
                except ValueError as exc:
                    print(f"\n[Memory] Blocked: {exc}")

        elif command == "/memories" or command.startswith("/memories "):
            arg = user_input[9:].strip()
            if arg.lower() in ("on", "off"):
                mem_store.set_enabled(arg.lower() == "on")
                print(f"\n[Memory] Auto-recall set to: {'on' if mem_store.enabled else 'off'}")
            else:
                items = mem_store.list_memories(query=arg or None)
                if not items:
                    print("\n[Memory] No memories stored yet.")
                else:
                    print(f"\nLong-Term Memories (enabled={'on' if mem_store.enabled else 'off'}):")
                    for m in items:
                        pin = "[PIN] " if m.pinned else ""
                        print(f"  - [{m.id}] {pin}[{m.category}] {m.fact}")

        elif command == "/forget" or command.startswith("/forget "):
            target = user_input[7:].strip()
            if not target:
                print("\n[Memory] Usage: /forget <id>")
            elif mem_store.forget(target):
                print(f"\n[Memory] Forgot '{target}'.")
            else:
                print(f"\n[Memory] Memory '{target}' not found.")

        # Concept Knowledge Graph
        elif command == "/graph" or command.startswith("/graph "):
            arg = user_input[6:].strip()
            if not arg:
                st = kg.stats()
                print(f"\n[Graph] nodes={st['nodes']}, edges={st['edges']}")
                for node in kg.search_nodes():
                    note = f" — {node.notes}" if node.notes else ""
                    print(f"  - {node.label} [{node.kind}]{note}")
            elif arg.lower().startswith("add "):
                body = arg[4:].strip()
                label, _, notes = body.partition("|")
                try:
                    n = kg.add_node(label.strip(), notes=notes.strip())
                    print(f"\n[Graph] Added node '{n.label}' ({n.id})")
                except ValueError as exc:
                    print(f"\n[Graph] Error: {exc}")
            elif arg.lower().startswith("link "):
                parts = arg[5:].strip().split()
                if len(parts) == 3:
                    try:
                        edge = kg.add_edge(parts[0], parts[2], relation=parts[1])
                        print(f"\n[Graph] Linked {edge.source} -[{edge.relation}]-> {edge.target}")
                    except Exception as exc:
                        print(f"\n[Graph] Error: {exc}")
                else:
                    print(f"\n[Graph] Usage: /graph link <source> <{'|'.join(VALID_RELATIONS)}> <target>")
            elif arg.lower().startswith("extract "):
                edges = kg.extract_from_text(arg[8:].strip())
                print(f"\n[Graph] Extracted {len(edges)} relationship(s).")
            elif arg.lower().startswith("neighbors "):
                node_q = arg[10:].strip()
                nbrs = kg.get_neighbors(node_q)
                if not nbrs:
                    print(f"\n[Graph] No neighbors found for '{node_q}'.")
                else:
                    print(f"\nNeighbors of '{node_q}':")
                    for item in nbrs:
                        arrow = "->" if item["direction"] == "out" else "<-"
                        print(f"  {arrow} [{item['relation']}] {item['node'].label}")
            elif arg.lower().startswith("path "):
                raw_p = arg[5:].strip()
                if "->" in raw_p:
                    src, dst = [x.strip() for x in raw_p.split("->", 1)]
                else:
                    parts = raw_p.split()
                    src, dst = (parts[0], parts[1]) if len(parts) == 2 else ("", "")
                hops = kg.find_path(src, dst) if (src and dst) else []
                if not hops:
                    print("\n[Graph] No path found.")
                else:
                    print("\n[Graph] Path: " + " ; ".join(f"{h['source']} -[{h['relation']}]-> {h['target']}" for h in hops))
            elif arg.lower().startswith("search "):
                matches = kg.search_nodes(arg[7:].strip())
                if not matches:
                    print("\n[Graph] No matching nodes.")
                else:
                    for n in matches:
                        print(f"  - {n.label} [{n.kind}] ({n.id})")
            elif arg.lower().startswith("del "):
                target = arg[4:].strip()
                if kg.delete_node(target):
                    print(f"\n[Graph] Deleted node '{target}'.")
                else:
                    print(f"\n[Graph] Node '{target}' not found.")
            else:
                print("\n[Graph] Usage: /graph [add <label>|link <src> <rel> <dst>|extract <text>|neighbors <node>|path <src> -> <dst>|search <q>|del <node>]")

        # Smart Clipboard History
        elif command == "/clip" or command.startswith("/clip "):
            arg = user_input[5:].strip()
            if not arg:
                items = clip_mgr.list_items()
                if not items:
                    print("\n[Clipboard] History is empty.")
                else:
                    print("\nClipboard History:")
                    for it in items:
                        pin = "[PIN] " if it.pinned else ""
                        prev = it.text.replace("\n", " ")[:70]
                        print(f"  - [{it.id}] {pin}{prev}")
            elif arg.lower().startswith("add "):
                added = clip_mgr.add(arg[4:].strip(), source="cli")
                if added:
                    print(f"\n[Clipboard] Saved [{added.id}]")
            elif arg.lower().startswith("search "):
                matches = clip_mgr.list_items(query=arg[7:].strip())
                if not matches:
                    print("\n[Clipboard] No matching items.")
                else:
                    for it in matches:
                        pin = "[PIN] " if it.pinned else ""
                        print(f"  - [{it.id}] {pin}{it.text.replace(chr(10), ' ')[:70]}")
            elif arg.lower().startswith("pin "):
                try:
                    toggled = clip_mgr.toggle_pin(arg[4:].strip())
                    print(f"\n[Clipboard] {'Pinned' if toggled.pinned else 'Unpinned'} [{toggled.id}]")
                except KeyError as exc:
                    print(f"\n[Clipboard] Error: {exc}")
            elif arg.lower() == "clear":
                removed = clip_mgr.clear(keep_pinned=True)
                print(f"\n[Clipboard] Cleared {removed} unpinned item(s).")
            else:
                found = clip_mgr.get_item(arg)
                if found:
                    print(f"\n[Clipboard] {found.text}")
                else:
                    print("\n[Clipboard] Usage: /clip [add <text>|search <q>|pin <id>|clear|<id>]")

        # Tool Sandbox Toggle
        elif command == "/tools" or command.startswith("/tools "):
            arg = user_input[6:].strip().lower()
            if not arg:
                print(f"\n[Tools] Workspace tool loop is {'on' if tools_enabled else 'off'}.")
            elif arg in ("on", "off"):
                tools_enabled = arg == "on"
                tool_loop.allow_read_only_session = False
                print(f"\n[Tools] Workspace tool loop set to: {'on' if tools_enabled else 'off'}.")
            else:
                print("\n[Tools] Usage: /tools <on|off>")

        # Vision / Multimodal Image Attachment
        elif command == "/image" or command.startswith("/image "):
            arg = user_input[6:].strip()
            if not arg:
                print("\n[Vision] Usage: /image <path_to_png_jpg_webp> (or '/image clear')")
            elif arg.lower() == "clear":
                pending_image = None
                print("\n[Vision] Cleared attached image.")
            else:
                try:
                    pending_image = load_image_file(arg)
                    kb_size = max(1, pending_image.byte_size // 1024)
                    print(f"\n[Vision] Attached '{pending_image.filename}' ({pending_image.mime_type}, {kb_size} KB)")
                    route = resolve_vision_model(ws_manager.get_active_profile().default_model)
                    if route.get("warning"):
                        print(f"[Vision] Notice: {route['warning']}")
                except Exception as exc:
                    print(f"\n[Vision] Error: {exc}")

        # Conversation Branching
        elif command == "/branches":
            items = tree.list_branches()
            if not items:
                print("\n[Branches] Conversation tree is empty.")
            else:
                print("\nConversation Branches:")
                for item in items:
                    indent = "  " * item["depth"]
                    mark = "*" if item["active"] else " "
                    sib = f" ({item['sibling']})" if item["has_siblings"] else ""
                    print(f"  {mark} {indent}[{item['id']}] {item['role']}{sib}: {item['preview']}")

        elif command == "/fork" or command.startswith("/fork "):
            target = user_input[5:].strip() or tree.active_leaf_id()
            if not target:
                print("\n[Branches] Nothing to fork yet.")
            else:
                try:
                    node = tree.fork_at(target)
                    print(f"\n[Branches] Forked after [{node.id}] ({node.role}). Next prompt creates a new branch.")
                except KeyError:
                    print(f"\n[Branches] Node '{target}' not found.")

        elif command == "/checkout" or command.startswith("/checkout "):
            target = user_input[9:].strip()
            if not target:
                print("\n[Branches] Usage: /checkout <node_id>")
            else:
                try:
                    path = tree.checkout(target)
                    print(f"\n[Branches] Checked out [{target}] (active path depth={len(path)}).")
                except KeyError:
                    print(f"\n[Branches] Node '{target}' not found.")

        # Knowledge Base (RAG)
        elif command == "/kb" or command.startswith("/kb "):
            arg = user_input[3:].strip()
            if not arg:
                st = kb.stats()
                print(
                    f"\n[Knowledge Base] enabled={'on' if kb_enabled else 'off'}, "
                    f"files={st['files']}, chunks={st['chunks']}, "
                    f"collections={', '.join(st['collections']) or 'none'}"
                )
            elif arg.lower() in ("on", "off"):
                kb_enabled = arg.lower() == "on"
                print(f"\n[Knowledge Base] Active KB set to: {'on' if kb_enabled else 'off'}")
            elif arg.lower() == "clear" or arg.lower().startswith("clear "):
                col = arg[5:].strip() or None
                removed = kb.clear(collection=col)
                print(f"\n[Knowledge Base] Cleared {removed} chunks.")
            elif arg.lower().startswith("add "):
                target_path = arg[4:].strip()
                try:
                    res = kb.index_path_source(target_path)
                    print(
                        f"\n[Knowledge Base] Indexed {res['indexed_files']} files "
                        f"(+{res['added_chunks']} chunks, skipped {res['skipped_unchanged']}, mode={res['mode']})"
                    )
                except Exception as exc:
                    print(f"\n[Knowledge Base] Error: {exc}")
            elif arg.lower().startswith("search "):
                query_text = arg[7:].strip()
                res = kb.search(query_text)
                if not res["results"]:
                    print("\n[Knowledge Base] No matching chunks found.")
                else:
                    print(f"\n[Knowledge Base] Top results ({res['mode']}):")
                    for item in res["results"]:
                        preview = item.chunk.text.replace("\n", " ")[:90]
                        print(f"  {item.citation_id} ({item.source_label}) [{item.score}]: {preview}...")
            else:
                print("\n[Knowledge Base] Usage: /kb | /kb add <path> | /kb search <query> | /kb clear | /kb <on|off>")

        # Quick-Action Macros
        elif command == "/macros":
            print("\nQuick-Action Macros:")
            for m in macros_mgr.list_macros():
                sc = f" [{m.shortcut}]" if m.shortcut else ""
                print(f"  - {m.name}{sc} (persona={m.persona_id}, model={m.model or 'default'})")

        elif command == "/macro" or command.startswith("/macro "):
            arg = user_input[6:].strip()
            if not arg:
                print("\n[Macros] Usage: /macro <name_or_shortcut> [input text]")
                continue
            matched = macros_mgr.get_macro(arg)
            extra = ""
            if matched is None:
                # Try matching longest macro name/id/shortcut prefix followed by text
                for cand in sorted(macros_mgr.list_macros(), key=lambda x: len(x.name), reverse=True):
                    for key in (cand.name, cand.id, cand.shortcut):
                        if key and arg.lower().startswith(key.lower() + " "):
                            matched = cand
                            extra = arg[len(key):].strip()
                            break
                    if matched is not None:
                        break
            if matched is None:
                print(f"\n[Macros] Macro '{arg}' not found. Type '/macros' to list available macros.")
            else:
                rendered = matched.render(clipboard=extra, selection=extra)
                protected = apply_cli_privacy_guard(guard, rendered)
                if protected is None:
                    continue
                print(f"\n[Macros] Running '{matched.name}'...")
                answer = ask_ai(
                    protected,
                    doc_context=attached_doc.format_context(query=protected) if attached_doc else None,
                    workspace=ws_manager.get_active_profile(),
                    model_override=matched.model or None,
                )
                last_answer = answer
                print("\nAssistant:", answer)

        # Workspace Profiles
        elif command == "/workspace" or command.startswith("/workspace "):
            target = user_input[10:].strip()
            if not target:
                active = ws_manager.get_active_profile()
                print("\nWorkspace Profiles:")
                for prof in ws_manager.list_profiles():
                    mark = "*" if prof.id == active.id else " "
                    mdl = prof.default_model or "default"
                    print(f"  {mark} {prof.name} [model={mdl}, persona={prof.persona_id}, temp={prof.temperature}, ctx={prof.num_ctx}]")
            else:
                try:
                    prof = ws_manager.switch_profile(target)
                    print(f"\n[Workspace] Switched to '{prof.name}' (model={prof.default_model or 'default'}, persona={prof.persona_id}, temp={prof.temperature}, ctx={prof.num_ctx})")
                except ValueError as exc:
                    print(f"\n[Workspace] Error: {exc}")

        # Documentation / HTML Reader
        elif command == "/read" or command.startswith("/read "):
            target = user_input[5:].strip()
            if not target:
                print("\n[Doc Reader] Usage: /read <local_html_path_or_url> (or '/read clear')")
            elif target.lower() == "clear":
                attached_doc = None
                print("\n[Doc Reader] Cleared attached document context.")
            else:
                try:
                    attached_doc = read_document(target)
                    print(f"\n[Doc Reader] Loaded '{attached_doc.title}' ({len(attached_doc.chunks)} citation chunks)")
                    for ch in attached_doc.chunks[:3]:
                        preview = ch.text.replace("\n", " ")[:90]
                        print(f"  {ch.citation_id} ({ch.heading}): {preview}...")
                except Exception as exc:
                    print(f"\n[Doc Reader] Error: {exc}")

        # Time
        elif command in ["time", "what is the time", "what time is it"]:
            print("\nAssistant:", get_time())

        # Date
        elif command in ["date", "what is the date", "today's date"]:
            print("\nAssistant:", get_date())

        # Calculator
        elif command.startswith("calculate "):
            expression = user_input[10:].strip()
            print("\nAssistant:", calculate(expression))

        # List models
        elif command in ["/models", "models"]:
            print("\nAssistant: Fetching installed Ollama models...")
            models_list = fetch_local_models()
            if not models_list:
                print("No installed models found or Ollama is offline.")
            else:
                print(f"\nInstalled Models (Active: {active_model}):")
                for m in models_list:
                    star = "* " if m.name == active_model else "  "
                    print(f" {star}{m.display_name}")

        # Switch model
        elif command.startswith("/model ") or command.startswith("model ") or command.startswith("/switch "):
            parts = user_input.split(maxsplit=1)
            new_model = parts[1].strip() if len(parts) > 1 else ""
            if new_model:
                active_model = new_model
                print(f"\nAssistant: Switched active model to '{active_model}'.")
            else:
                print(f"\nAssistant: Current active model is '{active_model}'.")

        # Attach local file
        elif command.startswith("/attach ") or command.startswith("/file "):
            parts = user_input.split(maxsplit=1)
            target = parts[1].strip() if len(parts) > 1 else ""
            if not target:
                print("\nAssistant: Please provide a file path, e.g. /attach path/to/file.py")
            else:
                try:
                    doc = ingest_file(target)
                    active_attachments.append(doc)
                    print(f"\nAssistant: Attached '{doc.filename}' ({doc.formatted_size}, {doc.language}).")
                except AttachmentError as err:
                    print(f"\nAssistant: Could not attach file: {err}")

        # List attached files
        elif command in ["/files", "/attachments"]:
            if not active_attachments:
                print("\nAssistant: No files attached.")
            else:
                print("\nAttached files:")
                for idx, doc in enumerate(active_attachments, 1):
                    trunc = " (truncated)" if doc.is_truncated else ""
                    print(f"{idx}. {doc.filename} ({doc.formatted_size}, {doc.language}){trunc}")

        # Detach all attachments
        elif command in ["/detach", "/clear-attachments"]:
            count = len(active_attachments)
            active_attachments.clear()
            print(f"\nAssistant: Cleared {count} attached file(s).")

        # Search conversations
        elif command.startswith("/search"):
            query = user_input[7:].strip()
            if not query:
                print("\nAssistant: Please provide a search query, e.g. /search quicksort")
            else:
                history = _load_history()
                engine = SearchEngine(history)
                results = engine.search(query, limit=10)
                if not results:
                    print(f"\nAssistant: No matches found for '{query}'.")
                else:
                    print(f"\nAssistant: Found {len(results)} match(es) for '{query}':")
                    for idx, res in enumerate(results, 1):
                        role_tag = "User" if res.role == "user" else "JUGNU"
                        time_str = f" ({res.timestamp})" if res.timestamp else ""
                        print(f"{idx}. [{res.chat_title}]{time_str} {role_tag}: {res.snippet}")

        # List all tags across saved chats
        elif command == "/tags":
            from jugnu_core import collect_all_tags
            history = _load_history()
            tags = collect_all_tags(history)
            if not tags:
                print("\nAssistant: No tags found in saved conversations.")
            else:
                print("\nSaved Tags: " + ", ".join(f"#{t}" for t in tags))

        # Manage tags on the most recent saved conversation: /tag <add|remove|list> [tag]
        elif command == "/tag" or command.startswith("/tag "):
            from jugnu_core import add_chat_tag, remove_chat_tag, save_history as save_jugnu_history
            parts = user_input.split(maxsplit=2)
            action = parts[1].lower() if len(parts) >= 2 else "list"
            raw_tag = parts[2].strip() if len(parts) >= 3 else ""
            history = _load_history()
            if not history:
                print("\nAssistant: No saved conversation available to tag.")
            else:
                target_chat = history[-1]
                if action == "list":
                    chat_tags = target_chat.get("tags") or []
                    if chat_tags:
                        print(f"\nTags for '{target_chat.get('title', 'Chat')}': " + ", ".join(f"#{t}" for t in chat_tags))
                    else:
                        print(f"\nAssistant: No tags on '{target_chat.get('title', 'Chat')}'.")
                elif action == "add":
                    if not raw_tag:
                        print("\nAssistant: Usage: /tag add <tag_name>")
                    elif add_chat_tag(target_chat, raw_tag):
                        save_jugnu_history(history)
                        print(f"\nAssistant: Added tag #{target_chat['tags'][-1]} to '{target_chat.get('title', 'Chat')}'.")
                    else:
                        print("\nAssistant: Could not add tag (empty or already present).")
                elif action == "remove":
                    if not raw_tag:
                        print("\nAssistant: Usage: /tag remove <tag_name>")
                    elif remove_chat_tag(target_chat, raw_tag):
                        save_jugnu_history(history)
                        print(f"\nAssistant: Removed tag '{raw_tag}' from '{target_chat.get('title', 'Chat')}'.")
                    else:
                        print(f"\nAssistant: Tag '{raw_tag}' not found on '{target_chat.get('title', 'Chat')}'.")
                else:
                    print("\nAssistant: Usage: /tag <add|remove|list> [tag_name]")

        # Encrypted Backup Bundle & Sync
        elif command == "/backup" or command.startswith("/backup "):
            print("\n" + handle_backup_command(user_input[7:].strip(), base_dir=workspace_root or "."))

        # Export chat
        elif command.startswith("/export"):
            parts = user_input.split()
            history = _load_history()
            if not history:
                print("\nAssistant: No conversation history found to export.")
            else:
                fmt = "md"
                target_chat = history[-1]
                if len(parts) == 2:
                    fmt = parts[1].lower().lstrip(".")
                elif len(parts) >= 3:
                    cid = parts[1]
                    fmt = parts[2].lower().lstrip(".")
                    matched = next((c for c in history if c.get("id") == cid), None)
                    if matched:
                        target_chat = matched
                    else:
                        print(f"\nAssistant: Chat ID '{cid}' not found. Using most recent chat.")

                raw_title = target_chat.get("title", "chat")
                safe_title = "".join(c if c.isalnum() else "_" for c in raw_title).strip("_") or "chat"
                filename = f"jugnu_export_{safe_title}.{fmt}"
                try:
                    export_chat(target_chat, fmt, output_path=filename)
                    print(f"\nAssistant: Successfully exported '{target_chat.get('title')}' to '{filename}'.")
                except Exception as err:
                    print(f"\nAssistant: Export error: {err}")

        # List saved chats
        elif command in ["/chats", "/history"]:
            history = _load_history()
            if not history:
                print("\nAssistant: No saved chats.")
            else:
                print(f"\nSaved Chats ({len(history)}):")
                for idx, c in enumerate(history, 1):
                    msg_count = len(c.get("messages", []))
                    print(f"{idx}. [{c.get('id')[:8]}] {c.get('title', 'New Chat')} ({msg_count} messages)")

        # Schedule / Automation commands
        elif command.startswith("/schedule") or command.startswith("/cron") or command.startswith("schedule"):
            store = TaskStore()
            args_str = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
            subparts = args_str.split(maxsplit=1)
            subcmd = subparts[0].lower() if subparts else "list"

            if subcmd in ["list", ""]:
                tasks = store.all()
                if not tasks:
                    print("\nAssistant: No scheduled automation tasks found. Use '/schedule add' to create one.")
                else:
                    print(f"\nScheduled Tasks ({len(tasks)}):")
                    for idx, t in enumerate(tasks, 1):
                        status_mark = "● Active" if t.enabled else "⏸ Paused"
                        print(f"{idx}. [{t.id}] {t.title} ({status_mark})")
                        print(f"   Schedule: {t.cron_expression} (Next: {t.next_run or 'N/A'})")
                        print(f"   Prompt:   {t.prompt[:80]}{'…' if len(t.prompt) > 80 else ''}")
            elif subcmd == "add":
                rem = subparts[1] if len(subparts) > 1 else ""
                import shlex
                try:
                    tokens = shlex.split(rem)
                except Exception:
                    tokens = rem.split()
                if len(tokens) < 2:
                    print("\nAssistant: Usage: /schedule add \"<cron>\" \"<prompt>\" [--name \"<title>\"]")
                else:
                    cron_exp = tokens[0]
                    prompt_text = tokens[1]
                    title_text = "Scheduled Task"
                    if "--name" in tokens:
                        n_idx = tokens.index("--name")
                        if n_idx + 1 < len(tokens):
                            title_text = tokens[n_idx + 1]
                    try:
                        t = store.add(title=title_text, cron_expression=cron_exp, prompt=prompt_text, persona=active_persona.id)
                        print(f"\nAssistant: Successfully scheduled task [{t.id}] '{t.title}' for '{t.cron_expression}'.")
                    except Exception as e:
                        print(f"\nAssistant: Error scheduling task: {e}")
            elif subcmd == "run":
                target_id = subparts[1].strip() if len(subparts) > 1 else ""
                task = store.get(target_id)
                if not task:
                    all_tasks = store.all()
                    try:
                        idx = int(target_id) - 1
                        if 0 <= idx < len(all_tasks):
                            task = all_tasks[idx]
                    except ValueError:
                        pass
                if not task:
                    print(f"\nAssistant: Task '{target_id}' not found.")
                else:
                    print(f"\nAssistant: Executing scheduled task [{task.id}] '{task.title}'...")
                    answer = ask_ai(task.prompt, persona=task.persona)
                    print(f"\nResult:\n{answer}")
                    now_str = local_now().isoformat()
                    store.update(task.id, last_status="success", last_output=answer[:160], last_run=now_str)
            elif subcmd == "toggle":
                target_id = subparts[1].strip() if len(subparts) > 1 else ""
                task = store.get(target_id)
                if not task:
                    all_tasks = store.all()
                    try:
                        idx = int(target_id) - 1
                        if 0 <= idx < len(all_tasks):
                            task = all_tasks[idx]
                    except ValueError:
                        pass
                if not task:
                    print(f"\nAssistant: Task '{target_id}' not found.")
                else:
                    t = store.toggle(task.id)
                    state = "enabled" if t.enabled else "disabled"
                    print(f"\nAssistant: Task '{t.title}' is now {state}.")
            elif subcmd == "delete":
                target_id = subparts[1].strip() if len(subparts) > 1 else ""
                task = store.get(target_id)
                if not task:
                    all_tasks = store.all()
                    try:
                        idx = int(target_id) - 1
                        if 0 <= idx < len(all_tasks):
                            task = all_tasks[idx]
                    except ValueError:
                        pass
                if not task:
                    print(f"\nAssistant: Task '{target_id}' not found.")
                else:
                    store.delete(task.id)
                    print(f"\nAssistant: Deleted scheduled task [{task.id}] '{task.title}'.")
            else:
                print(f"\nAssistant: Unknown schedule action '{subcmd}'. Available: list, add, run, toggle, delete.")

        # Performance analytics
        elif command in ["/stats", "/analytics", "/metrics"]:
            print(f"\nAssistant: {session_analytics.summary()}")

        # Multi-model task-based router
        elif command == "/route" or command.startswith("/route "):
            route_args = user_input[6:].strip()
            print("\n" + handle_route_command(route_args))
        # Daily/weekly token & inference-time budget tracker
        elif command == "/usage" or command.startswith("/usage "):
            usage_args = user_input[6:].strip()
            print("\n" + handle_usage_command(usage_args))
        # Pinned / bookmarked messages
        elif command == "/bookmarks" or command.startswith("/bookmarks "):
            bm_args = user_input[10:].strip()
            print("\n" + handle_bookmarks_command(bm_args))
        # LLM quality & regression eval suite
        elif command == "/eval" or command.startswith("/eval "):
            eval_args = user_input[5:].strip()
            print(
                "\n"
                + handle_eval_command(
                    eval_args,
                    active_model=active_model,
                    active_persona=active_persona,
                )
            )

        # Memory commands
        elif command.startswith("/memory") or command.startswith("/remember") or command.startswith("/forget"):
            from memory import get_memory_store, extract_facts
            mem_store = get_memory_store()
            if command == "/memory":
                facts = mem_store.get_all_facts()
                if not facts:
                    print("\nAssistant: No memory facts stored. Use '/remember <fact>' to add one.")
                else:
                    status_text = "ENABLED" if mem_store.is_enabled() else "DISABLED"
                    print(f"\nUser Memory ({len(facts)} facts, System: {status_text}):")
                    for idx, f in enumerate(facts, 1):
                        st = "●" if f.enabled else "○"
                        print(f"{idx}. {st} [{f.category}] {f.key}: {f.value} (ID: {f.id})")
            elif command.startswith("/remember"):
                rem_text = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
                if not rem_text:
                    print("\nAssistant: Usage: /remember <fact or preference>")
                else:
                    extracted = extract_facts(rem_text)
                    if extracted:
                        cat = extracted[0]["category"]
                        k = extracted[0]["key"]
                        v = extracted[0]["value"]
                    else:
                        cat = "custom"
                        k = "User Note"
                        v = rem_text
                    new_fact = mem_store.add_fact(category=cat, key=k, value=v)
                    print(f"\nAssistant: Remembered [{new_fact.category}] '{new_fact.key}: {new_fact.value}'.")
            elif command == "/forget-all":
                mem_store.clear_all()
                print("\nAssistant: Cleared all persistent user memory.")
            elif command.startswith("/forget"):
                query = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
                if not query:
                    print("\nAssistant: Usage: /forget <fact_id or search_query>")
                else:
                    matched = mem_store.search_facts(query)
                    if not matched:
                        print(f"\nAssistant: No memory fact matching '{query}' found.")
                    else:
                        deleted = mem_store.delete_fact(matched[0].id)
                        print(f"\nAssistant: Forgot '{matched[0].key}: {matched[0].value}'.")

        # Local offline extensions and slash commands (e.g. /todo, /scratch, /digest)
        elif get_extension_manager().is_slash_command(user_input):
            reply = get_extension_manager().handle_command(user_input, context={"messages": []})
            if reply is not None:
                print(f"\nAssistant:\n{reply}")

        # RAG / Local Knowledge Base commands
        elif command.startswith("/rag") or command.startswith("rag"):
            kb = get_knowledge_base()
            args_str = user_input.split(maxsplit=1)[1].strip() if len(user_input.split(maxsplit=1)) > 1 else ""
            subparts = args_str.split(maxsplit=1)
            subcmd = subparts[0].lower() if subparts else "status"
            subarg = subparts[1].strip() if len(subparts) > 1 else ""

            if subcmd in ["status", ""]:
                print(f"\nKnowledge Base Status:")
                print(f"• Indexed Documents: {len(kb.indexed_files)}")
                print(f"• Total Chunks:     {len(kb.chunks)}")
                if kb.indexed_files:
                    print("  Files:")
                    for f in sorted(kb.indexed_files):
                        print(f"   - {f}")
            elif subcmd == "index":
                if not subarg:
                    print("\nAssistant: Usage: /rag index <folder_or_file_path>")
                elif os.path.isdir(subarg):
                    cnt = kb.add_directory(subarg, recursive=True)
                    print(f"\nAssistant: Successfully indexed directory '{subarg}' ({cnt} chunks).")
                elif os.path.isfile(subarg):
                    cnt = kb.add_file(subarg)
                    print(f"\nAssistant: Successfully indexed file '{subarg}' ({cnt} chunks).")
                else:
                    print(f"\nAssistant: Path '{subarg}' does not exist.")
            elif subcmd == "search":
                if not subarg:
                    print("\nAssistant: Usage: /rag search <query>")
                else:
                    matches = kb.query(subarg, top_k=3)
                    if not matches:
                        print(f"\nAssistant: No relevant chunks found for '{subarg}'.")
                    else:
                        print(f"\nSearch results for '{subarg}':")
                        for idx, m in enumerate(matches, 1):
                            c = m["chunk"]
                            print(f"{idx}. {c.doc_name} (RRF: {m['rrf_score']:.4f})")
                            print(f"   {c.text[:120]}...\n")
            elif subcmd == "stats":
                st = kb.get_kb_stats()
                print(
                    f"\nKnowledge Base Stats: {st['files']} file(s), {st['chunks']} chunk(s), "
                    f"{st['hashed_files']} hashed, extensions={st['extensions']}"
                )
            elif subcmd == "clear":
                kb.clear()
                print("\nAssistant: Knowledge base index cleared.")
            else:
                print(f"\nAssistant: Unknown RAG action '{subcmd}'. Available: status, stats, index, search, clear.")

        # General AI question
        else:
            protected = apply_cli_privacy_guard(guard, user_input)
            if protected is None:
                continue
            print("\nAssistant: Thinking...")
            img_list = [pending_image.base64_data] if pending_image else None
            tree.append_message("user", protected, images=img_list)
            mem_store.extract_from_text(protected)
            mem_ctx = mem_store.format_context(protected)
            ctx = attached_doc.format_context(query=protected) if attached_doc else None
            kb_ctx = kb.format_context(protected) if (kb_enabled and kb.chunks) else None
            active_ws = ws_manager.get_active_profile()
            vision_override = None
            if img_list:
                route = resolve_vision_model(active_ws.default_model)
                if route.get("ok"):
                    vision_override = route["model"]
                elif route.get("warning"):
                    print(f"[Vision] Warning: {route['warning']}")
            if tools_enabled:
                from core import build_messages as _build_msgs
                sys_p = SYSTEM_PROMPT
                if mem_ctx:
                    sys_p = f"{sys_p}\n\n{mem_ctx}"
                if kb_ctx:
                    sys_p = f"{sys_p}\n\n{kb_ctx}"
                if ctx:
                    sys_p = f"{sys_p}\n\n{ctx}"
                msgs = _build_msgs(sys_p, tree.active_messages())
                t_res = tool_loop.run(msgs, model=vision_override or active_ws.default_model or None)
                if t_res.trace:
                    print("\n[Tool Trace]")
                    for step in t_res.trace:
                        st_lbl = "APPROVED" if step.get("approved") else "DENIED"
                        print(f"  - {step['tool']} ({st_lbl})")
                answer = t_res.answer if t_res.ok else f"An error occurred: {t_res.detail}"
            else:
                answer = ask_ai(
                    protected,
                    persona=active_persona,
                    model=model,
                    attachments=active_attachments or None,
                    images=img_list,
                    doc_context=ctx,
                    workspace=active_ws,
                    model_override=vision_override,
                    kb_context=kb_ctx,
                    history_messages=tree.active_messages(),
                    memory_context=mem_ctx,
                )
            pending_image = None
            active_attachments.clear()
            tree.append_message("assistant", answer)
            last_answer = answer
            print("\nAssistant:", answer)


def handle_extract_command(raw_args: str, text: str) -> str:
    """Handle `/extract tables|checklist|code [--lang py] [--format csv|json|md] [--out <path>]`."""
    import json as _json
    import shlex

    if not text or not text.strip():
        return "No assistant reply available to extract from yet."
    tokens = [t.strip('"').strip("'") for t in shlex.split(raw_args, posix=os.name != "nt")]
    if not tokens or tokens[0].lower() not in ("tables", "checklist", "code"):
        return "Usage: /extract tables|checklist|code [--lang py] [--format csv|json|md] [--out <path>]"
    target = tokens[0].lower()
    lang, fmt, out_path = None, None, None
    i = 1
    while i < len(tokens):
        if tokens[i] == "--lang" and i + 1 < len(tokens):
            i += 1
            lang = tokens[i]
        elif tokens[i] == "--format" and i + 1 < len(tokens):
            i += 1
            fmt = tokens[i].lower()
        elif tokens[i] == "--out" and i + 1 < len(tokens):
            i += 1
            out_path = tokens[i]
        i += 1

    if target == "tables":
        tables = extract_tables(text)
        if not tables:
            return "No Markdown tables found in the last reply."
        if out_path:
            saved = export_tables(tables, out_path, fmt=fmt)
            return f"Exported {len(tables)} table(s) to '{saved}'."
        if fmt == "json":
            return _json.dumps(tables[0] if len(tables) == 1 else tables, indent=2, ensure_ascii=False)
        return tables_to_csv(tables).rstrip()

    if target == "checklist":
        items = extract_checklist(text)
        if not items:
            return "No checklist items found in the last reply."
        md = checklist_to_markdown(items)
        if out_path:
            content = _json.dumps(items, indent=2, ensure_ascii=False) if fmt == "json" else md + "\n"
            saved = _atomic_write(out_path, content)
            return f"Exported {len(items)} checklist item(s) to '{saved}'."
        return _json.dumps(items, indent=2, ensure_ascii=False) if fmt == "json" else md

    blocks = extract_code_blocks(text, language=lang)
    if not blocks:
        return f"No code blocks found" + (f" for language '{lang}'." if lang else " in the last reply.")
    if out_path:
        saved_files = save_code_blocks(blocks, out_path)
        return f"Saved {len(saved_files)} code block(s) to '{out_path}'."
    return "\n\n".join(f"# {b['filename']} ({b['language']})\n{b['code']}" for b in blocks)
def handle_stats_command(raw_args: str, tracker: UsageTracker = None, price_table=None) -> str:
    """Handle `/stats [day|week|month] [--export csv|json]` CLI command."""
    from datetime import date, timedelta

    ut = tracker or UsageTracker()
    parts = raw_args.split()
    period = "week"
    export_fmt = None
    i = 0
    while i < len(parts):
        tok = parts[i].lower()
        if tok in ("day", "week", "month"):
            period = tok
        elif tok == "--export" and i + 1 < len(parts):
            i += 1
            export_fmt = parts[i].lower()
        i += 1
    days_map = {"day": 0, "week": 6, "month": 29}
    today = date.today()
    start = today - timedelta(days=days_map[period])
    filtered = filter_by_date_range(list(ut._records), start=start, end=today)
    report = format_stats_report(filtered, period=period, price_table=price_table)
    if export_fmt:
        out_path = f"usage_export_{period}.{export_fmt}"
        saved = export_usage(filtered, out_path, price_table=price_table, fmt=export_fmt)
        report += f"\nExported to '{saved}'."
    return report
def handle_batch_command(raw_args: str, ask_fn=None) -> str:
    """Handle `/batch --files a,b --template "..." [--out report.md|json] [--max-chars N]`."""
    import shlex

    tokens = [t.strip('"').strip("'") for t in shlex.split(raw_args, posix=os.name != "nt")]
    patterns, template, out_path, max_chars = [], "", None, DEFAULT_MAX_CHARS
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok == "--files" and i + 1 < len(tokens):
            i += 1
            patterns.extend(p.strip() for p in tokens[i].split(",") if p.strip())
        elif tok == "--template" and i + 1 < len(tokens):
            i += 1
            template = tokens[i]
        elif tok == "--out" and i + 1 < len(tokens):
            i += 1
            out_path = tokens[i]
        elif tok == "--max-chars" and i + 1 < len(tokens):
            i += 1
            max_chars = max(100, int(tokens[i]))
        i += 1

    files = expand_files(patterns)
    if not files or not template:
        return 'Usage: /batch --files a.py,b.py --template "Summarize {{filename}}" [--out out.md|json]'
    fn = ask_fn or (lambda p: ask_ai(p))
    results = run_batch(files, template, fn, max_chars=max_chars)
    ok_count = sum(1 for r in results if r["status"] == "ok")
    msg = f"Batch complete: {ok_count}/{len(results)} file(s) processed."
    if out_path:
        saved = export_batch_results(results, out_path, template=template)
        msg += f" Saved to '{saved}'."
    return msg
def handle_mcp_command(raw_args: str, manager: MCPServerManager = None) -> str:
    """Handle `/mcp list|test|enable|disable [name]` CLI command."""
    mgr = manager or MCPServerManager()
    parts = raw_args.split()
    action = parts[0].lower() if parts else "list"
    if action == "list":
        servers = mgr.list_servers()
        if not servers:
            return "No MCP servers configured in mcp_servers.json."
        lines = [f"- {s.name} [{'ON' if s.enabled else 'OFF'}] {s.command} {' '.join(s.args)}".strip() for s in servers]
        return "MCP Servers:\n" + "\n".join(lines)
    if len(parts) < 2:
        return "Usage: /mcp list|test <name>|enable <name>|disable <name>"
    name = parts[1]
    if action == "test":
        ok, msg, tools = mgr.test_server(name)
        tlist = ", ".join(t.get("name", "?") for t in tools)
        return f"{'OK' if ok else 'ERR'}: {msg}" + (f" [{tlist}]" if tlist else "")
    if action in ("enable", "disable"):
        if not mgr.set_enabled(name, action == "enable"):
            return f"MCP server '{name}' not found."
        return f"MCP server '{name}' {'enabled' if action == 'enable' else 'disabled'}."
    return "Usage: /mcp list|test <name>|enable <name>|disable <name>"
def handle_backup_command(raw_args: str, base_dir: str = ".") -> str:
    """Handle `/backup export|verify|restore <path>` CLI command."""
    import getpass
    import shlex

    parts = [p.strip('"').strip("'") for p in shlex.split(raw_args, posix=os.name != "nt")]
    if len(parts) < 2 or parts[0].lower() not in ("export", "verify", "restore"):
        return (
            "Usage:\n"
            "  /backup export <file> [--stores a,b] [--password pw]\n"
            "  /backup verify <file> [--password pw]\n"
            f"  /backup restore <file> [--stores a,b] [--strategy {'|'.join(STRATEGIES)}] [--dry-run] [--password pw]"
        )
    action, path = parts[0].lower(), parts[1]
    stores, strategy, dry_run, password = None, "merge_by_timestamp", False, None
    i = 2
    while i < len(parts):
        tok = parts[i]
        if tok == "--dry-run":
            dry_run = True
        elif tok == "--stores" and i + 1 < len(parts):
            i += 1
            stores = [s for s in parts[i].split(",") if s.strip()]
        elif tok == "--strategy" and i + 1 < len(parts):
            i += 1
            strategy = parts[i]
        elif tok == "--password" and i + 1 < len(parts):
            i += 1
            password = parts[i]
        i += 1
    if password is None:
        password = getpass.getpass("Bundle passphrase: ")
    try:
        if action == "export":
            res = export_bundle(path, password, stores=stores, base_dir=base_dir)
            return f"Exported {len(res['manifest'])} store(s) to '{path}' (schema v{res['schema_version']})."
        if action == "verify":
            bundle = verify_bundle(path, password)
            return f"Verified '{path}' (schema v{bundle['schema_version']}, {len(bundle['manifest'])} store(s))."
        res = restore_bundle(path, password, stores=stores, strategy=strategy, base_dir=base_dir, dry_run=dry_run)
        t = res["totals"]
        label = "Dry-run preview" if dry_run else "Restore complete"
        return (
            f"{label} ({res['strategy']}): "
            f"+{t['added']} added, ~{t['updated']} updated, !{t['conflicts']} conflicts, ={t['kept']} kept."
        )
    except Exception as exc:
        return f"Backup error: {exc}"
def handle_security_command(raw_args: str, guard: PIIGuard = None, audit_log: SecurityAuditLog = None) -> str:
    """Handle `/security status|audit|clear` CLI command."""
    audit = audit_log or SecurityAuditLog()
    action = (raw_args.split()[0].lower() if raw_args.split() else "status")
    if action == "status":
        mode = guard.mode if guard else "unknown"
        tokens = guard.token_count if guard else 0
        counts = audit.summary()
        summary = ", ".join(f"{k}={v}" for k, v in counts.items()) or "none"
        return f"Security Status: pii_mode={mode}, active_tokens={tokens}, audit_events={len(audit.events)} ({summary})"
    if action == "audit":
        if not audit.events:
            return "Security audit log is empty."
        lines = [f"- [{e['severity']}] {e['event_type']} ({e['source']}): {e['detail']}" for e in audit.events[-20:]]
        return "Security Audit Log:\n" + "\n".join(lines)
    if action == "clear":
        audit.clear()
        if guard:
            guard.clear_tokens()
        return "Cleared security audit log and session PII tokens."
    return "Usage: /security status|audit|clear"


# ---------------- START ----------------

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="JUGNU Terminal Assistant")
    parser.add_argument("--model", type=str, default=None, help="Ollama model to use")
    parser.add_argument("--persona", default="default", help="Initial persona (default, code, creative, tutor, concise)")
    parser.add_argument("--file", "-f", action="append", help="Path to local file to attach")
    args, _ = parser.parse_known_args()
    run_assistant(model=args.model, persona_name=args.persona, initial_files=args.file)
