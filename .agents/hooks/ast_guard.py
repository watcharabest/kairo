from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")
UTF8_BOM = b"\xef\xbb\xbf"
SKIP_CALL_ATTRS = frozenset({"skip", "xfail"})
SKIP_DECORATOR_SUFFIXES = (
    "pytest.mark.skip",
    "pytest.mark.skipif",
    "pytest.mark.xfail",
    "unittest.skip",
    "unittest.skipIf",
    "unittest.skipUnless",
    "mark.skip",
    "mark.skipif",
    "mark.xfail",
)
DIFF_SKIP_RE = re.compile(r"\b(pytest\.mark\.(skip|skipif|xfail)|pytest\.(skip|xfail)\s*\(|unittest\.skip)")


def _decorator_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    parts: list[str] = []
    while isinstance(target, ast.Attribute):
        parts.append(target.attr)
        target = target.value
    if isinstance(target, ast.Name):
        parts.append(target.id)
    return ".".join(reversed(parts))


def _is_trivial_test_body(body: list[ast.stmt]) -> bool:
    stmts = list(body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    if not stmts:
        return True
    if len(stmts) != 1:
        return False
    only = stmts[0]
    if isinstance(only, ast.Pass):
        return True
    if isinstance(only, ast.Return) and only.value is None:
        return True
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Constant) and only.value.value is Ellipsis:
        return True
    if isinstance(only, ast.Assert) and isinstance(only.test, ast.Constant) and only.test.value is True:
        return True
    return False


def check_engine_isolation(repo_root: Path) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    engine_dir = repo_root / "backend" / "app" / "engine"
    if not engine_dir.is_dir():
        return violations
    for py_file in sorted(engine_dir.rglob("*.py")):
        rel = str(py_file.relative_to(repo_root)).replace("\\", "/")
        try:
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            violations.append({"kind": "ast_parse_error", "file": rel, "message": str(exc)})
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if "skills_rd" in alias.name.split("."):
                        violations.append(
                            {
                                "kind": "engine_ast_isolation",
                                "file": rel,
                                "message": f"Forbidden import of skills_rd at line {node.lineno}: {alias.name}",
                            }
                        )
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if "skills_rd" in mod.split("."):
                    violations.append(
                        {
                            "kind": "engine_ast_isolation",
                            "file": rel,
                            "message": f"Forbidden import from skills_rd at line {node.lineno}: {mod}",
                        }
                    )
    return violations


def check_test_file_ast(py_file: Path, *, rel_label: str | None = None) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    label = rel_label or str(py_file).replace("\\", "/")
    try:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=label)
    except (OSError, SyntaxError, UnicodeDecodeError) as exc:
        return [{"kind": "test_parse_error", "file": label, "message": str(exc)}]

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                dec_name = _decorator_name(dec)
                if dec_name.endswith(SKIP_DECORATOR_SUFFIXES):
                    violations.append(
                        {
                            "kind": "test_skip_decorator",
                            "file": label,
                            "message": f"Forbidden skip/xfail decorator @{dec_name} on {node.name} (line {node.lineno})",
                        }
                    )
            if node.name.startswith("test_") and _is_trivial_test_body(node.body):
                violations.append(
                    {
                        "kind": "reward_hacking_test",
                        "file": label,
                        "message": f"Trivial/empty test body in {node.name} (line {node.lineno})",
                    }
                )
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if (
                isinstance(node.func.value, ast.Name)
                and node.func.value.id == "pytest"
                and node.func.attr in SKIP_CALL_ATTRS
            ):
                violations.append(
                    {
                        "kind": "test_skip_call",
                        "file": label,
                        "message": f"Forbidden pytest.{node.func.attr}() call at line {node.lineno}",
                    }
                )
    return violations


def check_file_hygiene(path: Path, *, rel_label: str | None = None) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    label = rel_label or str(path).replace("\\", "/")
    if not path.is_file():
        return violations
    try:
        raw = path.read_bytes()
    except OSError:
        return violations
    if raw.startswith(UTF8_BOM):
        violations.append({"kind": "utf8_bom", "file": label, "message": "File starts with UTF-8 BOM"})
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return violations
    if EMOJI_RE.search(text):
        violations.append({"kind": "emoji_forbidden", "file": label, "message": "File contains forbidden emoji character"})
    return violations


def _git_changed_files(repo_root: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    files: list[str] = []
    for line in proc.stdout.splitlines():
        if len(line) < 4:
            continue
        path_part = line[3:].strip()
        if " -> " in path_part:
            path_part = path_part.split(" -> ", 1)[1].strip()
        if path_part:
            files.append(path_part.replace("\\", "/"))
    return files


def check_tests_git_diff(repo_root: Path) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    proc = subprocess.run(
        ["git", "diff", "--unified=0", "--", "backend/tests/"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return violations

    current_file = ""
    removed_asserts = 0
    added_asserts = 0

    def _flush() -> None:
        nonlocal removed_asserts, added_asserts
        if current_file and removed_asserts > added_asserts:
            violations.append(
                {
                    "kind": "test_assert_removed",
                    "file": current_file,
                    "message": f"Net assertions reduced in {current_file} (removed {removed_asserts}, added {added_asserts})",
                }
            )
        removed_asserts = 0
        added_asserts = 0

    for line in proc.stdout.splitlines():
        if line.startswith("+++ b/"):
            _flush()
            current_file = line[6:].strip()
        elif line.startswith("+") and not line.startswith("+++"):
            content = line[1:]
            if DIFF_SKIP_RE.search(content):
                violations.append(
                    {
                        "kind": "diff_test_skip",
                        "file": current_file,
                        "message": f"Newly added skip/xfail in diff: {content.strip()}",
                    }
                )
            if re.match(r"^\s*assert\b", content):
                added_asserts += 1
        elif line.startswith("-") and not line.startswith("---"):
            content = line[1:]
            if re.match(r"^\s*assert\b", content):
                removed_asserts += 1
    _flush()
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kairo AST isolation, test integrity, BOM, and emoji guard.")
    parser.add_argument("--repo-root", default=".", help="Path to Kairo repository root.")
    parser.add_argument("--check-diff", action="store_true", help="Inspect changed files and git diff of backend/tests/.")
    parser.add_argument("--check-all", action="store_true", help="Check engine isolation plus changed files hygiene.")
    parser.add_argument("--file", default="", help="Check a single Python/text file for AST skips, reward-hacking, BOM, and emojis.")
    args = parser.parse_args(argv)

    repo_root = Path(args.repo_root).resolve()
    violations: list[dict[str, str]] = []

    if args.file:
        target = Path(args.file)
        if not target.is_absolute():
            target = (repo_root / target).resolve()
        if target.suffix == ".py":
            violations.extend(check_test_file_ast(target, rel_label=str(target)))
        violations.extend(check_file_hygiene(target, rel_label=str(target)))
    else:
        violations.extend(check_engine_isolation(repo_root))
        if args.check_diff or args.check_all:
            violations.extend(check_tests_git_diff(repo_root))
            for rel in _git_changed_files(repo_root):
                if rel.startswith("backend/skills_rd/output/") or rel.startswith("backend/skills_rd/cache/"):
                    continue
                fp = repo_root / rel
                if not fp.is_file():
                    continue
                if rel.startswith("backend/tests/") and rel.endswith(".py"):
                    violations.extend(check_test_file_ast(fp, rel_label=rel))
                if fp.suffix in {".py", ".ts", ".tsx", ".js", ".mjs", ".json", ".md", ".yml", ".yaml", ".sql", ".ps1"}:
                    violations.extend(check_file_hygiene(fp, rel_label=rel))

    payload: dict[str, Any] = {"ok": len(violations) == 0, "violations": violations}
    print(json.dumps(payload, indent=2))
    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
