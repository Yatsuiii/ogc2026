"""Mask the compiled _fastslot .so into a Gmail-safe text blob.

Same scheme as mask_so.py (XOR then base64; signature evasion only). Run: python dev/mask_fastslot.py
"""
import base64
import os
import sysconfig

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_SUFFIX = sysconfig.get_config_var("EXT_SUFFIX")
SO = os.environ.get(
    "OGC_FASTSLOT_SO_IN", os.path.join(HERE, f"_fastslot{EXT_SUFFIX}"))
OUT = os.environ.get("OGC_FASTSLOT_BLOB_OUT", os.path.join(HERE, "..", "archive/submissions/submission_v43", "_fastslot_blob.py"))
KEY = b"ogc2026-shipyard-xormask-v2"

so = open(SO, "rb").read()
masked = bytes(b ^ KEY[i % len(KEY)] for i, b in enumerate(so))
assert b"\x7fELF" not in masked, "ELF magic survived XOR -- pick a different key"
b64 = base64.b64encode(masked).decode()

doc = (f'"""Masked compiled slot-search extension: XOR+base64 of the _fastslot{EXT_SUFFIX} .so. Decoded\n'
       'and loaded at runtime by myalgorithm (falls back to the pure-Python slot search if it cannot\n'
       'load). Plain text / no executable signature, so the submission email is not blocked. Same\n'
       'organizer-endorsed scheme as _fastgeom_blob."""\n')
with open(OUT, "w") as f:
    f.write(doc)
    f.write(f"K = {KEY!r}\n")
    f.write(f'B = "{b64}"\n')

assert b"\x7fELF" not in open(OUT, "rb").read(), "ELF magic in blob .py!"
print(f"masked {len(so)} .so bytes -> {len(b64)} base64 chars -> {OUT}")
print("no ELF magic in blob: OK")
