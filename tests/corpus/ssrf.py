"""Labelled corpus for SSRF (CWE-918)."""
import urllib.request

import requests

API_BASE = "https://api.internal.example.com"


def vuln_requests_param(url):
    return requests.get(url).text


def vuln_requests_fstring(host):
    return requests.get(f"https://{host}/status").json()


def vuln_urlopen_param(target):
    return urllib.request.urlopen(target).read()


def vuln_requests_concat(user_path):
    return requests.post("http://169.254.169.254/" + user_path)


def safe_requests_literal():
    return requests.get("https://api.example.com/health").text


def safe_requests_constant_base():
    # URL is a constant joined with a literal path -> no user input
    return requests.get(API_BASE + "/version").json()
