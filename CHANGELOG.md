# Improvement Changelog

Entries are in build order. Each is tied to evidence produced by actually running the system, not to a plan.

## 1. Baseline scanner + fixgen: AST pattern matching + template rewrite

Detector walks every `execute()`/`executemany()` call via `ast`, classifies the query-building expression (f-string / `%`-format / concatenation / untraceable), and the baseline fixer mechanically rewrites what it can prove is safe to rewrite.

**Evidence:** against the demo app's 7 findings, the baseline fixer succeeds on 5 and correctly declines the other 2 with a stated reason each (`out/baseline/report.html`, "What we're not confident about" section). Zero false positives on the two already-safe negative-control functions (`tests/test_scanner.py::test_no_false_positives_on_already_safe_functions`).

## 2. Bug found and fixed: quoted placeholders produced invalid SQL

First version of the query-expression analyzer replaced each interpolated value with `?` in place, without touching the surrounding literal text. For a pattern like `f"WHERE name = '{name}'"`, that produced `"WHERE name = '?'"` — a `?` **inside** single quotes, which sqlite3 parses as the two-character string literal `?`, not a bind placeholder. Every fixed function using this shape would have silently returned zero rows for every input.

**Evidence:** caught during manual smoke-testing before any test existed for it — `generate_fix()`'s output on `find_user_by_name` printed `"...name = '?'"` verbatim. Fixed by rewriting the analyzer to build (literal, param) segments and only strip a `'` when it sits on **both** sides of a placeholder; when a quote sits on only one side (discovered on `search_users_by_email_domain`'s `LIKE '%' + domain` pattern — a wildcard baked into the SQL text), the analyzer now correctly reports the shape as recognized-but-unfixable-by-template rather than guessing. `tests/test_queryexpr.py::test_fstring_with_quoted_placeholder_strips_quotes` and `::test_concat_with_asymmetric_quote_is_recognized_but_unfixable` pin both behaviors down.

## 3. Verifier core wired end to end: harness + diff engine + baseline curated tests

**Evidence:** first full baseline run: 125 test cases across the 5 fixable findings, 92 identical, 0 cosmetic, 33 breaking — every breaking case traced (by input) to a SQL metacharacter, matching the intended "the fix changes behavior on adversarial input, not ordinary input" story. `search_users_by_email_domain` and `list_active_users_over_age` correctly produced no verification result at all, since no fix exists yet to verify against.

## 4. Verifier's own test suite

32 tests: diff-engine classification (table-driven, every case category), DB isolation between calls, a seeded-bug catch on an ordinary benign input (not just adversarial ones, to rule out confusing "intended security divergence" with "real regression"), and a no-false-positive control comparing two behaviorally identical implementations written two different ways.

**Evidence:** `pytest -q` → 32 passed, ~1.5s.

## 5. Advanced (Hypothesis) test generation wired in

## 6. Bug found and fixed: `from __future__ import annotations` silently broke type-aware generation

`testgen.param_types()` originally read `inspect.Parameter.annotation` directly and checked `annotation is int`. The demo module uses `from __future__ import annotations` (PEP 563), which turns every annotation into an unevaluated string at runtime — so `annotation` was the string `"int"`, and `annotation is int` was `False` for every single parameter, including genuinely `int`-typed ones. Every parameter silently fell back to the adversarial-string strategy.

**Evidence:** before the fix, advanced-mode verification of `list_active_users_over_age(conn, min_age: int, role: str)` reported **71 out of 71 cases as BREAKING** — including cases that manual testing confirmed behave identically (e.g. `(20, "admin")`). A 100% divergence rate on a correct fix was the tell. Fixed by switching to `typing.get_type_hints()`, which resolves PEP 563 string annotations back to real types via the function's own `__globals__`. After the fix, the same function reports a mix of identical and breaking cases (roughly half and half, consistent with `role` being the parameter that actually carries risk) — matching manual spot-checks exactly.

This is entry 6 rather than a footnote on entry 5 deliberately: it's a more serious bug than #2 — it didn't crash or error, it silently produced a plausible-looking but wrong report. Nothing about the pipeline's control flow signaled failure; only the report's own numbers, read skeptically, did.

## 7. Advanced scanner explanation + LLM fixer + trajectory disclosure

`fixgen/advanced.py` escalates only the findings the baseline template declines (2 of 7 in the demo), rather than re-running every finding through the model — cheaper and more deterministic where a mechanical rewrite is already provably correct, while still reaching 7/7 fixed overall. Every LLM call, real or fake, is logged to `trajectories.jsonl` by one shared client wrapper (`migrationguard/llm.py`), so disclosure can't be accidentally incomplete.

**Evidence:** `migrationguard scan --mode advanced --fake-llm` completes end to end with a deterministic stand-in client (no API key required) — 7/7 findings fixed, 540 total test cases across all seven, `trajectories.jsonl` populated and tagged `model="fake-llm-client"` so a dry run is never mistaken for real Claude output.

## 8. Report generator

Single self-contained HTML file, no CDN dependency. Executive summary, per-finding cards, a "what we're not confident about" section driven by fix success and confidence thresholds, and — per finding — the smallest input Hypothesis found that diverges, plus a heuristic (baseline) or LLM-written (advanced) interpretation of whether each divergence looks like the intended fix or a possible regression.

---

## Improvement pass (post-submission hardening, Aug 29 2026)

Entries below were made in a second pass over the original submission. The
goal was to close the widest "toy demo vs. real tool" gaps without
destabilising the verifier core or the reproduction numbers above.

## 9. `str.format()` added as a fourth detected pattern

The scanner scoped four string-formatting shapes for this migration class
(f-string, `%`-format, concatenation, `str.format()`) but only shipped
three; `"... {} ...".format(x)` was recognised as risky only accidentally,
via the `UNTRACEABLE` catch-all, with no dedicated classification and no
template fix. `queryexpr._analyze_format()` now parses the format template
with `string.Formatter().parse()`, maps every field (`{}`, `{0}`, `{name}`)
back to its `.format()` argument in *placeholder* order, and feeds the
result through the same `(literal, param)` segment machinery the other
three patterns use — so the quote-stripping fix from entry #2 and the
asymmetric-quote refusal both apply to `str.format()` for free.

**Evidence:** 14 new tests. `tests/test_queryexpr.py` pins down 12 shapes:
auto-numbered, manual-numbered (including out-of-order fields, where the
bind order must follow the SQL text and not the arg list —
`test_format_method_manual_numbering_binds_in_template_order`), keyword
fields, and five distinct *recognised-but-not-mechanically-fixable* cases
(format spec `{0:d}`, conversion `{!r}`, mixed auto/manual numbering,
`LIKE '%{}'` asymmetric quoting, arg-count mismatch) that come back
classified as `format_method` with `parameterized_sql=None` rather than
silently mis-rewritten. `tests/test_scanner.py` and
`tests/test_fixgen_baseline.py` confirm the pattern is wired end to end
(canned explanation + confidence, no `KeyError`) and that a two-field
`str.format()` query is rewritten to `WHERE name = ? AND role = ?` with
the quotes stripped and no `'?'` left behind.

This capability is covered by unit tests rather than by an 8th function in
`demo/legacy_app.py`: keeping the bundled demo at exactly 7 findings keeps
every number in `README.md` and `REPRODUCTION.md` (and entries #1–#8
above) accurate as-written. The tradeoff is that `--mode advanced` on the
demo app doesn't exercise `str.format()` end to end; the analyzer and the
fixer are exercised directly instead.

## 10. `--path`: scan any file or directory, not just the bundled demo

The CLI hard-coded `migrationguard/demo/legacy_app.py`. It now takes
`--path` (a file or a directory walked recursively for `.py` files, with
`__pycache__` / `.venv` / `build` / etc. skipped). Findings, fixes, and
verifications from every file aggregate into one `RunReport` and one
`report.html`. Finding ids are disambiguated by file path when more than
one file is scanned, so two files with a `lookup()` at the same line
don't collide. Unreadable and non-Python-3 files are logged and skipped
rather than aborting the run.

Behavioral verification still only runs for the bundled demo. This is a
real limitation, not an oversight: `verifier/harness.py` seeds an
in-memory SQLite database from `demo/fixtures.py`, so it can only
*exercise* functions that expect that exact schema. For findings outside
the demo, the report shows the finding and the proposed fix and states
plainly, in "What we're not confident about", that it was not verified
("N finding(s) outside the bundled demo app were scanned and
fix-generated but not behaviourally verified"). Verifying arbitrary code
needs a per-project fixtures provider — a clear next design step, out of
scope here.

**Evidence:** `tests/test_cli_path.py` — 6 tests via `click.testing.CliRunner`:
the no-`--path` default still prints the exact
`Scanned migrationguard/demo/legacy_app.py: 7 finding(s), 5 auto-fixed.`
line REPRODUCTION.md documents; a two-file directory aggregates to 2
findings with an empty `verifications` map and the unverified note
present; same-name/same-line functions in two files get distinct
`file::id` keys; a directory whose only file is already-parameterised
produces `0 finding(s)` and a report containing "No risky SQL
construction patterns were found"; a syntactically broken file alongside
a good one is skipped, not fatal.

## 11. Real per-run LLM cost estimate

`trajectories.jsonl` already recorded `input_tokens` / `output_tokens`
per call; nothing added them up. `migrationguard/cost.py` now totals them
and multiplies by a published per-million-token rate (a hand-entered
constant, `PRICES`, sourced from Anthropic's pricing page and dated in
the module docstring — the one thing here that can silently go stale).
The CLI's final line gains an `LLM cost: ~$X over N priced call(s) (…
tokens)` summary for real advanced-mode runs; `run.jsonl` gets the same
as a structured record. Unknown models are surfaced ("no rate on file
for …") instead of being silently priced at zero.

Baseline mode and `--fake-llm` make no billable calls, so `cost.is_billable`
is false for them and the CLI output is byte-for-byte unchanged — the
`--fake-llm` client is counted but explicitly free.

**Evidence:** `tests/test_cost.py` — 5 tests: a missing/empty file is
zero cost and not billable; `fake-llm-client` entries are counted but
never billable (so 4a's output stays identical); a hand-computed
1M-input + 0.5M-output total matches `usd` exactly against the rate in
`PRICES`; an unrecognised model lands in `unpriced_models` and shows "no
rate on file" rather than $0.00; malformed JSONL lines are skipped.

**The advanced-mode cost/latency numbers in this repo are still from the
`--fake-llm` dry run** — no `ANTHROPIC_API_KEY` was available in the
environment this pass ran in. `REPRODUCTION.md` §4b now states exactly
which command produces the real numbers and which fields to read.

## 12. Retry / backoff and honest failure handling around real Claude calls

Before: one `RateLimitError` or dropped connection during a real
advanced-mode run raised straight out of `AnthropicLLMClient.complete()`
and aborted the entire scan — after however many findings had already
been processed and paid for. `trajectories.jsonl` would end mid-run with
no indication why.

Now `complete()` wraps the call in bounded exponential backoff with
jitter (`max_attempts=5`, on top of the SDK's own retries), classifying
each exception as *retry* (connection error, timeout, 408/409/429/5xx/529),
*degrade* (a non-retryable 4xx like a malformed request), or *raise* (an
auth / permission error — nothing downstream will work, so fail fast with
`LLMCallError`). A call that exhausts its retries **degrades that one
finding** instead of crashing: it records the reason in
`client.failures`, writes a trajectory entry whose `response` is
`<CALL FAILED after N attempt(s) -- ...>` (so the disclosure file shows
the gap), and returns `""`. The existing call sites already handle an
empty response — `scanner/explain.py` falls back to the canned
explanation and confidence, `fixgen/advanced.py` reports the finding as
not-auto-fixed, `verifier/rationale.py` falls back to the baseline
heuristic — and the CLI adds a run-level note to the report's "What we're
not confident about" section listing every degraded call.

**Evidence:** `tests/test_llm_retry.py` — 5 tests with an injected fake
transport (no network, no key): succeeds on the 3rd attempt after 2
transient failures with exactly 2 backoff sleeps and a clean trajectory
line; caps at `max_attempts` calls then returns `""` with the failure
recorded and a `<CALL FAILED ...>` trajectory line; a non-retryable
verdict degrades on the first attempt with zero sleeps; an auth verdict
raises `LLMCallError` on the first attempt; and `_classify()` maps real
`anthropic.APITimeoutError` / `RateLimitError` / `InternalServerError` /
`BadRequestError` / `AuthenticationError` instances to
retry / retry / retry / degrade / raise respectively.

## 13. Wider edge-case coverage: curated inputs, source shapes, empty runs

The curated adversarial-string list in `verifier/testgen.py` grew from 20
to 27, adding seven axes it was missing: the SQL quote-escaping sequence
`''`, a bare `?` (bind-placeholder confusion), `{}` and `%s`
(format-token confusion, so a `str.format` / `%`-format fix that leaked a
brace or token would be caught), the `NULL` keyword, a quote-free boolean
expression (`5 > 3 OR 1=1`), and a `\r\n` CRLF (the list previously only
had a bare `\n`). These are applied per parameter exactly as before, so
the baseline demo run's deterministic counts moved together:
**125 → 167 test cases, 92 → 129 identical, 33 → 38 breaking**
(0 cosmetic throughout). Most of the new strings have no way to break out
of a quoted context, so they land as *identical* — which is the point:
they widen the "provably unchanged" evidence, not just the divergence
count. `REPRODUCTION.md` §3 updated to the new numbers.

Coverage added for source *shapes* the analyzer always handled but had no
explicit test for: triple-quoted f-strings, implicitly-concatenated
multi-line f-string parts (Python fuses them into one `JoinedStr`), and a
risky `executemany()` call. Plus the two awkward run states: a scan that
finds nothing (`0 finding(s)`, and the report shows "No risky SQL
construction patterns were found" rather than an empty section or a
crash) and a run-level caveat with no per-finding fix failure behind it.

**Evidence:** +12 tests. `tests/test_queryexpr.py` (+2: triple-quoted,
implicit concat), `tests/test_scanner.py` (+2: `executemany`,
triple-quoted end to end), `tests/test_testgen.py` (new, 3: curated-list
shape + no-dupes + a guaranteed-non-matching input verified `identical`
with `[] == []`), `tests/test_report_generator.py` (new, 3: empty
`RunReport` renders, run-level notes surface, the expectedness heuristic).
Full suite: 72 passed.

## 14. Lint, type-check, CI, license

`ruff` and `mypy` added as dev dependencies and **run to green**, not
just configured:

- `ruff check .` — `E/F/I/B/UP/SIM/C4`. 37 findings auto-fixed
  (`timezone.utc` → `datetime.UTC`, `Optional[X]` → `X | None`,
  `typing.Callable` → `collections.abc.Callable`, unsorted imports,
  unused test imports); the two that weren't are handled honestly rather
  than suppressed blindly — `zip(..., strict=True)` where lengths are
  already checked equal, and a per-file ignore for
  `demo/legacy_app.py`'s deliberately bad `% `-formatted SQL (that string
  formatting *is* the code under test). `UP042` (`StrEnum`) is ignored
  project-wide: the `class X(str, Enum)` form is deliberate.
- `mypy` (`check_untyped_defs`, `no_implicit_optional`) — 16 errors
  surfaced, all fixed at the source: a real latent one (a second
  `_find_execute_call_at_line` result used without its `None` guard in
  `fixgen/baseline.py`, now `assert`-documented), a heterogeneous
  `Segment` tuple alias pinned to `tuple[str, Any]` with a comment
  explaining why, `state: dict[str, str | None]` in `runner.py`, an
  `LLMClient | None` annotation plus `assert llm is not None` at the two
  advanced-only call sites, and one narrowly-scoped `# type: ignore` on a
  Hypothesis `exclude_categories` kwarg the stub over-constrains. The
  config is pragmatic by intent (documented in `pyproject.toml`): check
  what's annotated, don't demand annotations everywhere.

`.github/workflows/ci.yml` runs lint + type-check + tests on push and PR
across Python 3.11 and 3.12. `LICENSE` added (MIT); `pyproject.toml`
gains `authors`, `license`, `readme`, `keywords`, `classifiers`.

A grep for stray `print(` across `migrationguard/` came back clean — the
only hit is the word "print()" inside a docstring; all user-facing output
already goes through `click.echo` (the CLI summary) or the structured
`run.jsonl` logger.

**Evidence:** `ruff check .` → "All checks passed!"; `mypy` → "Success:
no issues found in 25 source files"; `pytest -q` → 72 passed. No
behavioural test change — this entry is hygiene, and the autofixes are
covered by the existing suite staying green.

## 15. Clean-room reproduction pass + doc reconciliation

Ran `REPRODUCTION.md` end to end from a fresh `git clone` into a new
`venv` (Python 3.11.9, Windows):

| Step | Guide says | Actual |
|---|---|---|
| `pytest -q` | 72 passed | 72 passed |
| `ruff check .` | passes | "All checks passed!" |
| `mypy` | passes | "Success: no issues found in 25 source files" |
| baseline scan | `7 finding(s), 5 auto-fixed`; report 167 / 129 / 0 / 38 | exact match |
| advanced `--fake-llm` | `7 finding(s), 7 auto-fixed` | exact match |

Fixes from what didn't match:

- `REPRODUCTION.md` §0 listed exact patch versions (`Python 3.11.15`,
  `pytest 9.1.1`, …) that no longer resolve — and `pytest 9.1.1` never
  could, since `pyproject.toml` pins `pytest<9`. §0 now shows the versions
  this pass actually resolved and states that the `pyproject` ranges, not
  the patch numbers, are the contract.
- Added a Windows long-path caveat: `anthropic`'s deeply-nested files
  overflow `MAX_PATH` when the clone sits under a long parent directory
  (hit this during the pass); documented the workaround.
- `pytest` count / runtime and the baseline `125 / 92 / 33` → `167 / 129
  / 38` change were already reconciled in entries 10 and 13; this pass
  confirmed the numbers on a clean checkout.

Also added `VIDEO_SCRIPT.md` — a timestamped ≤5:00 storyboard (0:45
problem / 1:35 baseline + report / 1:35 advanced + diff / 0:45
changelog + hot take) with copy-paste-exact commands and the specific
`report.html` sections to point at, plus a no-API-key fallback path.

---

## 16. `string.Template` added as a fifth detected pattern

*Drafted by the LatentStack coding agent (`gemini/gemini-3.1-pro` via the LatentStack gateway), on a scoped task; reviewed, tidied, and verified here before merge — one dead `try/except` and a committed runner-config file with a secret were removed, see below.*

`string.Template("... $name ...").substitute(name=x)` / `.safe_substitute(...)` is a real, if less common, string-formatted-SQL shape — the scanner previously only caught it as the `UNTRACEABLE` catch-all. `queryexpr._analyze_template()` now walks `string.Template.pattern` over a literal template, maps each `$name` / `${name}` field back to its `substitute()` keyword argument in *placeholder* order, and feeds the result through the same `(literal, param)` segment machinery as the other four patterns — so the quote-stripping fix (entry #2) and the asymmetric-quote refusal apply for free. Recognised-but-not-mechanically-fixable shapes (`**kwargs` splat, a positional mapping arg `.substitute(d)`, an `$identifier` with no matching kwarg, an invalid bare `$`) come back classified `template_string` with `parameterized_sql=None` rather than mis-rewritten. `PatternType.TEMPLATE_STRING` + canned explanation + 0.9 confidence wired into `models.py` / `detector.py`; demo app untouched, so all documented numbers hold.

**Review fixups before merge:** the agent's draft (a) committed `latentcode.json` — its own gateway runner config, *including the live API key and org id* — which was removed and added to `.gitignore` (the key was rotated); and (b) carried a dead `parsed = string.Template(...).pattern.findall(...)` line inside a `try/except ValueError` that can't fire (`ruff` `F841`), removed. Net logic unchanged from the agent's intent.

**Evidence:** 7 new tests — `tests/test_queryexpr.py` ×6 (quoted `$name` strips quotes, `${name}` brace form, two fields binding in *template* order not kwarg order, `.safe_substitute`, a `.substitute(d)` mapping call classified unfixable, a non-literal-template call falling through to `UNTRACEABLE`) and `tests/test_scanner.py` ×1 (end-to-end: flagged as `template_string` with explanation + confidence, no `KeyError`). Full suite: 79 passed; `ruff check .` and `mypy` clean.

## 17. `--json` and `--fail-on` for CI use

*Drafted by the LatentStack coding agent on a scoped task; reviewed and verified here — the agent's `--json` path left the console log handler attached, so stdout was polluted with `INFO` lines and wasn't parseable JSON; fixed by passing `also_console=not json_output` to `configure_logging`. A second bug surfaced later during the clean-room repro: `click.echo(str)` of the JSON crashed with `UnicodeEncodeError` when stdout was a non-UTF-8 pipe (`cp1252` on Windows) because a curated test input contains an emoji — fixed by echoing UTF-8 bytes, and pinned by `test_json_output_is_utf8_under_a_legacy_stdout_encoding` (a subprocess test that forces `PYTHONIOENCODING=cp1252`).*

The `scan` command only spoke to humans (a summary block on stdout, exit 0 always). Two flags make it CI-usable:

- `--json` — prints the full `RunReport` as indented JSON to stdout instead of the summary block, and drops the console log handler so stdout is *only* that JSON. The four artifact files (`report.html`, `run.jsonl`, `trajectories.jsonl`, `run_report.json`) are still written to `--out-dir`; the "Scanned …" line goes to `run.jsonl` only.
- `--fail-on [none|breaking]` (default `none`, unchanged behaviour) — with `breaking`, the process exits 1 after writing all artifacts if any verification has `breaking > 0`, so a behavioural divergence fails the build.

Default behaviour with neither flag is byte-for-byte unchanged.

**Evidence:** 3 new tests in `tests/test_cli_path.py` — `--json` output parses back into a `RunReport` with all 7 demo findings and contains no `Scanned …` text; `--fail-on breaking` exits 1 on the demo baseline run (which has breaking divergences) while still writing its files; `--fail-on none` (the default) exits 0. The existing `test_default_path_scans_the_demo_and_keeps_the_documented_summary` passes unchanged. `REPRODUCTION.md` gains a "4d. CI usage" section. Full suite: 82 passed; `ruff check .` and `mypy` clean.

## 18. LatentStack as a second advanced-mode provider

*Drafted by the LatentStack coding agent on a scoped task; reviewed and verified here — the agent placed this entry at the top of the changelog rather than in build order, and left `cli.py`'s import block unsorted (`ruff` `I001`); both fixed.*

`migrationguard/llm.py` had exactly one real provider (`AnthropicLLMClient`). `LatentStackLLMClient` is a second, structurally identical implementation of the `LLMClient` protocol that talks to the LatentStack gateway (`https://latentstack.dev/v1`, OpenAI-compatible Chat Completions, default model `gemini/gemini-3.1-pro`) via the `openai` SDK — same bounded exponential backoff, same retry/degrade/raise classification (mapped onto `openai`'s exception hierarchy), same `failures` list, same `<CALL FAILED …>` degradation and trajectory logging. `cli.py` gains `--provider [anthropic|latentstack]` (default `anthropic`, so nothing changes unless asked); `cost.py` gets a `gemini/gemini-3.1-pro` price row (placeholder rate, flagged `TODO`); `openai>=1.40,<2` added as a dependency.

**Not in this entry:** a live end-to-end advanced run on the gateway, and the real cost/latency numbers from it. This PR is the wiring + unit coverage only; the live run and its `trajectories.jsonl` are captured separately (see `REPRODUCTION.md` §4b).

**Evidence:** 5 new tests in `tests/test_llm_latentstack.py`, mirroring `test_llm_retry.py` against an injected fake transport (no network, no key): succeeds after transient failures with the right number of backoff sleeps and a clean trajectory line; degrades to `""` after `max_attempts` with a `<CALL FAILED …>` line and a recorded failure; a non-retryable verdict degrades on the first attempt with no sleep; an auth verdict raises `LLMCallError`; and `_classify()` maps real `openai.APITimeoutError` / `APIConnectionError` / `RateLimitError` / `InternalServerError` / `BadRequestError` / `AuthenticationError` / `PermissionDeniedError` instances to retry / retry / retry / retry / degrade / raise / raise. Full suite: 87 passed; `ruff check .` and `mypy` clean.

## 19. First real advanced-mode run — on the LatentStack gateway

The advanced-mode numbers quoted throughout this repo had, until now, all come from the `--fake-llm` dry run — no real key was available during the improvement pass. This entry replaces them with a real run: `migrationguard scan --mode advanced --provider latentstack` (from entry 18) against `gemini/gemini-3.1-pro` on the LatentStack gateway, `--max-examples 150 --seed 20260830`, on 2026-08-29.

One fix landed first: probing the gateway showed Gemini 3.1 Pro is a reasoning model that spends part of its token budget on internal reasoning before emitting any content — at the Anthropic client's `max_tokens=1536` a full-function fix rewrite came back empty. `LatentStackLLMClient`'s ceiling was raised to 4096.

**Result:** 7 findings, **7/7 auto-fixed** (5 template, 2 via the LLM fixer — `search_users_by_email_domain` and `list_active_users_over_age`, the two the template provably can't touch). 683 verification cases → **473 identical / 0 cosmetic / 210 breaking**, every breaking case on adversarial input, matching the intended story. **39 disclosed LLM calls** (7 explanation + 2 fix + 30 rationale), **0 failed or degraded**. 8,292 input + 29,894 output tokens; **~$0.31** at the placeholder rate (the token counts are exact, the rate isn't confirmed). Wall-clock **~7 min 9 s** — 4.5 s min / 10.6 s mean / 19.5 s max per call, the reasoning model being the entire cost.

**Evidence / disclosure artifacts** (committed under `artifacts/`, since `out/` is git-ignored): `trajectories-latentstack.jsonl` — the full 39-call disclosure log, every entry `"model": "gemini/gemini-3.1-pro"`, prompt + response + tokens + latency; `report-advanced-latentstack.html` — the rendered report; `run-latentstack.jsonl` — the structured stage log. `REPRODUCTION.md` §4b carries the same numbers in a table.

## 20. Multi-rule security scanner (beyond SQL injection)

Added a static, AST-only security scanner (`scanner/security_rules.py`) covering five more
classes an AI migration commonly introduces, alongside the existing SQL-injection behavioral
pipeline: command injection (CWE-78), path traversal (CWE-22), SSRF (CWE-918), unsafe
deserialization (CWE-502) and reflected XSS in Flask/Jinja (CWE-79). Each rule carries a stable
id, a CWE and an OWASP 2021 category; a new `migrationguard security` CLI command lists findings
or writes **SARIF 2.1.0** (`scanner/sarif.py`), and a CI job uploads that SARIF to GitHub code
scanning.

Every rule keeps the detector's founding principle: a sink with only literal/constant arguments
is safe and is never flagged — that is what makes precision measurable. A labelled corpus
(`tests/corpus/`, 31 functions, true-positive and false-positive controls per rule) is scored by
`scanner/evaluation.py`: **overall precision 0.90, recall 0.95, F1 0.92** (18 TP, 2 FP, 1 FN).
The non-perfect numbers are deliberate and documented: with no dataflow, the scanner over-flags a
command built from a literal-bound variable and an `open()` guarded by an `abspath`/`startswith`
check (2 FP), and misses `shell=True` hidden in `**kwargs` (1 FN). `tests/test_security_corpus_metrics.py`
pins these so they stay honest.

**Evidence:** 24 new tests (`test_security_rules.py`, `test_sarif.py`,
`test_security_corpus_metrics.py`); suite 88 → 112; `ruff` and `mypy` clean.

## Main failure mode

The severity model has exactly three verdict buckets (`identical` / `cosmetic` / `breaking`) and, deliberately, no fourth bucket for "breaking because the fix is *supposed* to change this input's behavior." That interpretation lives one layer up, in the report (a heuristic in baseline mode, an LLM sentence in advanced mode) — never inside the trusted verdict itself. On this demo's migration class that's the right call: folding "is this expected" into the ground-truth verdict would mean trusting a heuristic or a model to decide what counts as a bug, which is exactly the kind of unverifiable confidence this project exists to replace. But it does mean the report currently asks a reviewer to read two things together (the verdict, and its interpretation) rather than one, and on a migration class where divergence is never intentional, that second layer would be pure overhead rather than the load-bearing distinction it is here.

## Hot take

The more interesting failure mode this build surfaced wasn't in the *migration* being verified — it was in the verifier itself, twice (entries #2 and #6). Both bugs looked fine on a casual read of the diff. Both only surfaced because something downstream refused to accept a suspicious-looking result at face value: a test suite in one case, a report number that was too clean to be true (100% divergence) in the other. That's the actual argument for a tool like this one, applied recursively: "looks right, passes the obvious check" wasn't good enough for the AI-migrated code MigrationGuard exists to verify, and it wasn't good enough for MigrationGuard's own code either. A migration-verification tool that hasn't had its own logic held to the same standard it demands of the code it checks doesn't get to claim the standard is achievable.
