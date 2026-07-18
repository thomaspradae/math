from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse


TOPIC_ID_RE = re.compile(r"(?:^|[-/])(\d+)$")


@dataclass
class GraphNode:
    id: str
    title: str | None = None
    url: str | None = None
    kind: str = "topic"
    source_urls: set[str] = field(default_factory=set)
    course_positions: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["source_urls"] = sorted(self.source_urls)
        return data


@dataclass(frozen=True)
class GraphEdge:
    source: str
    target: str
    relation: str
    evidence_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def canonical_url(url: str, base_url: str | None = None) -> str:
    absolute = urljoin(base_url or "https://www.mathacademy.com/", url)
    parsed = urlparse(absolute)
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip("/"), "", parsed.query, ""))


def topic_id_from_url(url: str) -> str | None:
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]

    if "topics" in parts:
        index = parts.index("topics")
        if index + 1 < len(parts):
            topic_part = parts[index + 1]
            if topic_part.isdigit():
                return topic_part
            match = TOPIC_ID_RE.search(topic_part)
            if match:
                return match.group(1)

    if "tasks" in parts and "topics" in parts:
        index = parts.index("topics")
        if index + 1 < len(parts) and parts[index + 1].isdigit():
            return parts[index + 1]

    if len(parts) >= 3 and parts[0] == "api" and parts[1] == "lessons" and parts[2].isdigit():
        return parts[2]

    return None


def node_id_for_topic(url: str, title: str | None = None) -> str:
    topic_id = topic_id_from_url(url)
    if topic_id:
        return f"topic:{topic_id}"
    if title:
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
        if slug:
            return f"topic-title:{slug}"
    return f"url:{canonical_url(url)}"


def _upsert_node(
    nodes: dict[str, GraphNode],
    node_id: str,
    title: str | None = None,
    url: str | None = None,
    source_url: str | None = None,
) -> GraphNode:
    node = nodes.get(node_id)
    if not node:
        node = GraphNode(id=node_id)
        nodes[node_id] = node

    if title and not node.title:
        node.title = title
    if url and not node.url:
        node.url = canonical_url(url)
    if source_url:
        node.source_urls.add(source_url)

    return node


def build_graph_from_processed(processed_dir: Path) -> dict[str, Any]:
    lessons_path = processed_dir / "lessons.json"
    links_path = processed_dir / "discovered_links.json"
    api_lessons_path = processed_dir / "api_lessons.json"
    course_topics_path = processed_dir / "course_topics.json"

    lessons: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    api_lessons: list[dict[str, Any]] = []
    course_topics: list[dict[str, Any]] = []
    if lessons_path.exists():
        lessons = json.loads(lessons_path.read_text(encoding="utf-8"))
    if links_path.exists():
        links = json.loads(links_path.read_text(encoding="utf-8"))
    if api_lessons_path.exists():
        api_lessons = json.loads(api_lessons_path.read_text(encoding="utf-8"))
    if course_topics_path.exists():
        course_topics = json.loads(course_topics_path.read_text(encoding="utf-8"))

    nodes: dict[str, GraphNode] = {}
    edge_evidence: dict[tuple[str, str, str], set[str]] = {}

    def add_edge(source: str, target: str, relation: str, evidence_url: str | None = None) -> None:
        key = (source, target, relation)
        evidence = edge_evidence.setdefault(key, set())
        if evidence_url:
            evidence.add(evidence_url)

    def add_course_position(node: GraphNode, position: dict[str, Any]) -> None:
        key = (
            position.get("course_id"),
            position.get("unit_id"),
            position.get("module_id"),
            position.get("topic_number"),
        )
        for existing in node.course_positions:
            existing_key = (
                existing.get("course_id"),
                existing.get("unit_id"),
                existing.get("module_id"),
                existing.get("topic_number"),
            )
            if existing_key == key:
                return
        node.course_positions.append(position)

    for link in links:
        if link.get("kind") != "topic":
            continue
        href = canonical_url(str(link.get("href") or ""))
        node_id = node_id_for_topic(href, link.get("text"))
        _upsert_node(nodes, node_id, title=link.get("text"), url=href, source_url=link.get("source_url"))

    for lesson in lessons:
        source_url = lesson.get("source_url")
        title = lesson.get("title")
        if not source_url:
            continue

        target_url = canonical_url(str(source_url))
        target_id = node_id_for_topic(target_url, title)
        _upsert_node(nodes, target_id, title=title, url=target_url, source_url=source_url)

        for prereq in lesson.get("prerequisites", []):
            href = prereq.get("href")
            prereq_title = prereq.get("name")
            if not href:
                continue

            prereq_url = canonical_url(str(href), base_url=str(source_url))
            prereq_id = node_id_for_topic(prereq_url, prereq_title)
            _upsert_node(nodes, prereq_id, title=prereq_title, url=prereq_url, source_url=source_url)
            add_edge(prereq_id, target_id, "prerequisite_for", source_url)

    for lesson in api_lessons:
        topic_id = lesson.get("topic_id")
        if topic_id is None:
            continue
        target_id = f"topic:{topic_id}"
        target_url = f"https://www.mathacademy.com/topics/{topic_id}"
        _upsert_node(
            nodes,
            target_id,
            title=lesson.get("topic_name"),
            url=target_url,
            source_url=lesson.get("source_path"),
        )

        for prereq in lesson.get("prerequisites", []):
            prereq_id_value = prereq.get("id")
            if prereq_id_value is None:
                continue
            prereq_id = f"topic:{prereq_id_value}"
            slug = prereq.get("urlSlug")
            prereq_url = f"https://www.mathacademy.com/topics/{slug}-{prereq_id_value}" if slug else None
            _upsert_node(
                nodes,
                prereq_id,
                title=prereq.get("name"),
                url=prereq_url,
                source_url=lesson.get("source_path"),
            )
            add_edge(prereq_id, target_id, "prerequisite_for", lesson.get("source_path"))

    for topic in course_topics:
        topic_id = topic.get("topic_id")
        if topic_id is None:
            continue
        node_id = f"topic:{topic_id}"
        node = _upsert_node(
            nodes,
            node_id,
            title=topic.get("topic_title"),
            url=topic.get("url"),
            source_url="data/processed/course_topics.json",
        )
        add_course_position(
            node,
            {
                "course_id": topic.get("course_id"),
                "course_name": topic.get("course_name"),
                "unit_id": topic.get("unit_id"),
                "unit_number": topic.get("unit_number"),
                "unit_name": topic.get("unit_name"),
                "module_id": topic.get("module_id"),
                "module_number": topic.get("module_number"),
                "module_title": topic.get("module_title"),
                "topic_number": topic.get("topic_number"),
                "order": topic.get("order"),
                "status_color": topic.get("status_color"),
            },
        )

    edges = [
        GraphEdge(source=source, target=target, relation=relation, evidence_urls=tuple(sorted(evidence)))
        for (source, target, relation), evidence in edge_evidence.items()
    ]
    graph = {
        "nodes": [node.to_dict() for node in sorted(nodes.values(), key=lambda item: item.id)],
        "edges": [edge.to_dict() for edge in sorted(edges, key=lambda item: (item.source, item.target))],
        "stats": {
            "nodes": len(nodes),
            "edges": len(edges),
            "lessons_used": len(lessons),
            "api_lessons_used": len(api_lessons),
            "topic_links_used": len([link for link in links if link.get("kind") == "topic"]),
            "course_topics_used": len(course_topics),
        },
    }
    return graph


def write_graph(processed_dir: Path) -> dict[str, Any]:
    processed_dir.mkdir(parents=True, exist_ok=True)
    graph = build_graph_from_processed(processed_dir)
    (processed_dir / "knowledge_graph.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")
    return graph["stats"]
