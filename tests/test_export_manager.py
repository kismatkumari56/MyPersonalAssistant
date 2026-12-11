"""Offline unit tests for export_manager.py."""

import json

import pytest

import export_manager


@pytest.fixture
def sample_chat():
    return {
        "id": "chat-123",
        "title": "Python <Asyncio>",
        "messages": [
            {
                "role": "user",
                "content": "Explain **asyncio** using `<code>`.",
                "time": "10:00 AM",
            },
            {
                "role": "assistant",
                "content": "```python\nprint('<hello>')\n```\n\nThat is `<safe>`.",
                "time": "10:01 AM",
                "is_error": True,
            },
        ],
    }


def test_markdown_export_standard_formatting(sample_chat):
    output = export_manager.export_to_markdown(sample_chat)

    assert output.startswith("---\n")
    assert 'title: "Python <Asyncio>"' in output
    assert 'chat_id: "chat-123"' in output
    assert "turns: 2" in output
    assert "# Python <Asyncio>" in output
    assert "### You • *10:00 AM*" in output
    assert "Explain **asyncio** using `<code>`." in output
    assert "### JUGNU ⚠️ [Error] • *10:01 AM*" in output


def test_json_export_adds_metadata_without_mutating_chat(sample_chat):
    original = json.loads(json.dumps(sample_chat))

    output = export_manager.export_to_json(sample_chat)
    payload = json.loads(output)

    assert payload["id"] == "chat-123"
    assert payload["title"] == "Python <Asyncio>"
    assert payload["messages"] == sample_chat["messages"]
    assert payload["_export_metadata"]["version"] == "1.0"
    assert payload["_export_metadata"]["generator"] == "JUGNU"
    assert "exported_at" in payload["_export_metadata"]
    assert sample_chat == original
    assert "_export_metadata" not in sample_chat


def test_text_export_standard_formatting(sample_chat):
    output = export_manager.export_to_text(sample_chat)

    assert "JUGNU CHAT TRANSCRIPT: Python <Asyncio>" in output
    assert "[You] (10:00 AM):" in output
    assert "Explain **asyncio** using `<code>`." in output
    assert "[JUGNU] (10:01 AM):" in output
    assert "-" * 40 in output


def test_html_export_escapes_title_and_message_and_formats_code(sample_chat):
    output = export_manager.export_to_html(sample_chat, dark_mode=True)

    assert "<!DOCTYPE html>" in output
    assert 'data-theme="dark"' in output
    assert "<title>Python &lt;Asyncio&gt; - JUGNU Transcript</title>" in output
    assert "<h1>Python &lt;Asyncio&gt;</h1>" in output
    assert "&lt;code&gt;" in output
    assert "&lt;hello&gt;" in output
    assert '<pre><code class="language-python">' in output
    assert '<span class="badge error-badge">Error</span>' in output


def test_dispatcher_supports_aliases_and_dark_mode(sample_chat):
    assert "# Python <Asyncio>" in export_manager.export_chat(sample_chat, ".markdown")
    assert 'data-theme="dark"' in export_manager.export_chat(sample_chat, "html", dark_mode=True)
    assert "[You]" in export_manager.export_chat(sample_chat, "text")
    assert json.loads(export_manager.export_chat(sample_chat, ".JSON"))["id"] == "chat-123"


@pytest.mark.parametrize("format_name", ["csv", "", "xml"])
def test_dispatcher_rejects_unsupported_format(sample_chat, format_name):
    with pytest.raises(ValueError, match="Unsupported export format"):
        export_manager.export_chat(sample_chat, format_name)


def test_dispatcher_exports_pdf_bytes(sample_chat):
    pdf_bytes = export_manager.export_chat(sample_chat, "pdf")

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")


def test_dispatcher_exports_pdf_file(sample_chat, tmp_path):
    output_path = tmp_path / "nested" / "conversation.pdf"

    returned = export_manager.export_chat(sample_chat, "pdf", output_path)

    assert returned == str(output_path)
    assert output_path.is_file()
    assert output_path.read_bytes().startswith(b"%PDF-")


@pytest.mark.parametrize(
    ("function", "suffix"),
    [
        (export_manager.export_to_markdown, ".md"),
        (export_manager.export_to_text, ".txt"),
        (export_manager.export_to_json, ".json"),
        (export_manager.export_to_html, ".html"),
    ],
)
def test_export_writes_nested_tmp_path(function, suffix, sample_chat, tmp_path):
    output_path = tmp_path / "nested" / "exports" / f"conversation{suffix}"

    returned = function(sample_chat, output_path)

    assert returned == str(output_path)
    assert output_path.is_file()
    assert output_path.stat().st_size > 0


def test_export_dispatcher_writes_requested_file(sample_chat, tmp_path):
    output_path = tmp_path / "chat.json"

    returned = export_manager.export_chat(sample_chat, "json", output_path)

    assert returned == str(output_path)
    assert json.loads(output_path.read_text(encoding="utf-8"))["title"] == "Python <Asyncio>"


def test_missing_fields_use_defaults():
    chat = {}

    markdown = export_manager.export_to_markdown(chat)
    text = export_manager.export_to_text(chat)
    html_output = export_manager.export_to_html(chat)

    assert "title: \"New Chat\"" in markdown
    assert "turns: 0" in markdown
    assert "JUGNU CHAT TRANSCRIPT: New Chat" in text
    assert "No messages in this chat." in html_output


def test_empty_values_and_missing_message_fields_are_safe():
    chat = {
        "title": None,
        "messages": [
            {"role": "user", "content": None},
            {"role": "assistant", "time": "12:30 PM"},
        ],
    }

    markdown = export_manager.export_to_markdown(chat)
    text = export_manager.export_to_text(chat)
    html_output = export_manager.export_to_html(chat)

    assert "# New Chat" in markdown
    assert "### You" in markdown
    assert "### JUGNU • *12:30 PM*" in markdown
    assert "[You]:" in text
    assert "[JUGNU] (12:30 PM):" in text
    assert "No messages in this chat." not in html_output


def test_html_content_handles_empty_and_malformed_code_blocks():
    assert export_manager._format_html_content("") == ""
    assert export_manager._format_html_content(None) == ""

    formatted = export_manager._format_html_content("**bold** and `code` & <tag>")
    assert "<strong>bold</strong>" in formatted
    assert "<code>code</code>" in formatted
    assert "&lt;tag&gt;" in formatted
    assert "&amp;" in formatted


def test_invalid_chat_container_is_rejected():
    with pytest.raises(TypeError, match="chat must be a dictionary"):
        export_manager.export_to_markdown([])


def test_invalid_messages_container_is_rejected():
    with pytest.raises(TypeError, match="messages must be a list"):
        export_manager.export_to_text({"messages": None})


def test_invalid_message_entry_is_rejected():
    with pytest.raises(TypeError, match="message at index 0 must be a dictionary"):
        export_manager.export_to_json({"messages": ["not a message"]})
