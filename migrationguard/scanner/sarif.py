"""SARIF 2.1.0 output for the security scanner, so findings surface in GitHub code scanning.

`to_sarif` turns a list of SecurityFinding into a SARIF log: one `rule` per MG rule (with its
CWE as a tag and a help string), and one `result` per finding, each anchored to a file, line
and column. Upload the file with github/codeql-action/upload-sarif to populate the Security tab.
"""
from __future__ import annotations

import json
from collections.abc import Iterable

from migrationguard.models import SecurityFinding
from migrationguard.scanner.security_rules import RULES

SARIF_VERSION = "2.1.0"
SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

# SARIF level per confidence band; GitHub shows these as the alert severity.
_LEVEL_FOR_CONFIDENCE = [(0.85, "error"), (0.6, "warning")]


def _level(confidence: float) -> str:
    for threshold, level in _LEVEL_FOR_CONFIDENCE:
        if confidence >= threshold:
            return level
    return "note"


def _rules_table() -> list[dict]:
    rules = []
    for meta in RULES.values():
        rules.append(
            {
                "id": meta.rule_id,
                "name": meta.vuln_class.value,
                "shortDescription": {"text": meta.help_text.split(".")[0] + "."},
                "fullDescription": {"text": meta.help_text},
                "helpUri": f"https://cwe.mitre.org/data/definitions/{meta.cwe.split('-')[1]}.html",
                "defaultConfiguration": {"level": _level(meta.confidence)},
                "properties": {
                    "tags": ["security", meta.vuln_class.value, meta.cwe, meta.owasp],
                    "cwe": meta.cwe,
                    "owasp": meta.owasp,
                    "security-severity": f"{meta.confidence * 10:.1f}",
                },
            }
        )
    return rules


def _result(finding: SecurityFinding) -> dict:
    return {
        "ruleId": finding.rule_id,
        "level": _level(finding.confidence),
        "message": {"text": f"{finding.message} ({finding.cwe}, {finding.owasp})"},
        "locations": [
            {
                "physicalLocation": {
                    "artifactLocation": {"uri": finding.file},
                    "region": {
                        "startLine": max(1, finding.line),
                        "startColumn": max(1, finding.column + 1),
                        "snippet": {"text": finding.code_snippet},
                    },
                }
            }
        ],
        "properties": {"confidence": finding.confidence},
    }


def to_sarif(findings: Iterable[SecurityFinding], tool_version: str = "0.1.0") -> dict:
    """Build a SARIF 2.1.0 log object for the given findings."""
    return {
        "$schema": SARIF_SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "MigrationGuard",
                        "informationUri": "https://github.com/HxrshRaj/migrationguard",
                        "version": tool_version,
                        "rules": _rules_table(),
                    }
                },
                "results": [_result(f) for f in findings],
            }
        ],
    }


def to_sarif_json(findings: Iterable[SecurityFinding], tool_version: str = "0.1.0") -> str:
    return json.dumps(to_sarif(findings, tool_version), indent=2)
