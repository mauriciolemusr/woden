"""v2 lane L10: the call builder and the position plan (design sections 3 and 4.1).

Read only. No module here imports an trade endpoint (place, or the dry-run check of one). `tests/test_v2_l10_*.py` checks that.
Woden supplies the judgment (side, horizon, reason, kill facts, confidence). Code supplies each number.
A missing input never stops the call: it lands in `notChecked` and prints as "not checked: <what>".
"""

MISSING = "MISSING"
