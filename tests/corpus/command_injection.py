"""Labelled corpus for command injection (CWE-78). vuln_* must be flagged; safe_* must not.

Never executed -- the scanner only AST-parses this file. The imports and calls are here to
give the detector realistic sinks to match against."""
import os
import shlex
import subprocess


def vuln_shell_fstring(filename):
    return subprocess.run(f"cat {filename}", shell=True)


def vuln_shell_concat(host):
    return subprocess.call("ping -c 1 " + host, shell=True)


def vuln_os_system(user_input):
    os.system("rm -rf " + user_input)


def vuln_check_output_format(name):
    return subprocess.check_output("grep {}".format(name), shell=True)


def safe_arg_list(filename):
    # no shell, argument vector -> safe
    return subprocess.run(["cat", filename])


def safe_shell_literal():
    # shell=True but a fully static command -> nothing to inject
    return subprocess.run("ls -la /tmp", shell=True)


def safe_os_system_literal():
    os.system("clear")


def safe_quoted(user_input):
    # a list without shell is the real fix; the inner shlex.quote is a call result the
    # argument-vector form already makes safe. No shell -> no injection.
    return subprocess.run(["grep", shlex.quote(user_input), "file.txt"])


# --- Hard cases: genuine limitations of a taint-unaware matcher (counted honestly) ----

def safe_const_var():
    # The command is a local variable bound to a *literal*. It is safe, but this scanner
    # has no constant propagation and sees only a bare Name at the call site, so it
    # over-flags. Expected: SAFE -> this is a measured FALSE POSITIVE.
    cmd = "ls -la /tmp"
    return subprocess.run(cmd, shell=True)


def vuln_shell_via_kwargs(filename, opts):
    # shell=True arrives through **opts, so it is not visible as a keyword at the call
    # site. The command is clearly dynamic and injectable, but the scanner cannot see the
    # shell flag. Expected: MG-CMD-SHELL-TRUE -> this is a measured FALSE NEGATIVE.
    return subprocess.run(f"cat {filename}", **opts)
