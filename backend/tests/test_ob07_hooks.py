from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOKS_JSON = REPO_ROOT / ".agents" / "hooks.json"
PRE_TOOL_GUARD = REPO_ROOT / ".agents" / "hooks" / "pre-tool-guard.mjs"
STOP_VERIFY = REPO_ROOT / ".agents" / "hooks" / "stop-verify.mjs"
AST_GUARD = REPO_ROOT / ".agents" / "hooks" / "ast_guard.py"


def _run_pre_tool(tool_name: str, args: dict[str, object], *, extra_env: dict[str, str] | None = None) -> dict[str, object]:
    env = dict(os.environ)
    env.pop("KAIRO_ALLOW_ENGINE_EDIT", None)
    env.pop("KAIRO_ALLOW_FORCE_PUSH", None)
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        ["node", str(PRE_TOOL_GUARD)],
        input=json.dumps({"toolCall": {"name": tool_name, "args": args}}),
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return dict(json.loads(proc.stdout))


def test_hooks_json_schema_and_no_bom() -> None:
    raw = HOOKS_JSON.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    data = json.loads(raw.decode("utf-8"))
    assert "kairo-safety-guard" in data
    assert "kairo-stop-verifier" in data

    pre = data["kairo-safety-guard"]["PreToolUse"]
    assert isinstance(pre, list) and len(pre) == 1
    assert "matcher" in pre[0]
    assert isinstance(pre[0]["hooks"], list) and len(pre[0]["hooks"]) == 1
    assert pre[0]["hooks"][0]["type"] == "command"

    stop = data["kairo-stop-verifier"]["Stop"]
    assert isinstance(stop, list) and len(stop) == 1
    assert stop[0]["type"] == "command"


def test_pre_tool_guard_denies_dangerous_commands_and_engine_edits() -> None:
    assert _run_pre_tool("run_command", {"CommandLine": "rm -rf ./backend"})["decision"] == "deny"
    assert _run_pre_tool("run_command", {"CommandLine": "DROP TABLE public.kairo_paper_ledger;"})["decision"] == "deny"
    assert _run_pre_tool("run_command", {"CommandLine": "git push --force origin master"})["decision"] == "deny"
    assert _run_pre_tool("run_command", {"CommandLine": "Set-Content -Path foo.json -Value '{}' -Encoding UTF8"})["decision"] == "deny"
    assert (
        _run_pre_tool(
            "edit_file",
            {"Path": r"c:\Users\watch\OneDrive\Desktop\Kairo\backend\app\engine\risk_gate.py"},
        )["decision"]
        == "deny"
    )
    assert (
        _run_pre_tool(
            "mcp_agy-fast_fast_apply_edits",
            {"edits": [{"path": "backend/app/engine/universe_data.py"}]},
        )["decision"]
        == "deny"
    )


def test_pre_tool_guard_allows_safe_calls_and_explicit_override() -> None:
    assert (
        _run_pre_tool(
            "edit_file",
            {"Path": "backend/app/engine/risk_gate.py"},
            extra_env={"KAIRO_ALLOW_ENGINE_EDIT": "1"},
        )["decision"]
        == "allow"
    )
    assert (
        _run_pre_tool(
            "run_command",
            {"CommandLine": "uv run --directory backend --python-preference only-system python -m pytest"},
        )["decision"]
        == "allow"
    )
    assert _run_pre_tool("edit_file", {"Path": "backend/scripts/foo.py"})["decision"] == "allow"


def test_ast_guard_catches_skips_reward_hacking_bom_and_emoji(tmp_path: Path) -> None:
    bad_skip = tmp_path / "test_skip.py"
    bad_skip.write_text(
        "import pytest\n@pytest.mark.skip(reason='nope')\ndef test_a():\n    assert 1 == 1\n",
        encoding="utf-8",
    )
    res_skip = subprocess.run(
        [sys.executable, str(AST_GUARD), "--file", str(bad_skip)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_skip.returncode == 1
    assert any(v["kind"] == "test_skip_decorator" for v in json.loads(res_skip.stdout)["violations"])

    bad_call = tmp_path / "test_call.py"
    bad_call.write_text(
        "import pytest\ndef test_b():\n    pytest.skip('skip')\n",
        encoding="utf-8",
    )
    res_call = subprocess.run(
        [sys.executable, str(AST_GUARD), "--file", str(bad_call)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_call.returncode == 1
    assert any(v["kind"] == "test_skip_call" for v in json.loads(res_call.stdout)["violations"])

    bad_trivial = tmp_path / "test_trivial.py"
    bad_trivial.write_text(
        "def test_fake():\n    assert True\n",
        encoding="utf-8",
    )
    res_trivial = subprocess.run(
        [sys.executable, str(AST_GUARD), "--file", str(bad_trivial)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_trivial.returncode == 1
    assert any(v["kind"] == "reward_hacking_test" for v in json.loads(res_trivial.stdout)["violations"])

    bad_bom_emoji = tmp_path / "test_bom.py"
    bad_bom_emoji.write_bytes(b"\xef\xbb\xbfdef test_ok():\n    # \xf0\x9f\x9a\x80\n    assert 2 == 2\n")
    res_hygiene = subprocess.run(
        [sys.executable, str(AST_GUARD), "--file", str(bad_bom_emoji)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_hygiene.returncode == 1
    kinds = {v["kind"] for v in json.loads(res_hygiene.stdout)["violations"]}
    assert "utf8_bom" in kinds
    assert "emoji_forbidden" in kinds

    good_file = tmp_path / "test_good.py"
    good_file.write_text("def test_clean():\n    assert 2 + 2 == 4\n", encoding="utf-8")
    res_good = subprocess.run(
        [sys.executable, str(AST_GUARD), "--file", str(good_file)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_good.returncode == 0
    assert json.loads(res_good.stdout)["ok"] is True


def test_stop_verify_loop_and_cancel_guards() -> None:
    cont = subprocess.run(
        ["node", str(STOP_VERIFY)],
        input=json.dumps({"continuationActive": True, "terminationReason": "NO_TOOL_CALL"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(cont.stdout)["decision"] == "allow"

    canceled = subprocess.run(
        ["node", str(STOP_VERIFY)],
        input=json.dumps({"continuationActive": False, "terminationReason": "USER_CANCELED"}),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(canceled.stdout)["decision"] == "allow"
