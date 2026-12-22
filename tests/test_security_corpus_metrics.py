"""Measured precision/recall of the security scanner on the labelled corpus.

Locks the corpus result so a regression in a rule shows up as a failing metric, and pins the
two documented limitations (a conservative false positive, a dataflow false negative) so they
stay visible rather than silently drifting. See migrationguard/scanner/evaluation.py.
"""
from __future__ import annotations

import json
from pathlib import Path

from migrationguard.scanner.evaluation import evaluate

CORPUS = Path(__file__).parent / "corpus"
LABELS = json.loads((CORPUS / "labels.json").read_text(encoding="utf-8"))


def test_corpus_precision_and_recall_meet_thresholds():
    ev = evaluate(CORPUS, LABELS)
    assert ev.overall.tp == 18, ev.errors
    assert ev.overall.precision >= 0.85, ev.errors
    assert ev.overall.recall >= 0.90, ev.errors


def test_each_rule_has_at_least_one_true_positive():
    ev = evaluate(CORPUS, LABELS)
    expected_rules = {v for k, v in LABELS.items() if not k.startswith("_") and v != "SAFE"}
    for rule in expected_rules:
        assert ev.per_rule[rule].tp >= 1, f"{rule} has no true positive in the corpus"


def test_documented_limitations_are_stable():
    """The two known weaknesses are real and measured, not hidden."""
    ev = evaluate(CORPUS, LABELS)
    # exactly the conservative over-flags we documented (no dataflow / constant propagation)
    fp_funcs = {e.split("::")[1].split(" ")[0] for e in ev.errors if e.startswith("FP:")}
    assert fp_funcs == {"safe_const_var", "safe_validated_path"}, ev.errors
    # the one dataflow-blind miss (shell=True hidden in **kwargs)
    fn_funcs = {e.split("::")[1].split(" ")[0] for e in ev.errors if e.startswith("FN:")}
    assert fn_funcs == {"vuln_shell_via_kwargs"}, ev.errors
