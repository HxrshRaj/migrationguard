"""SARIF 2.1.0 output is well-formed and carries CWE/OWASP metadata GitHub code scanning uses."""
from __future__ import annotations

from migrationguard.scanner.sarif import to_sarif
from migrationguard.scanner.security_rules import scan_security

SRC = (
    "import pickle, subprocess\n"
    "def a(b):\n    return pickle.loads(b)\n"
    "def c(x):\n    return subprocess.run(f'cat {x}', shell=True)\n"
)


def test_sarif_shape_and_rules():
    findings = scan_security(SRC, "app.py")
    log = to_sarif(findings)
    assert log["version"] == "2.1.0"
    run = log["runs"][0]
    assert run["tool"]["driver"]["name"] == "MigrationGuard"
    rule_ids = {r["id"] for r in run["tool"]["driver"]["rules"]}
    assert {"MG-DESER-PICKLE", "MG-CMD-SHELL-TRUE"} <= rule_ids
    # every rule carries its CWE as a tag and a security-severity GitHub understands
    for r in run["tool"]["driver"]["rules"]:
        assert any(t.startswith("CWE-") for t in r["properties"]["tags"])
        assert "security-severity" in r["properties"]


def test_sarif_results_point_at_locations():
    findings = scan_security(SRC, "app.py")
    results = to_sarif(findings)["runs"][0]["results"]
    assert len(results) == 2
    for res in results:
        loc = res["locations"][0]["physicalLocation"]
        assert loc["artifactLocation"]["uri"] == "app.py"
        assert loc["region"]["startLine"] >= 1
        assert res["level"] in {"error", "warning", "note"}
        assert res["ruleId"] in {"MG-DESER-PICKLE", "MG-CMD-SHELL-TRUE"}


def test_sarif_empty_findings_is_still_valid():
    log = to_sarif([])
    assert log["runs"][0]["results"] == []
    assert log["runs"][0]["tool"]["driver"]["rules"]  # rules table is always present
