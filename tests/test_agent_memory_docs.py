"""Keep project memory navigation, module links, and ADR coverage verifiable."""
from __future__ import annotations

from html import unescape
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit
import unittest


ROOT = Path(__file__).resolve().parents[1]
ENTRY_DOCS = (ROOT / "AGENTS.md", ROOT / "CLAUDE.md")
MEMORY_DOCS = ROOT / "docs" / "agent"
INDEX = MEMORY_DOCS / "INDEX.md"
DECISIONS = ROOT / "docs" / "DECISIONS.md"
LINK_RE = re.compile(r"(?<!!)\[([^\]\n]*)\]\(([^)\n]+)\)")
HEADING_RE = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.MULTILINE)


def _slug_heading(text: str) -> str:
    text = unescape(text)
    text = re.sub(r"\[([^]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]*>", "", text)
    text = re.sub(r"\x60([^\x60]*)\x60", r"\1", text).lower()
    text = re.sub(r"[^\w -]", "", text)
    return re.sub(r"\s+", "-", text.strip())


def _heading_anchors(text: str) -> set[str]:
    used: dict[str, int] = {}
    anchors = set()
    for match in HEADING_RE.finditer(text):
        base = _slug_heading(match.group(1))
        count = used.get(base, 0)
        used[base] = count + 1
        anchors.add(base if count == 0 else f"{base}-{count}")
    anchors.update(re.findall(r"""\bid=["']([^"']+)["']""", text))
    return anchors


def _markdown_link_issues(source: Path, content: str, root: Path) -> list[str]:
    issues = []
    for match in LINK_RE.finditer(content):
        raw_destination = match.group(2).strip()
        if raw_destination.startswith("<"):
            destination = raw_destination[1:raw_destination.find(">")]
        else:
            destination = raw_destination.split(maxsplit=1)[0]
        parsed = urlsplit(destination)
        if parsed.scheme or parsed.netloc:
            continue

        target_text = unquote(parsed.path)
        if target_text.startswith("/"):
            target = root / target_text.lstrip("/")
        else:
            target = source.parent / target_text
        target = target.resolve()
        line = content.count("\n", 0, match.start()) + 1
        if not target.is_relative_to(root):
            issues.append(f"{source.relative_to(root)}:{line}: link escapes repository: {destination}")
            continue
        if not target.exists():
            issues.append(f"{source.relative_to(root)}:{line}: missing target: {destination}")
            continue

        anchor = unquote(parsed.fragment)
        if anchor and target.is_file() and target.suffix.lower() in {".md", ".markdown"}:
            target_text = target.read_text(encoding="utf-8-sig")
            if anchor not in _heading_anchors(target_text):
                issues.append(
                    f"{source.relative_to(root)}:{line}: missing anchor #{anchor} "
                    f"in {target.relative_to(root)}"
                )
    return issues


def _memory_docs() -> list[Path]:
    return [
        *ENTRY_DOCS,
        *(path for path in MEMORY_DOCS.rglob("*.md") if path.is_file()),
    ]


class AgentMemoryDocsTests(unittest.TestCase):
    def test_entry_and_memory_markdown_links_and_anchors_resolve(self):
        docs = _memory_docs()
        self.assertGreaterEqual(len(docs), 10)
        issues = []
        for source in docs:
            issues.extend(
                _markdown_link_issues(
                    source,
                    source.read_text(encoding="utf-8-sig"),
                    ROOT,
                )
            )
        self.assertEqual(issues, [])

    def test_link_checker_reports_missing_targets_and_anchors(self):
        source = ROOT / "AGENTS.md"
        content = "[missing](never-created.md) [anchor](docs/DECISIONS.md#never-created)"
        issues = _markdown_link_issues(source, content, ROOT)
        self.assertEqual(len(issues), 2, issues)
        self.assertTrue(any("missing target" in issue for issue in issues))
        self.assertTrue(any("missing anchor" in issue for issue in issues))

    def test_each_agent_module_is_listed_in_the_task_index(self):
        listed = {
            INDEX.parent / unquote(match.group(2))
            for match in LINK_RE.finditer(INDEX.read_text(encoding="utf-8-sig"))
            if match.group(2).startswith("modules/")
        }
        actual = set((MEMORY_DOCS / "modules").glob("*.md"))
        self.assertEqual(listed, actual)

    def test_adr_index_covers_each_decision_once(self):
        index = INDEX.read_text(encoding="utf-8-sig")
        section_match = re.search(
            r"^## ADR 专题索引\s*$(.*?)(?=^## |\Z)",
            index,
            re.MULTILINE | re.DOTALL,
        )
        self.assertIsNotNone(section_match, "INDEX.md is missing the ADR topic index")
        indexed = re.findall(r"\[ADR-(\d{3})[^]]*\]\(([^)]+)\)", section_match.group(1))
        expected = re.findall(
            r"^## ADR-(\d{3})[：:]",
            DECISIONS.read_text(encoding="utf-8-sig"),
            re.MULTILINE,
        )
        indexed_ids = [identifier for identifier, _ in indexed]
        self.assertCountEqual(indexed_ids, expected)
        self.assertEqual(len(indexed_ids), len(set(indexed_ids)), "duplicate ADR entry")
        self.assertTrue(all(target.startswith("../DECISIONS.md#") for _, target in indexed))


if __name__ == "__main__":
    unittest.main()
