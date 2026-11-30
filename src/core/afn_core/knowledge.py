"""Policy sections from knowledge/policies/*.md (one `## <ID> Title` heading per section)."""

import re
from pathlib import Path

HEADING = re.compile(r"^##\s+([A-Z]{2,4}-\d+(?:\.\d+)*)\s+(.+?)\s*$")


class Knowledge:
    def __init__(self, directory: str | Path):
        self.sections: dict[str, dict] = {}
        d = Path(directory)
        if (d / "policies").is_dir():
            d = d / "policies"
        for path in sorted(d.glob("*.md")) if d.is_dir() else []:
            current = None
            for line in path.read_text(encoding="utf-8").splitlines():
                m = HEADING.match(line)
                if m:
                    current = {"section_id": m.group(1), "title": m.group(2), "source": path.name, "lines": []}
                    self.sections[m.group(1)] = current
                elif line.startswith("## "):
                    current = None
                elif current is not None:
                    current["lines"].append(line)
        for s in self.sections.values():
            s["text"] = "\n".join(s.pop("lines")).strip()

    def get(self, section_id: str) -> dict | None:
        s = self.sections.get(section_id.strip())
        return dict(s) if s else None

    def known(self, section_id: str) -> bool:
        return section_id.strip() in self.sections

    def ids(self) -> list[str]:
        return sorted(self.sections)
