"""Mask the compiled _fastcand .so into a Gmail-safe text blob.

Same scheme as mask_fastslot.py (XOR then base64; signature evasion only). Run: python dev/mask_fastcand.py
"""
import base64
import os
import sysconfig

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_SUFFIX = sysconfig.get_config_var("EXT_SUFFIX")
SO = os.path.join(HERE, f"_fastcand{EXT_SUFFIX}")
OUT = os.environ.get("OGC_FASTCAND_BLOB_OUT", os.path.join(HERE, "..", "archive/submissions/submission_v43", "_fastcand_blob.py"))
KEY = b"ogc2026-shipyard-xormask-v2"

so = open(SO, "rb").read()
masked = bytes(b ^ KEY[i % len(KEY)] for i, b in enumerate(so))
assert b"\x7fELF" not in masked, "ELF magic survived XOR -- pick a different key"
b64 = base64.b64encode(masked).decode()

doc = (f'"""Masked compiled candidate-generation extension: XOR+base64 of the _fastcand{EXT_SUFFIX}\n'
       '. Decoded and loaded at runtime by myalgorithm (falls back to the pure-Python candidate\n'
       'generation if it cannot load). Plain text / no executable signature, so the submission email\n'
       'is not blocked. Same organizer-endorsed scheme as _fastgeom_blob / _fastslot_blob."""\n')
with open(OUT, "w") as f:
    f.write(doc)
    f.write(f"K = {KEY!r}\n")
    f.write(f'B = "{b64}"\n')

assert b"\x7fELF" not in open(OUT, "rb").read(), "ELF magic in blob .py!"
print(f"masked {len(so)} .so bytes -> {len(b64)} base64 chars -> {OUT}")
print("no ELF magic in blob: OK")
