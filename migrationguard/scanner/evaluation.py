"""Measure the security scanner's precision and recall against a labelled corpus.

Ground truth is a dict of '<file>::<function>' -> rule_id (a function that must be flagged
with that rule) or 'SAFE' (a function that must not be flagged). The scanner is run over each
corpus file and its findings are matched to the labels by function name:

    TP  a labelled-vulnerable function is flagged with the expected rule
    FP  a SAFE function is flagged, OR a vulnerable function is flagged with the wrong rule
    FN  a labelled-vulnerable function is not flagged at all

precision = TP / (TP + FP)      recall = TP / (TP + FN)

This module has no test dependencies so it can also be run as a script to print the table.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from migrationguard.scanner.security_rules import scan_security


@dataclass
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if (self.tp + self.fp) else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if (self.tp + self.fn) else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if (p + r) else 0.0


@dataclass
class Evaluation:
    overall: Counts = field(default_factory=Counts)
    per_rule: dict[str, Counts] = field(default_factory=lambda: defaultdict(Counts))
    errors: list[str] = field(default_factory=list)  # mismatches, for debugging


def evaluate(corpus_dir: Path, labels: dict[str, str]) -> Evaluation:
    ev = Evaluation()
    # Group labels by file.
    by_file: dict[str, dict[str, str]] = defaultdict(dict)
    for key, expected in labels.items():
        if key.startswith("_"):
            continue
        file, func = key.split("::", 1)
        by_file[file][func] = expected

    for file, funcs in by_file.items():
        source = (corpus_dir / file).read_text(encoding="utf-8")
        findings = scan_security(source, file)
        # first finding per function (corpus has one sink per function)
        flagged: dict[str, str] = {}
        for f in findings:
            flagged.setdefault(f.function, f.rule_id)

        for func, expected in funcs.items():
            got = flagged.get(func)
            if expected == "SAFE":
                if got is None:
                    pass  # true negative (not counted in P/R, but correct)
                else:
                    ev.overall.fp += 1
                    ev.per_rule[got].fp += 1
                    ev.errors.append(f"FP: {file}::{func} flagged {got}, expected SAFE")
            else:  # a vulnerable function
                if got == expected:
                    ev.overall.tp += 1
                    ev.per_rule[expected].tp += 1
                elif got is None:
                    ev.overall.fn += 1
                    ev.per_rule[expected].fn += 1
                    ev.errors.append(f"FN: {file}::{func} not flagged, expected {expected}")
                else:  # flagged, but wrong rule: a false positive for `got`, miss for `expected`
                    ev.overall.fp += 1
                    ev.overall.fn += 1
                    ev.per_rule[got].fp += 1
                    ev.per_rule[expected].fn += 1
                    ev.errors.append(f"WRONG-RULE: {file}::{func} flagged {got}, expected {expected}")
    return ev


def format_table(ev: Evaluation) -> str:
    rows = ["| Rule | TP | FP | FN | Precision | Recall | F1 |",
            "| --- | --- | --- | --- | --- | --- | --- |"]
    for rule in sorted(ev.per_rule):
        c = ev.per_rule[rule]
        rows.append(f"| {rule} | {c.tp} | {c.fp} | {c.fn} | "
                    f"{c.precision:.2f} | {c.recall:.2f} | {c.f1:.2f} |")
    o = ev.overall
    rows.append(f"| **Overall** | {o.tp} | {o.fp} | {o.fn} | "
                f"{o.precision:.2f} | {o.recall:.2f} | {o.f1:.2f} |")
    return "\n".join(rows)


def _main() -> None:
    corpus_dir = Path(__file__).resolve().parents[2] / "tests" / "corpus"
    labels = json.loads((corpus_dir / "labels.json").read_text(encoding="utf-8"))
    ev = evaluate(corpus_dir, labels)
    print(format_table(ev))
    if ev.errors:
        print("\nMismatches:")
        for e in ev.errors:
            print("  " + e)


if __name__ == "__main__":
    _main()
