from __future__ import annotations

from dataclasses import dataclass, asdict
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class DiscoveredLink:
    source_url: str
    href: str
    text: str
    kind: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def classify_link(href: str) -> str:
    path = urlparse(href).path
    if "/topics/" in path:
        return "topic"
    if "/tasks/" in path:
        return "task"
    if "/courses/" in path and "/progress" in path:
        return "course_progress"
    if "/courses/" in path:
        return "course"
    return "other"


def discover_mathacademy_links(html: str, source_url: str) -> list[DiscoveredLink]:
    soup = BeautifulSoup(html, "lxml")
    links: list[DiscoveredLink] = []
    seen: set[tuple[str, str]] = set()

    for anchor in soup.select("a[href]"):
        href = urljoin(source_url, anchor.get("href", ""))
        parsed = urlparse(href)
        if parsed.netloc and parsed.netloc != "www.mathacademy.com":
            continue

        kind = classify_link(href)
        if kind == "other":
            continue

        text = anchor.get_text(" ", strip=True)
        key = (href, kind)
        if key in seen:
            continue

        seen.add(key)
        links.append(DiscoveredLink(source_url=source_url, href=href, text=text, kind=kind))

    return links
