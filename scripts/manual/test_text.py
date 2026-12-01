import unicodedata

import agent

r = agent.run_agent("psf/requests")
s = r["summary"]

print("ASCII view of the first 160 characters:")
print(ascii(s[:160]))

print("\nNon-ASCII characters found:")
found = {c for c in s + r["score"]["explanation"] if ord(c) > 127}
for c in sorted(found):
    print(hex(ord(c)), unicodedata.name(c, "UNKNOWN"))
if not found:
    print("none")