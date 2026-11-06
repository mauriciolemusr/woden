"""Shared path to the Woden profile scripts (not in git). Tests skip when the folder is missing."""
import os
import pathlib

import pytest

SCRIPTS = pathlib.Path(os.environ.get(
    "WODEN_SCRIPTS", r"C:\Users\you\AppData\Local\hermes\profiles\woden\scripts"))


def need(name):
    p = SCRIPTS / name
    if not p.exists():
        pytest.skip(f"{p} not found")
    return p
