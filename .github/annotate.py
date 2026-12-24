"""Shows build errors and failed tests on the page of the commit, not only in the long log."""

import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def show(title, text):
    text = text[:3500].replace("%", "%25").replace("\r", "").replace("\n", "%0A")
    print(f"::error title={title}::{text}")


lines = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace").splitlines()
found = [x for x in lines if x.startswith(("e: ", "error:")) or " error: " in x or "FAILED" in x]
start = next((i for i, x in enumerate(lines) if x.startswith("* What went wrong")), None)
if found:
    show("build", "\n".join(found[:25]))
show("details", "\n".join(lines[start:start + 25] if start is not None else lines[-30:]))
for report in Path(".").glob("*/build/**/TEST-*.xml"):
    for case in ET.parse(report).iter("testcase"):
        for failure in case.findall("failure"):
            show(case.get("name").replace(",", ""), "\n".join((failure.text or "").splitlines()[:12]))
