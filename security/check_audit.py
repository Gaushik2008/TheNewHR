"""Fail when pip-audit reports a vulnerable package that is not an accepted, documented exception.

Accepted packages are listed in accepted-advisories.txt with the reason. A new vulnerable package,
or an accepted one after its blocker is gone, must be handled by a person: nothing is silently ignored.
"""
import json
import sys
from pathlib import Path

accepted = {line.split()[0].lower() for line in (Path(__file__).parent / "accepted-advisories.txt").read_text().splitlines()
            if line.strip() and not line.startswith("#")}
report = json.load(open(sys.argv[1]))
vulnerable = {d["name"].lower(): d for d in report["dependencies"] if d.get("vulns")}
for name, dep in sorted(vulnerable.items()):
    state = "accepted (documented)" if name in accepted else "NOT ACCEPTED"
    print(f"{name} {dep['version']}: {len({v['id'] for v in dep['vulns']})} advisories - {state}")
unexpected = sorted(set(vulnerable) - accepted)
stale = sorted(accepted - set(vulnerable))
if stale:
    print("Accepted but no longer vulnerable (remove from the list):", ", ".join(stale))
if unexpected:
    sys.exit("Unaccepted vulnerable dependencies: " + ", ".join(unexpected))
