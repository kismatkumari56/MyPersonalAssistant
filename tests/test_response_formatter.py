"""Unit tests for response_formatter.py extraction pipeline and /extract CLI."""
import json
import os

from assistant import handle_extract_command
from response_formatter import (
    checklist_to_markdown,
    export_tables,
    extract_checklist,
    extract_code_blocks,
    extract_tables,
    import_checklist_to_tasks,
    save_code_blocks,
    table_to_csv,
    table_to_json,
    tables_to_csv,
)
from scheduler import TaskStore

SAMPLE_REPLY = r"""Here is the plan:

| Task | Owner | Notes |
| :--- | :---: | ---: |
| Build API | Alice | a \| b |
| Write tests | Bob |

- [x] Set up repo
  * [ ] Push PR
- [ ] Review code

### `../../evil/app.py`
```py
print("hi")
```

```python
# file: app.py
print("two")
```

```bash
echo ok
```
"""


def test_tables_escaped_pipes_uneven_rows_and_dedupe():
    tables = extract_tables(SAMPLE_REPLY)
    assert len(tables) == 1
    assert tables[0][0] == {"Task": "Build API", "Owner": "Alice", "Notes": "a | b"}
    assert tables[0][1] == {"Task": "Write tests", "Owner": "Bob", "Notes": ""}

    dup_md = "| A | A |\n| --- | --- |\n| 1 | 2 |"
    dup = extract_tables(dup_md)
    assert dup[0] == [{"A": "1", "A_2": "2"}]
    assert "Build API,Alice,a | b" in table_to_csv(tables[0])
    assert json.loads(table_to_json(tables[0])) == tables[0]
    assert tables_to_csv([dup[0], tables[0]]).count("\n\n") == 1
    assert table_to_csv([]) == ""


def test_export_tables_and_hierarchical_checklist_import(tmp_path):
    tables = extract_tables(SAMPLE_REPLY)
    csv_path = str(tmp_path / "t.csv")
    export_tables(tables, csv_path)
    assert "Build API" in open(csv_path, encoding="utf-8").read()

    items = extract_checklist(SAMPLE_REPLY)
    assert items == [
        {"done": True, "text": "Set up repo", "depth": 0},
        {"done": False, "text": "Push PR", "depth": 1},
        {"done": False, "text": "Review code", "depth": 0},
    ]
    assert checklist_to_markdown(items) == "- [x] Set up repo\n  - [ ] Push PR\n- [ ] Review code"

    store = TaskStore(filepath=str(tmp_path / "tasks.json"))
    added = import_checklist_to_tasks(items, store=store)
    assert len(added) == 2  # done item skipped by default
    assert added[0].title == "Push PR" and added[0].enabled is False


def test_code_blocks_filename_inference_and_safe_save(tmp_path):
    py_blocks = extract_code_blocks(SAMPLE_REPLY, language="python")
    assert len(py_blocks) == 2
    assert py_blocks[0]["filename"] == "app.py"  # traversal stripped
    assert py_blocks[1]["filename"] == "app.py"

    saved = save_code_blocks(py_blocks, str(tmp_path / "code"))
    names = sorted(os.path.basename(p) for p in saved)
    assert names == ["app.py", "app_2.py"]


def test_cli_extract_command(tmp_path):
    assert "No Markdown tables" in handle_extract_command("tables", "plain text")
    assert "No code blocks" in handle_extract_command("code --lang rust", SAMPLE_REPLY)
    assert "No assistant reply" in handle_extract_command("tables", "")

    out_csv = tmp_path / "out.csv"
    assert "Exported 1 table(s)" in handle_extract_command(f'tables --format csv --out "{out_csv}"', SAMPLE_REPLY)
    assert out_csv.exists()

    out_dir = tmp_path / "snippets"
    assert "Saved 2 code block(s)" in handle_extract_command(f'code --lang py --out "{out_dir}"', SAMPLE_REPLY)
    assert (out_dir / "app.py").exists()
    assert "Push PR" in handle_extract_command("checklist", SAMPLE_REPLY)
