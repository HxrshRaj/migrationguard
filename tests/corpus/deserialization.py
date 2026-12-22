"""Labelled corpus for unsafe deserialization (CWE-502)."""
import json
import pickle

import yaml


def vuln_pickle_loads(data):
    return pickle.loads(data)


def vuln_pickle_load(fh):
    return pickle.load(fh)


def vuln_yaml_load(text):
    return yaml.load(text)


def vuln_yaml_load_fullloader(text):
    # FullLoader still constructs arbitrary tags -> unsafe
    return yaml.load(text, Loader=yaml.FullLoader)


def safe_json_loads(data):
    return json.loads(data)


def safe_yaml_safe_load(text):
    return yaml.safe_load(text)


def safe_yaml_safeloader(text):
    return yaml.load(text, Loader=yaml.SafeLoader)
