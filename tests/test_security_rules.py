"""Per-rule unit tests for the multi-rule security scanner: each rule has at least one
true-positive case (must flag) and one false-positive control (must not flag)."""
from __future__ import annotations

from migrationguard.models import VulnClass
from migrationguard.scanner.security_rules import RULES, scan_security


def _rules(src: str) -> list[str]:
    return [f.rule_id for f in scan_security(src, "t.py")]


# --- command injection ----------------------------------------------------------

def test_shell_true_dynamic_is_flagged():
    src = "import subprocess\ndef f(x):\n    subprocess.run(f'cat {x}', shell=True)\n"
    assert _rules(src) == ["MG-CMD-SHELL-TRUE"]


def test_shell_true_literal_is_not_flagged():
    src = "import subprocess\ndef f():\n    subprocess.run('ls -la', shell=True)\n"
    assert _rules(src) == []


def test_arg_list_without_shell_is_not_flagged():
    src = "import subprocess\ndef f(x):\n    subprocess.run(['cat', x])\n"
    assert _rules(src) == []


def test_os_system_dynamic_is_flagged():
    src = "import os\ndef f(x):\n    os.system('rm ' + x)\n"
    assert _rules(src) == ["MG-CMD-OS-SYSTEM"]


# --- path traversal -------------------------------------------------------------

def test_open_fstring_is_flagged():
    src = "def f(name):\n    return open(f'/data/{name}').read()\n"
    assert _rules(src) == ["MG-PATH-OPEN"]


def test_open_literal_is_not_flagged():
    src = "def f():\n    return open('config.yaml').read()\n"
    assert _rules(src) == []


def test_open_join_of_constants_is_not_flagged():
    src = "import os\nBASE='/srv'\ndef f():\n    return open(os.path.join(BASE, 'a.txt')).read()\n"
    assert _rules(src) == []


# --- SSRF -----------------------------------------------------------------------

def test_requests_dynamic_url_is_flagged():
    src = "import requests\ndef f(u):\n    return requests.get(u)\n"
    assert _rules(src) == ["MG-SSRF-REQUEST"]


def test_requests_literal_url_is_not_flagged():
    src = "import requests\ndef f():\n    return requests.get('https://api.example.com')\n"
    assert _rules(src) == []


# --- unsafe deserialization -----------------------------------------------------

def test_pickle_loads_is_flagged():
    src = "import pickle\ndef f(b):\n    return pickle.loads(b)\n"
    assert _rules(src) == ["MG-DESER-PICKLE"]


def test_yaml_load_without_loader_is_flagged():
    src = "import yaml\ndef f(t):\n    return yaml.load(t)\n"
    assert _rules(src) == ["MG-DESER-YAML"]


def test_yaml_safe_load_is_not_flagged():
    src = "import yaml\ndef f(t):\n    return yaml.safe_load(t)\n"
    assert _rules(src) == []


def test_yaml_load_with_safeloader_is_not_flagged():
    src = "import yaml\ndef f(t):\n    return yaml.load(t, Loader=yaml.SafeLoader)\n"
    assert _rules(src) == []


# --- reflected XSS ---------------------------------------------------------------

def test_markup_dynamic_is_flagged():
    src = "from markupsafe import Markup\ndef f(x):\n    return Markup(f'<p>{x}</p>')\n"
    assert _rules(src) == ["MG-XSS-MARKUP"]


def test_markup_literal_is_not_flagged():
    src = "from markupsafe import Markup\ndef f():\n    return Markup('<p>hi</p>')\n"
    assert _rules(src) == []


def test_render_template_string_dynamic_is_flagged():
    src = "from flask import render_template_string\ndef f(x):\n    return render_template_string('<h1>'+x+'</h1>')\n"
    assert _rules(src) == ["MG-XSS-RENDER-STRING"]


# --- metadata completeness -------------------------------------------------------

def test_every_rule_has_cwe_and_owasp_metadata():
    for rule_id, meta in RULES.items():
        assert meta.rule_id == rule_id
        assert meta.cwe.startswith("CWE-")
        assert meta.owasp.startswith("A")
        assert isinstance(meta.vuln_class, VulnClass)
        assert 0.0 <= meta.confidence <= 1.0
        assert meta.help_text


def test_findings_carry_metadata_through():
    src = "import pickle\ndef f(b):\n    return pickle.loads(b)\n"
    (finding,) = scan_security(src, "t.py")
    assert finding.cwe == "CWE-502"
    assert finding.owasp.startswith("A08")
    assert finding.function == "f"
    assert finding.line == 3
