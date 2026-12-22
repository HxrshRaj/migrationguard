"""Multi-rule static security scanner (AST pattern matching, no LLM).

Extends MigrationGuard beyond the SQL-injection pattern to five more classes commonly
introduced during an AI-assisted migration:

    MG-CMD-*    command injection          CWE-78   A03:2021-Injection
    MG-PATH-*   path traversal             CWE-22   A01:2021-Broken Access Control
    MG-SSRF-*   server-side request forgery CWE-918  A10:2021-SSRF
    MG-DESER-*  unsafe deserialization     CWE-502  A08:2021-Software and Data Integrity Failures
    MG-XSS-*    reflected XSS (Flask/Jinja) CWE-79   A03:2021-Injection

Design principle, shared with scanner/detector.py: a call with only *literal* arguments is
safe and must never be flagged (that is what keeps precision measurable). A finding is raised
only when a dangerous sink receives a value this analyzer can see is dynamic -- an f-string,
%/str.format/Template, string concatenation, or a bare name/attribute/subscript that is not a
module-level constant. The true-positive/false-positive boundary of every rule is measured on
the labelled corpus in tests/corpus (see tests/test_security_corpus_metrics.py).
"""
from __future__ import annotations

import ast
from dataclasses import dataclass

from migrationguard.models import SecurityFinding, VulnClass


@dataclass(frozen=True)
class RuleMeta:
    rule_id: str
    vuln_class: VulnClass
    cwe: str
    owasp: str
    confidence: float
    help_text: str


# --- Rule metadata (also drives the SARIF `rules` table) ------------------------

RULES: dict[str, RuleMeta] = {
    "MG-CMD-SHELL-TRUE": RuleMeta(
        "MG-CMD-SHELL-TRUE", VulnClass.COMMAND_INJECTION, "CWE-78", "A03:2021-Injection", 0.9,
        "A subprocess call runs with shell=True and a dynamically built command. The shell "
        "interprets metacharacters (; | & $() ``), so an attacker-influenced value can run "
        "arbitrary commands. Pass a list of arguments and drop shell=True, or shlex.quote the "
        "inputs.",
    ),
    "MG-CMD-OS-SYSTEM": RuleMeta(
        "MG-CMD-OS-SYSTEM", VulnClass.COMMAND_INJECTION, "CWE-78", "A03:2021-Injection", 0.9,
        "os.system / os.popen runs its argument through the shell. Building that argument from "
        "a dynamic value allows command injection. Use subprocess.run([...]) with a list and no "
        "shell.",
    ),
    "MG-PATH-OPEN": RuleMeta(
        "MG-PATH-OPEN", VulnClass.PATH_TRAVERSAL, "CWE-22", "A01:2021-Broken Access Control", 0.8,
        "A filesystem path is built from a dynamic value and opened/sent without "
        "normalisation. A value containing '..' or an absolute path can escape the intended "
        "directory. Resolve the path and confirm it stays within a fixed base directory.",
    ),
    "MG-SSRF-REQUEST": RuleMeta(
        "MG-SSRF-REQUEST", VulnClass.SSRF, "CWE-918", "A10:2021-Server-Side Request Forgery", 0.8,
        "An outbound HTTP request is made to a dynamically built URL. If any part of the URL is "
        "attacker-influenced, it can be pointed at internal services or cloud metadata. "
        "Validate the URL against an allow-list of hosts/schemes before the request.",
    ),
    "MG-DESER-PICKLE": RuleMeta(
        "MG-DESER-PICKLE", VulnClass.UNSAFE_DESERIALIZATION, "CWE-502",
        "A08:2021-Software and Data Integrity Failures", 0.9,
        "pickle/marshal deserialization executes arbitrary objects from the byte stream. Never "
        "unpickle untrusted data; use a safe format such as JSON.",
    ),
    "MG-DESER-YAML": RuleMeta(
        "MG-DESER-YAML", VulnClass.UNSAFE_DESERIALIZATION, "CWE-502",
        "A08:2021-Software and Data Integrity Failures", 0.9,
        "yaml.load without a safe Loader can construct arbitrary Python objects, which allows "
        "code execution. Use yaml.safe_load (or Loader=yaml.SafeLoader).",
    ),
    "MG-XSS-MARKUP": RuleMeta(
        "MG-XSS-MARKUP", VulnClass.REFLECTED_XSS, "CWE-79", "A03:2021-Injection", 0.75,
        "A value is wrapped in Markup()/marked |safe, so Jinja will not escape it. If it "
        "contains user input, this is reflected XSS. Render the value through normal "
        "(auto-escaped) templating instead of marking it safe.",
    ),
    "MG-XSS-RENDER-STRING": RuleMeta(
        "MG-XSS-RENDER-STRING", VulnClass.REFLECTED_XSS, "CWE-79", "A03:2021-Injection", 0.85,
        "render_template_string is called with a dynamically built template. User input in the "
        "template string is both a server-side template injection and an XSS sink. Use a static "
        "template file and pass data as context variables.",
    ),
}


# --- Expression classification --------------------------------------------------


def _is_constant_name(node: ast.expr) -> bool:
    """A NAME we treat as a safe constant: ALL_CAPS (module-level config convention)."""
    return isinstance(node, ast.Name) and node.id.isupper()


def is_dynamic(node: ast.expr | None) -> bool:
    """True when the expression is something other than a plain safe literal/constant.

    Safe (not dynamic): string/number constants, ALL_CAPS names, and os.path.join / tuples /
    lists whose parts are all themselves safe. Everything else -- f-strings, %/format/Template,
    concatenation with a non-constant, a parameter name, an attribute, a subscript (request
    args) -- is dynamic and therefore a candidate sink argument.
    """
    if node is None:
        return False
    if isinstance(node, ast.Constant):
        return False
    if _is_constant_name(node):
        return False
    if isinstance(node, ast.JoinedStr):  # f-string
        return any(isinstance(v, ast.FormattedValue) for v in node.values)
    if isinstance(node, ast.BinOp):  # concat or %-format
        if isinstance(node.op, ast.Mod):  # "...%s..." % x
            return True
        return is_dynamic(node.left) or is_dynamic(node.right)
    if isinstance(node, (ast.List, ast.Tuple)):
        return any(is_dynamic(e) for e in node.elts)
    if isinstance(node, ast.Call):
        func = node.func
        # str.format(...) and string.Template(...).substitute(...) splice values in
        if isinstance(func, ast.Attribute) and func.attr in {"format", "substitute"}:
            return True
        # os.path.join(a, b, ...) is safe iff every component is safe
        if _dotted_name(func) in {"os.path.join", "os.path.abspath", "os.path.normpath"}:
            return any(is_dynamic(a) for a in node.args)
        # a function call result is opaque -> treat as dynamic
        return True
    # Name (parameter), Attribute (request.args), Subscript (request.args["x"]): dynamic
    return isinstance(node, (ast.Name, ast.Attribute, ast.Subscript))


def _dotted_name(node: ast.expr) -> str:
    """Best-effort dotted name for a call target, e.g. os.path.join, subprocess.run."""
    parts: list[str] = []
    cur: ast.expr | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    return ".".join(reversed(parts))


def _keyword(call: ast.Call, name: str) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == name:
            return kw.value
    return None


# --- The visitor ----------------------------------------------------------------

_SUBPROCESS_FUNCS = {
    "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
    "subprocess.Popen",
}
_HTTP_FUNCS = {
    "requests.get", "requests.post", "requests.put", "requests.delete", "requests.patch",
    "requests.head", "requests.request",
    "httpx.get", "httpx.post", "httpx.put", "httpx.delete", "httpx.request",
    "urllib.request.urlopen", "urlopen",
}


class _SecurityVisitor(ast.NodeVisitor):
    def __init__(self, source: str, file: str) -> None:
        self.source = source
        self.file = file
        self.findings: list[SecurityFinding] = []
        self._func_stack: list[str] = ["<module>"]

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._func_stack.append(node.name)
        self.generic_visit(node)
        self._func_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def _emit(self, rule_id: str, node: ast.AST) -> None:
        meta = RULES[rule_id]
        snippet = ast.get_source_segment(self.source, node) or ast.unparse(node)
        self.findings.append(
            SecurityFinding(
                rule_id=meta.rule_id,
                vuln_class=meta.vuln_class,
                cwe=meta.cwe,
                owasp=meta.owasp,
                file=self.file,
                function=self._func_stack[-1],
                line=getattr(node, "lineno", 0),
                column=getattr(node, "col_offset", 0),
                code_snippet=snippet,
                message=meta.help_text.split(".")[0] + ".",
                confidence=meta.confidence,
            )
        )

    def visit_Call(self, node: ast.Call) -> None:
        name = _dotted_name(node.func)

        # Command injection -----------------------------------------------------
        if name in _SUBPROCESS_FUNCS:
            shell = _keyword(node, "shell")
            if isinstance(shell, ast.Constant) and shell.value is True:
                cmd = node.args[0] if node.args else None
                if is_dynamic(cmd):
                    self._emit("MG-CMD-SHELL-TRUE", node)
        elif name in {"os.system", "os.popen"}:
            if node.args and is_dynamic(node.args[0]):
                self._emit("MG-CMD-OS-SYSTEM", node)

        # Path traversal --------------------------------------------------------
        elif name in {"open", "io.open"} or name.endswith("send_file"):
            if node.args and is_dynamic(node.args[0]):
                self._emit("MG-PATH-OPEN", node)

        # SSRF ------------------------------------------------------------------
        elif name in _HTTP_FUNCS:
            if node.args and is_dynamic(node.args[0]):
                self._emit("MG-SSRF-REQUEST", node)

        # Unsafe deserialization ------------------------------------------------
        elif name in {"pickle.load", "pickle.loads", "cPickle.load", "cPickle.loads",
                      "marshal.load", "marshal.loads", "dill.load", "dill.loads"}:
            self._emit("MG-DESER-PICKLE", node)
        elif name in {"yaml.load", "yaml.load_all"}:
            loader = _keyword(node, "Loader")
            if loader is None or not _is_safe_loader(loader):
                self._emit("MG-DESER-YAML", node)

        # Reflected XSS ---------------------------------------------------------
        elif name in {"Markup", "flask.Markup", "markupsafe.Markup"}:
            if node.args and is_dynamic(node.args[0]):
                self._emit("MG-XSS-MARKUP", node)
        elif (
            name == "render_template_string" or name.endswith(".render_template_string")
        ) and node.args and is_dynamic(node.args[0]):
            self._emit("MG-XSS-RENDER-STRING", node)

        self.generic_visit(node)


def _is_safe_loader(node: ast.expr) -> bool:
    dotted = _dotted_name(node)
    return dotted.split(".")[-1] in {"SafeLoader", "CSafeLoader", "BaseLoader"}


def scan_security(source: str, file: str) -> list[SecurityFinding]:
    """Scan one Python source file and return every security finding, in source order."""
    tree = ast.parse(source, filename=file)
    visitor = _SecurityVisitor(source, file)
    visitor.visit(tree)
    return sorted(visitor.findings, key=lambda f: (f.line, f.column, f.rule_id))
