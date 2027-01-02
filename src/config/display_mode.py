"""Resolve documented display query strings for the server and one-shot CLI."""

from urllib.parse import parse_qsl

VALID_MODES = {"live", "test", "screensaver"}


def display_mode(query):
    params = dict(parse_qsl(query, keep_blank_values=True))
    if "mode" in params:
        return params["mode"] if params["mode"] in VALID_MODES else "live"
    for mode in ("screensaver", "test"):
        if params.get(mode) == "true":
            return mode
    return "live"
