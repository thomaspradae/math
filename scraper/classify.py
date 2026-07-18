from __future__ import annotations

from bs4 import BeautifulSoup


def classify_page(html: str, final_url: str = "", title: str = "") -> str:
    """Classify a fetched page using conservative signals.

    The labels describe what the current browser session loaded. They do not
    imply that hidden or locked content should be bypassed.
    """
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True).lower()
    url = final_url.lower()
    title_l = title.lower()

    if soup.select_one("#lessonContent") or soup.select_one(".step"):
        return "lesson_or_review_page"

    if "KG_DATA" in html or "initGraph(" in html:
        return "progress_with_knowledge_graph"

    if "/login" in url or "log in" in text or "sign in" in text or "login" in title_l:
        return "login_or_redirect"

    locked_terms = (
        "locked",
        "unavailable",
        "not available",
        "not authorized",
        "access denied",
        "permission",
        "enroll",
    )
    if any(term in text for term in locked_terms):
        return "locked_or_unavailable"

    if "/courses/" in url:
        return "course_page"

    if soup.select("a[href*='/topics/']") or soup.select("a[href*='/tasks/']"):
        return "index_or_navigation_page"

    return "unknown"
