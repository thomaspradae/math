from __future__ import annotations

import json
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from scraper.classify import classify_page
from scraper.links import discover_mathacademy_links


@dataclass
class LessonSection:
    step_id: str | None
    step_type: str | None
    content_id: str | None
    title: str | None
    text: str


@dataclass
class ParsedLesson:
    source_url: str | None
    title: str | None
    sections: list[LessonSection]
    prerequisites: list[dict[str, str | None]]


def _attr_case_insensitive(tag: Any, name: str) -> str | None:
    if not tag:
        return None
    lower_name = name.lower()
    for key, value in tag.attrs.items():
        if key.lower() == lower_name:
            return str(value)
    return None


def parse_lesson(html: str, source_url: str | None = None) -> ParsedLesson:
    soup = BeautifulSoup(html, "lxml")

    title_tag = soup.select_one("#topicName") or soup.select_one("h1")
    title = title_tag.get_text(" ", strip=True) if title_tag else None

    sections: list[LessonSection] = []
    for step in soup.select(".step"):
        section_title = (
            step.select_one(".stepName")
            or step.select_one(".step-title")
            or step.select_one("h2")
            or step.select_one("h3")
        )
        sections.append(
            LessonSection(
                step_id=_attr_case_insensitive(step, "stepId"),
                step_type=_attr_case_insensitive(step, "stepType"),
                content_id=_attr_case_insensitive(step, "contentId"),
                title=section_title.get_text(" ", strip=True) if section_title else None,
                text=step.get_text("\n", strip=True),
            )
        )

    if not sections:
        lesson_content = soup.select_one("#lessonContent")
        if lesson_content:
            sections.append(
                LessonSection(
                    step_id=None,
                    step_type=None,
                    content_id=None,
                    title=title,
                    text=lesson_content.get_text("\n", strip=True),
                )
            )

    prerequisites = []
    for anchor in soup.select(".prerequisiteLink, a[href*='/topics/']"):
        text = anchor.get_text(" ", strip=True)
        href = anchor.get("href")
        if text or href:
            prerequisites.append({"name": text or None, "href": href})

    return ParsedLesson(
        source_url=source_url,
        title=title,
        sections=sections,
        prerequisites=prerequisites,
    )


def extract_balanced_js_object(html: str, variable_name: str) -> str | None:
    pattern = re.compile(rf"\b(?:var|let|const)\s+{re.escape(variable_name)}\s*=")
    match = pattern.search(html)
    if not match:
        return None

    start = html.find("{", match.end())
    if start == -1:
        return None

    depth = 0
    in_string: str | None = None
    escaped = False

    for index in range(start, len(html)):
        char = html[index]

        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == in_string:
                in_string = None
            continue

        if char in ("'", '"', "`"):
            in_string = char
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return html[start : index + 1]

    return None


def extract_kg_raw(html: str) -> str | None:
    return extract_balanced_js_object(html, "KG_DATA")


def parse_raw_directory(raw_dir: Path, processed_dir: Path) -> dict[str, int]:
    processed_dir.mkdir(parents=True, exist_ok=True)
    lessons: list[dict[str, Any]] = []
    knowledge_graphs: list[dict[str, Any]] = []
    discovered_links: list[dict[str, str]] = []

    for html_path in sorted(raw_dir.glob("*.html")):
        html = html_path.read_text(encoding="utf-8")
        meta_path = html_path.with_suffix(".meta.json")
        meta: dict[str, Any] = {}
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

        source_url = meta.get("url") or meta.get("final_url")
        page_type = classify_page(html, final_url=str(meta.get("final_url", "")), title=str(meta.get("title", "")))

        for link in discover_mathacademy_links(html, str(source_url or "")):
            discovered_links.append(link.to_dict())

        if page_type == "lesson_or_review_page":
            parsed = parse_lesson(html, source_url=source_url)
            lessons.append(
                {
                    **asdict(parsed),
                    "raw_path": str(html_path),
                    "page_type": page_type,
                }
            )

        kg_raw = extract_kg_raw(html)
        if kg_raw:
            kg_path = processed_dir / f"{html_path.stem}.kg.js"
            kg_path.write_text(kg_raw, encoding="utf-8")
            knowledge_graphs.append(
                {
                    "source_url": source_url,
                    "raw_path": str(html_path),
                    "kg_raw_path": str(kg_path),
                    "bytes": len(kg_raw.encode("utf-8")),
                }
            )

    (processed_dir / "lessons.json").write_text(json.dumps(lessons, indent=2), encoding="utf-8")
    (processed_dir / "knowledge_graphs.json").write_text(
        json.dumps(knowledge_graphs, indent=2),
        encoding="utf-8",
    )
    (processed_dir / "discovered_links.json").write_text(
        json.dumps(discovered_links, indent=2),
        encoding="utf-8",
    )

    return {
        "lessons": len(lessons),
        "knowledge_graphs": len(knowledge_graphs),
        "discovered_links": len(discovered_links),
    }
