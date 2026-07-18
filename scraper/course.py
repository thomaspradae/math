from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from scraper.graph import topic_id_from_url


COURSE_ID_RE = re.compile(r"/courses/(\d+)/progress")
TOGGLE_UNIT_RE = re.compile(r"toggleUnit\((\d+)\)")
MODULE_TITLE_RE = re.compile(r"^\s*([\d.]+)\.?\s*(.*)$")


def course_id_from_url(url: str | None) -> str | None:
    if not url:
        return None
    match = COURSE_ID_RE.search(urlparse(url).path)
    return match.group(1) if match else None


def _text(tag: Tag | None) -> str | None:
    if not tag:
        return None
    value = tag.get_text(" ", strip=True)
    return value or None


def _direct_child_with_class(tag: Tag, class_name: str) -> Tag | None:
    for child in tag.find_all("div", class_=class_name, recursive=False):
        return child
    return None


def _unit_id(unit: Tag) -> str | None:
    header = unit.select_one(".unitHeader")
    onclick = header.get("onclick") if header else None
    if onclick:
        match = TOGGLE_UNIT_RE.search(onclick)
        if match:
            return match.group(1)

    modules = unit.find("div", id=re.compile(r"^unitModules-\d+$"))
    if modules and modules.get("id"):
        return str(modules["id"]).split("-", 1)[1]
    return None


def _module_heading(module: Tag) -> tuple[str | None, str | None]:
    for child in module.find_all("div", recursive=False):
        classes = child.get("class") or []
        if "moduleTopics" in classes:
            continue
        heading = child.get_text(" ", strip=True)
        if not heading:
            continue
        match = MODULE_TITLE_RE.match(heading)
        if match:
            return match.group(1).rstrip("."), match.group(2).strip() or heading
        return None, heading
    return None, None


def _module_id(module: Tag) -> str | None:
    topics = module.find("div", id=re.compile(r"^moduleTopics-\d+$"))
    if topics and topics.get("id"):
        return str(topics["id"]).split("-", 1)[1]
    return None


def _topic_status_color(row: Tag) -> str | None:
    circle = row.select_one(".topicCircle")
    if not circle:
        return None
    style = circle.get("style")
    if not style:
        return None
    match = re.search(r"background(?:-color)?:\s*([^;]+)", style)
    return match.group(1).strip() if match else None


def parse_course_progress(html: str, source_url: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "html.parser")
    course_id = course_id_from_url(source_url)
    course_name = _text(soup.select_one(".selectedCourse")) or _text(soup.select_one("#courseNameHeader"))

    sequence = []
    selected = soup.select_one(".selectedCourse")
    if selected:
        sequence.append(
            {
                "course_id": course_id,
                "course_name": _text(selected),
                "url": source_url,
                "selected": True,
            }
        )
    for anchor in soup.select("#sidebar .course a[href*='/courses/'][href*='/progress']"):
        href = urljoin(source_url, anchor.get("href", ""))
        sequence.append(
            {
                "course_id": course_id_from_url(href),
                "course_name": anchor.get_text(" ", strip=True),
                "url": href,
                "selected": False,
            }
        )

    units = []
    flat_topics = []
    global_order = 0

    for unit_index, unit in enumerate(soup.select("#units > .unit"), start=1):
        unit_id = _unit_id(unit)
        unit_number = _text(unit.select_one(".unitNumber"))
        unit_name = _text(unit.select_one(".unitName"))
        unit_topic_count_text = _text(unit.select_one(".unitNumTopics"))
        modules_container = _direct_child_with_class(unit, "unitModules")
        modules = []

        if modules_container:
            module_tags = modules_container.find_all("div", class_="module", recursive=False)
        else:
            module_tags = []

        for module_index, module in enumerate(module_tags, start=1):
            module_number, module_title = _module_heading(module)
            module_id = _module_id(module)
            topics = []

            for row in module.select("tr"):
                anchor = row.select_one("a.topicLink[href]")
                if not anchor:
                    continue
                href = urljoin(source_url, anchor.get("href", ""))
                topic_id = topic_id_from_url(href)
                topic_number = _text(row.select_one(".topicNumber"))
                topic_title = anchor.get_text(" ", strip=True)
                global_order += 1

                topic = {
                    "order": global_order,
                    "course_id": course_id,
                    "course_name": course_name,
                    "unit_id": unit_id,
                    "unit_index": unit_index,
                    "unit_number": unit_number,
                    "unit_name": unit_name,
                    "module_id": module_id,
                    "module_index": module_index,
                    "module_number": module_number,
                    "module_title": module_title,
                    "topic_number": topic_number,
                    "topic_id": topic_id,
                    "topic_title": topic_title,
                    "url": href,
                    "status_color": _topic_status_color(row),
                }
                topics.append(topic)
                flat_topics.append(topic)

            modules.append(
                {
                    "module_id": module_id,
                    "module_index": module_index,
                    "module_number": module_number,
                    "module_title": module_title,
                    "topics": topics,
                }
            )

        units.append(
            {
                "unit_id": unit_id,
                "unit_index": unit_index,
                "unit_number": unit_number,
                "unit_name": unit_name,
                "unit_topic_count_text": unit_topic_count_text,
                "modules": modules,
            }
        )

    return {
        "course_id": course_id,
        "course_name": course_name,
        "source_url": source_url,
        "sequence": sequence,
        "units": units,
        "topic_count": len(flat_topics),
        "topics": flat_topics,
    }


def parse_course_maps_from_raw(raw_paths: list[Path], processed_dir: Path) -> dict[str, Any]:
    course_maps = []
    flat_topics = []

    for raw_path in raw_paths:
        html = raw_path.read_text(encoding="utf-8")
        meta_path = raw_path.with_suffix(".meta.json")
        source_url = ""
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                source_url = meta.get("final_url") or meta.get("url") or ""
            except json.JSONDecodeError:
                source_url = ""
        if not source_url:
            source_url = "https://www.mathacademy.com/"

        course_map = parse_course_progress(html, source_url=source_url)
        if not course_map.get("course_id") or not course_map.get("topics"):
            continue
        course_maps.append(course_map)
        flat_topics.extend(course_map["topics"])

    processed_dir.mkdir(parents=True, exist_ok=True)
    (processed_dir / "course_maps.json").write_text(json.dumps(course_maps, indent=2), encoding="utf-8")
    (processed_dir / "course_topics.json").write_text(json.dumps(flat_topics, indent=2), encoding="utf-8")

    return {
        "courses": len(course_maps),
        "topics": len(flat_topics),
        "course_ids": [course_map.get("course_id") for course_map in course_maps],
    }


def map_course_urls(
    urls: list[str],
    profile_dir: Path,
    raw_dir: Path,
    processed_dir: Path,
    headless: bool = True,
    wait_until: str = "networkidle",
    timeout_ms: int = 45_000,
) -> dict[str, Any]:
    from scraper.fetch import fetch_urls

    results = fetch_urls(
        urls=urls,
        profile_dir=profile_dir,
        raw_dir=raw_dir,
        headless=headless,
        wait_until=wait_until,
        timeout_ms=timeout_ms,
    )
    raw_paths = [Path(result["raw_path"]) for result in results if result.get("raw_path")]
    summary = parse_course_maps_from_raw(raw_paths, processed_dir=processed_dir)
    summary["fetched_pages"] = len(results)
    summary["fetch_results"] = results
    (processed_dir / "map_course_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
