"""Zero-dependency AST mutation testing script for critical wechat-bot modules."""
from __future__ import annotations

import argparse
import ast
import copy
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TARGETS = {
    "crosscheck": (ROOT / "wxbot" / "crosscheck.py", ["tests/test_crosscheck.py"]),
    "triage": (ROOT / "wxbot" / "triage.py", ["tests/test_triage.py"]),
}

CMP_SWAPS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
}


class _NthNode(ast.NodeVisitor):
    def __init__(self, cls: type[ast.AST], target_idx: int) -> None:
        self.cls = cls
        self.target_idx = target_idx
        self.seen = 0
        self.found: ast.AST | None = None

    def generic_visit(self, node: ast.AST) -> None:
        if self.found is not None:
            return
        if isinstance(node, self.cls):
            if self.seen == self.target_idx:
                self.found = node
                return
            self.seen += 1
        super().generic_visit(node)


class _ReplaceNthUnaryNot(ast.NodeTransformer):
    def __init__(self, target_idx: int) -> None:
        self.target_idx = target_idx
        self.seen = 0

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.AST:
        node = self.generic_visit(node)  # type: ignore[assignment]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            if self.seen == self.target_idx:
                self.seen += 1
                return node.operand
            self.seen += 1
        return node


def collect_mutants(tree: ast.AST) -> list[tuple[int, str, ast.AST]]:
    mutants: list[tuple[int, str, ast.AST]] = []

    class Locator(ast.NodeVisitor):
        def __init__(self) -> None:
            self.cmp_idx = 0
            self.bool_idx = 0
            self.unary_idx = 0

        def visit_Compare(self, node: ast.Compare) -> None:
            idx = self.cmp_idx
            self.cmp_idx += 1
            for op_idx, op in enumerate(node.ops):
                if type(op) in CMP_SWAPS:
                    mut = copy.deepcopy(tree)
                    finder = _NthNode(ast.Compare, idx)
                    finder.visit(mut)
                    assert finder.found is not None
                    new_op = CMP_SWAPS[type(op)]()
                    finder.found.ops[op_idx] = new_op  # type: ignore[attr-defined]
                    mutants.append((node.lineno, f"cmp {type(op).__name__} -> {type(new_op).__name__}", mut))
            self.generic_visit(node)

        def visit_BoolOp(self, node: ast.BoolOp) -> None:
            idx = self.bool_idx
            self.bool_idx += 1
            mut = copy.deepcopy(tree)
            finder = _NthNode(ast.BoolOp, idx)
            finder.visit(mut)
            assert finder.found is not None
            new_op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            finder.found.op = new_op  # type: ignore[attr-defined]
            mutants.append((node.lineno, f"bool {type(node.op).__name__} -> {type(new_op).__name__}", mut))
            self.generic_visit(node)

        def visit_UnaryOp(self, node: ast.UnaryOp) -> None:
            if isinstance(node.op, ast.Not):
                idx = self.unary_idx
                self.unary_idx += 1
                mut = copy.deepcopy(tree)
                _ReplaceNthUnaryNot(idx).visit(mut)
                mutants.append((node.lineno, "drop unary not", mut))
            self.generic_visit(node)

    Locator().visit(tree)
    return mutants


def mutate_target(name: str, timeout_s: float = 15.0) -> tuple[int, int, list[tuple[int, str]]]:
    target, tests = TARGETS[name]
    rel = target.relative_to(ROOT)
    tree = ast.parse(target.read_text(encoding="utf-8"))
    mutants = collect_mutants(tree)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp) / "repo"
        shutil.copytree(ROOT / "wxbot", tmp_root / "wxbot", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(ROOT / "tests", tmp_root / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        if (ROOT / "qa").exists():
            shutil.copytree(ROOT / "qa", tmp_root / "qa")
        if (ROOT / "eval").exists():
            shutil.copytree(ROOT / "eval", tmp_root / "eval")
        copy_target = tmp_root / rel

        env = os.environ.copy()
        env["PYTHONPATH"] = str(tmp_root)

        killed = 0
        survived: list[tuple[int, str]] = []
        for lineno, desc, mut_tree in mutants:
            ast.fix_missing_locations(mut_tree)
            copy_target.write_text(ast.unparse(mut_tree) + "\n", encoding="utf-8")
            try:
                res = subprocess.run(
                    [sys.executable, "-m", "pytest", "-q", "-x", *tests],
                    cwd=tmp_root,
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
                if res.returncode != 0:
                    killed += 1
                else:
                    survived.append((lineno, desc))
            except subprocess.TimeoutExpired:
                killed += 1
    return killed, len(mutants), survived


def main() -> None:
    p = argparse.ArgumentParser(description="Run AST mutation check on wechat-bot modules")
    p.add_argument("--targets", nargs="+", choices=list(TARGETS), default=list(TARGETS))
    args = p.parse_args()
    for name in args.targets:
        killed, total, survived = mutate_target(name)
        pct = (100.0 * killed / total) if total else 100.0
        print(f"[{name}] {killed}/{total} killed ({pct:.1f}%), {len(survived)} survived")
        for lineno, desc in survived[:15]:
            print(f"  SURVIVED line {lineno}: {desc}")


if __name__ == "__main__":
    main()
