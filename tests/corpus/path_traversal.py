"""Labelled corpus for path traversal (CWE-22)."""
import os

UPLOAD_DIR = "/srv/uploads"


def vuln_open_fstring(filename):
    with open(f"/srv/uploads/{filename}") as fh:
        return fh.read()


def vuln_open_join_user(filename):
    with open(os.path.join(UPLOAD_DIR, filename)) as fh:
        return fh.read()


def vuln_open_concat(name):
    return open("/var/data/" + name).read()


def safe_open_literal():
    with open("config.yaml") as fh:
        return fh.read()


def safe_open_join_constants():
    # both components are constants -> safe
    with open(os.path.join(UPLOAD_DIR, "index.html")) as fh:
        return fh.read()


def safe_validated_path(filename):
    # The path is normalised and confirmed to stay within UPLOAD_DIR before opening, so
    # traversal is already prevented. The scanner has no dataflow and sees only open(Name),
    # so it over-flags. Expected: SAFE -> a measured FALSE POSITIVE (conservative over-flag).
    resolved = os.path.abspath(os.path.join(UPLOAD_DIR, filename))
    if not resolved.startswith(UPLOAD_DIR + os.sep):
        raise ValueError("path escapes upload dir")
    with open(resolved) as fh:
        return fh.read()
