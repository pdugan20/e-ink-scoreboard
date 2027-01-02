"""Reject reports that silently count tests or omit unimported application code."""

from pathlib import Path
from xml.etree import ElementTree

root = Path(__file__).resolve().parents[1]
src = root / "src"
path = root / "coverage.xml"
if not path.is_file():
    raise SystemExit("pytest did not generate coverage.xml")
report = ElementTree.parse(path)
sources = {
    Path(item.text).resolve() for item in report.findall(".//source") if item.text
}
measured = {item.attrib["filename"] for item in report.findall(".//class")}
expected = {path.relative_to(src).as_posix() for path in src.rglob("*.py")}

if sources != {src} or not expected or measured != expected:
    missing = sorted(expected - measured)
    unexpected = sorted(measured - expected)
    raise SystemExit(
        f"Coverage must include exactly the Python files in src. "
        f"Missing {missing}. Unexpected {unexpected}."
    )

print(f"Coverage includes all {len(expected)} application files.")
