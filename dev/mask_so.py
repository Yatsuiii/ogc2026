"""Mask the compiled _fastgeom .so into a Gmail-safe text blob.

XOR (obscures the ELF magic so no executable signature survives) then base64 (text). The result is a
plain .py with two string/bytes literals -- no ELF bytes anywhere -- so the submission email is not
blocked. myalgorithm decodes K/B back to the .so at runtime. The XOR is for signature evasion, not
secrecy. Run: python dev/mask_so.py
"""
import base64
import os
import sysconfig

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_SUFFIX = sysconfig.get_config_var("EXT_SUFFIX")
SO = os.path.join(HERE, f"_fastgeom{EXT_SUFFIX}")
OUT = os.environ.get("OGC_FASTGEOM_BLOB_OUT", os.path.join(HERE, "..", "archive/submissions/submission_v43", "_fastgeom_blob.py"))
KEY = b"ogc2026-shipyard-xormask-v1"

so = open(SO, "rb").read()
masked = bytes(b ^ KEY[i % len(KEY)] for i, b in enumerate(so))
assert b"\x7fELF" not in masked, "ELF magic survived XOR -- pick a different key"
b64 = base64.b64encode(masked).decode()

doc = (f'"""Masked compiled overlap extension: XOR+base64 of the _fastgeom{EXT_SUFFIX} .so. Decoded and\n'
       'loaded at runtime by myalgorithm (falls back to pure Python if it cannot load). Plain text / no\n'
       'executable signature, so the submission email is not blocked. See OGC organizer guidance: encode\n'
       'the binary in the zip and decode it inside the algorithm."""\n')
with open(OUT, "w") as f:
    f.write(doc)
    f.write(f"K = {KEY!r}\n")
    f.write(f'B = "{b64}"\n')

# sanity: the written .py must contain no ELF magic
assert b"\x7fELF" not in open(OUT, "rb").read(), "ELF magic in blob .py!"
print(f"masked {len(so)} .so bytes -> {len(b64)} base64 chars -> {OUT}")
print("no ELF magic in blob: OK")
