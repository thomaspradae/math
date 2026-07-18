from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TYPE_CHECKING
from urllib.parse import urlparse

from scraper.graph import topic_id_from_url

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Response
else:
    BrowserContext = Any
    Page = Any
    Response = Any


def make_api_stem(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/").replace("/", "_") or "api"
    if parsed.query:
        path = f"{path}_{hashlib.sha1(parsed.query.encode('utf-8')).hexdigest()[:8]}"
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:10]
    safe_path = "".join(char if char.isalnum() or char in "._-" else "_" for char in path)
    return f"{safe_path}_{digest}"


def _is_json_response(response: Response) -> bool:
    content_type = response.headers.get("content-type", "").lower()
    return "json" in content_type


def _is_interesting_api_response(response: Response, include_events: bool) -> bool:
    parsed = urlparse(response.url)
    if parsed.netloc != "www.mathacademy.com":
        return False
    if not parsed.path.startswith("/api/"):
        return False
    if not include_events and parsed.path.endswith("/events"):
        return False
    return _is_json_response(response)


def save_api_payload(
    api_dir: Path,
    url: str,
    status: int,
    content_type: str | None,
    body: str,
    source_page: str | None,
    capture_kind: str,
) -> dict[str, Any]:
    api_dir.mkdir(parents=True, exist_ok=True)
    stem = make_api_stem(url)
    payload_path = api_dir / f"{stem}.json"

    parse_error: str | None = None
    try:
        parsed_body = json.loads(body)
        payload_path.write_text(json.dumps(parsed_body, indent=2), encoding="utf-8")
    except json.JSONDecodeError as exc:
        parse_error = str(exc)
        payload_path = api_dir / f"{stem}.txt"
        payload_path.write_text(body, encoding="utf-8")

    meta = {
        "url": url,
        "status": status,
        "content_type": content_type,
        "source_page": source_page,
        "capture_kind": capture_kind,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "payload_path": str(payload_path),
        "bytes": len(body.encode("utf-8")),
        "content_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "parse_error": parse_error,
    }
    payload_path.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def _read_response_body(response: Response) -> str:
    try:
        return response.text()
    except Exception as exc:
        return json.dumps({"error": f"{type(exc).__name__}: {exc}"})


def _direct_fetch_lesson_api(
    context: BrowserContext,
    api_url: str,
    page_url: str,
    api_dir: Path,
    timeout_ms: int,
) -> dict[str, Any] | None:
    response = context.request.get(api_url, timeout=timeout_ms)
    body = response.text()
    return save_api_payload(
        api_dir=api_dir,
        url=api_url,
        status=response.status,
        content_type=response.headers.get("content-type"),
        body=body,
        source_page=page_url,
        capture_kind="direct_lesson_api",
    )


def lesson_api_url_for_topic_id(topic_id: str | int) -> str:
    return f"https://www.mathacademy.com/api/lessons/{topic_id}"


def lesson_api_url_from_page_url(page_url: str) -> str | None:
    topic_id = topic_id_from_url(page_url)
    if not topic_id:
        return None
    return lesson_api_url_for_topic_id(topic_id)


def topic_ids_from_discovered_links(processed_dir: Path) -> list[str]:
    links_path = processed_dir / "discovered_links.json"
    if not links_path.exists():
        return []

    links = json.loads(links_path.read_text(encoding="utf-8"))
    topic_ids: set[str] = set()
    for link in links:
        if link.get("kind") != "topic":
            continue
        href = str(link.get("href") or "")
        topic_id = topic_id_from_url(href)
        if topic_id:
            topic_ids.add(topic_id)

    return sorted(topic_ids, key=lambda value: int(value) if value.isdigit() else value)


def topic_ids_from_knowledge_graph(processed_dir: Path) -> list[str]:
    graph_path = processed_dir / "knowledge_graph.json"
    if not graph_path.exists():
        return []

    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    topic_ids: set[str] = set()
    for node in graph.get("nodes", []) or []:
        node_id = str(node.get("id") or "")
        if not node_id.startswith("topic:"):
            continue
        topic_id = node_id.split(":", 1)[1]
        if topic_id.isdigit():
            topic_ids.add(topic_id)

    return sorted(topic_ids, key=lambda value: int(value))


def topic_ids_from_course_topics(processed_dir: Path) -> list[str]:
    course_topics_path = processed_dir / "course_topics.json"
    if not course_topics_path.exists():
        return []

    topics = json.loads(course_topics_path.read_text(encoding="utf-8"))
    topic_ids: set[str] = set()
    for topic in topics:
        topic_id = topic.get("topic_id")
        if topic_id is not None and str(topic_id).isdigit():
            topic_ids.add(str(topic_id))

    return sorted(topic_ids, key=lambda value: int(value))


def existing_lesson_api_topic_ids(api_dir: Path) -> set[str]:
    existing: set[str] = set()
    for meta_path in api_dir.glob("api_lessons_*.meta.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if meta.get("status") != 200 or meta.get("parse_error"):
            continue
        topic_id = topic_id_from_url(str(meta.get("url") or ""))
        if topic_id:
            existing.add(topic_id)
    return existing


def _fetch_lesson_api_topic_ids(
    *,
    topic_ids: list[str],
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    report_name: str,
    source_label: str,
    limit: int | None,
    force: bool,
    headless: bool,
    delay_seconds: float,
    timeout_ms: int,
    progress_every: int,
) -> dict[str, Any]:
    already_saved = existing_lesson_api_topic_ids(api_dir)
    skipped_existing = [topic_id for topic_id in topic_ids if topic_id in already_saved] if not force else []
    fetch_ids = topic_ids if force else [topic_id for topic_id in topic_ids if topic_id not in already_saved]
    if limit is not None:
        fetch_ids = fetch_ids[:limit]

    from playwright.sync_api import sync_playwright

    results: list[dict[str, Any]] = []
    interrupted = False

    def build_report() -> dict[str, Any]:
        return {
            "source": source_label,
            "candidate_topic_ids": len(fetch_ids),
            "skipped_existing": len(skipped_existing),
            "fetched": len(results),
            "ok": len([item for item in results if item.get("status") == 200 and not item.get("parse_error")]),
            "failed": len(
                [item for item in results if item.get("status") != 200 or item.get("parse_error") or item.get("error")]
            ),
            "interrupted": interrupted,
            "results": results,
        }

    def write_report() -> None:
        processed_dir.mkdir(parents=True, exist_ok=True)
        (processed_dir / report_name).write_text(json.dumps(build_report(), indent=2), encoding="utf-8")

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
        )
        total = len(fetch_ids)
        if skipped_existing:
            print(f"Skipping {len(skipped_existing)} already-saved topic IDs.", flush=True)
        if total == 0:
            print("No topic IDs left to fetch. Use --force to refetch saved IDs.", flush=True)

        try:
            for index, topic_id in enumerate(fetch_ids, start=1):
                api_url = lesson_api_url_for_topic_id(topic_id)
                page_url = f"https://www.mathacademy.com/topics/{topic_id}"
                try:
                    result = _direct_fetch_lesson_api(
                        context,
                        api_url=api_url,
                        page_url=page_url,
                        api_dir=api_dir,
                        timeout_ms=timeout_ms,
                    )
                except Exception as exc:
                    result = {
                        "url": api_url,
                        "status": None,
                        "source_page": page_url,
                        "capture_kind": "direct_lesson_api",
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                results.append(result)

                ok_count = len([item for item in results if item.get("status") == 200 and not item.get("parse_error")])
                failed_count = len(
                    [item for item in results if item.get("status") != 200 or item.get("parse_error") or item.get("error")]
                )
                if progress_every and (index == 1 or index == total or index % progress_every == 0):
                    print(
                        f"[{index}/{total}] topic {topic_id}: "
                        f"status={result.get('status')} ok={ok_count} failed={failed_count}",
                        flush=True,
                    )

                if progress_every and index % progress_every == 0:
                    write_report()

                if delay_seconds and index < total:
                    time.sleep(delay_seconds)
        except KeyboardInterrupt:
            interrupted = True
            print("\nInterrupted. Writing partial fetch report before exiting.", flush=True)
        finally:
            context.close()

    write_report()
    return build_report()


def fetch_lesson_apis_from_links(
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    limit: int | None = None,
    force: bool = False,
    headless: bool = True,
    delay_seconds: float = 0.2,
    timeout_ms: int = 45_000,
) -> dict[str, Any]:
    topic_ids = topic_ids_from_discovered_links(processed_dir)
    return _fetch_lesson_api_topic_ids(
        topic_ids=topic_ids,
        profile_dir=profile_dir,
        api_dir=api_dir,
        processed_dir=processed_dir,
        report_name="fetch_lessons_report.json",
        source_label="discovered_links",
        limit=limit,
        force=force,
        headless=headless,
        delay_seconds=delay_seconds,
        timeout_ms=timeout_ms,
        progress_every=1,
    )


def fetch_missing_graph_lessons(
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    limit: int | None = None,
    force: bool = False,
    headless: bool = True,
    delay_seconds: float = 0.1,
    timeout_ms: int = 45_000,
    progress_every: int = 1,
) -> dict[str, Any]:
    topic_ids = topic_ids_from_knowledge_graph(processed_dir)
    return _fetch_lesson_api_topic_ids(
        topic_ids=topic_ids,
        profile_dir=profile_dir,
        api_dir=api_dir,
        processed_dir=processed_dir,
        report_name="fetch_missing_graph_lessons_report.json",
        source_label="knowledge_graph",
        limit=limit,
        force=force,
        headless=headless,
        delay_seconds=delay_seconds,
        timeout_ms=timeout_ms,
        progress_every=progress_every,
    )


def fetch_lesson_apis_from_course_topics(
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    limit: int | None = None,
    force: bool = False,
    headless: bool = True,
    delay_seconds: float = 0.1,
    timeout_ms: int = 45_000,
    progress_every: int = 1,
) -> dict[str, Any]:
    topic_ids = topic_ids_from_course_topics(processed_dir)
    return _fetch_lesson_api_topic_ids(
        topic_ids=topic_ids,
        profile_dir=profile_dir,
        api_dir=api_dir,
        processed_dir=processed_dir,
        report_name="fetch_course_lessons_report.json",
        source_label="course_topics",
        limit=limit,
        force=force,
        headless=headless,
        delay_seconds=delay_seconds,
        timeout_ms=timeout_ms,
        progress_every=progress_every,
    )


def _range_bucket(topic_id: int, bucket_size: int = 100) -> str:
    start = (topic_id // bucket_size) * bucket_size
    return f"{start}-{start + bucket_size - 1}"


def _range_report(
    *,
    start_id: int,
    end_id: int,
    topic_ids: list[str],
    skipped_existing: list[str],
    results: list[dict[str, Any]],
    interrupted: bool,
) -> dict[str, Any]:
    buckets: dict[str, dict[str, int]] = {}
    for item in results:
        topic_id = topic_id_from_url(str(item.get("url") or ""))
        if not topic_id or not topic_id.isdigit():
            continue
        bucket = buckets.setdefault(_range_bucket(int(topic_id)), {"ok": 0, "not_ok": 0})
        if item.get("status") == 200 and not item.get("parse_error"):
            bucket["ok"] += 1
        else:
            bucket["not_ok"] += 1

    return {
        "range": {"start_id": start_id, "end_id": end_id},
        "candidate_topic_ids": len(topic_ids),
        "skipped_existing": len(skipped_existing),
        "fetched": len(results),
        "ok": len([item for item in results if item.get("status") == 200 and not item.get("parse_error")]),
        "failed": len([item for item in results if item.get("status") != 200 or item.get("parse_error") or item.get("error")]),
        "interrupted": interrupted,
        "buckets": dict(sorted(buckets.items())),
        "results": results,
    }


def _write_range_report(processed_dir: Path, report: dict[str, Any]) -> None:
    processed_dir.mkdir(parents=True, exist_ok=True)
    (processed_dir / "scan_topic_range_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def fetch_lesson_api_range(
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    start_id: int,
    end_id: int,
    force: bool = False,
    headless: bool = True,
    delay_seconds: float = 0.25,
    timeout_ms: int = 45_000,
    max_count: int = 200,
    progress_every: int = 1,
) -> dict[str, Any]:
    if start_id < 0 or end_id < 0:
        raise ValueError("Topic IDs must be non-negative.")
    if end_id < start_id:
        raise ValueError("end_id must be greater than or equal to start_id.")

    all_topic_ids = [str(topic_id) for topic_id in range(start_id, end_id + 1)]
    if len(all_topic_ids) > max_count:
        raise ValueError(
            f"Refusing to scan {len(all_topic_ids)} IDs with max_count={max_count}. "
            "Use a smaller range or pass a larger --max-count intentionally."
        )

    already_saved = existing_lesson_api_topic_ids(api_dir)
    skipped_existing = [topic_id for topic_id in all_topic_ids if topic_id in already_saved] if not force else []
    topic_ids = all_topic_ids
    if not force:
        topic_ids = [topic_id for topic_id in topic_ids if topic_id not in already_saved]

    from playwright.sync_api import sync_playwright

    results: list[dict[str, Any]] = []
    interrupted = False
    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
        )
        total = len(topic_ids)
        if skipped_existing:
            print(f"Skipping {len(skipped_existing)} already-saved topic IDs.", flush=True)
        if total == 0:
            print("No topic IDs left to scan. Use --force to refetch saved IDs.", flush=True)
        try:
            for index, topic_id in enumerate(topic_ids, start=1):
                api_url = lesson_api_url_for_topic_id(topic_id)
                try:
                    result = _direct_fetch_lesson_api(
                        context,
                        api_url=api_url,
                        page_url=f"topic-range:{start_id}-{end_id}",
                        api_dir=api_dir,
                        timeout_ms=timeout_ms,
                    )
                except Exception as exc:
                    result = {
                        "url": api_url,
                        "status": None,
                        "source_page": f"topic-range:{start_id}-{end_id}",
                        "capture_kind": "direct_lesson_api",
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                results.append(result)

                ok_count = len([item for item in results if item.get("status") == 200 and not item.get("parse_error")])
                failed_count = len(
                    [item for item in results if item.get("status") != 200 or item.get("parse_error") or item.get("error")]
                )
                if progress_every and (index == 1 or index == total or index % progress_every == 0):
                    print(
                        f"[{index}/{total}] topic {topic_id}: "
                        f"status={result.get('status')} ok={ok_count} failed={failed_count}",
                        flush=True,
                    )

                if progress_every and index % progress_every == 0:
                    _write_range_report(
                        processed_dir,
                        _range_report(
                            start_id=start_id,
                            end_id=end_id,
                            topic_ids=topic_ids,
                            skipped_existing=skipped_existing,
                            results=results,
                            interrupted=False,
                        ),
                    )

                if delay_seconds and index < total:
                    time.sleep(delay_seconds)
        except KeyboardInterrupt:
            interrupted = True
            print("\nInterrupted. Writing partial scan report before exiting.", flush=True)
        finally:
            context.close()

    report = _range_report(
        start_id=start_id,
        end_id=end_id,
        topic_ids=topic_ids,
        skipped_existing=skipped_existing,
        results=results,
        interrupted=interrupted,
    )
    _write_range_report(processed_dir, report)
    return report


def _extract_key_prerequisites(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    prereqs: dict[str, dict[str, Any]] = {}

    def add_prereqs(values: Any) -> None:
        for prereq in values or []:
            if not isinstance(prereq, dict):
                continue
            prereq_id = prereq.get("id")
            if prereq_id is None:
                continue
            key = str(prereq_id)
            prereqs[key] = {
                "id": int(prereq_id) if str(prereq_id).isdigit() else prereq_id,
                "name": prereq.get("name"),
                "urlSlug": prereq.get("urlSlug"),
            }

    for step in lesson.get("steps", []) or []:
        example = step.get("example")
        if isinstance(example, dict):
            add_prereqs(example.get("keyPrerequisites"))

        question = step.get("question")
        question_example = question.get("example") if isinstance(question, dict) else None
        if isinstance(question_example, dict):
            add_prereqs(question_example.get("keyPrerequisites"))

    return sorted(prereqs.values(), key=lambda item: str(item["id"]))


def _extract_math_fragments(*values: Any) -> list[str]:
    fragments: list[str] = []
    seen: set[str] = set()
    patterns = (
        re.compile(r"\[math\](.*?)\[/math\]", re.S),
        re.compile(r"\\\[(.*?)\\\]", re.S),
        re.compile(r"\\\((.*?)\\\)", re.S),
        re.compile(r"(\\begin\{[^}]+\}.*?\\end\{[^}]+\})", re.S),
    )
    for value in values:
        if not isinstance(value, str):
            continue
        for pattern in patterns:
            for match in pattern.finditer(value):
                fragment = match.group(1).strip()
                if fragment and fragment not in seen:
                    seen.add(fragment)
                    fragments.append(fragment)
    return fragments


def _choice_values(question: dict[str, Any]) -> list[dict[str, Any]]:
    choices = []
    for number in range(1, 6):
        key = f"choice{number}"
        value = question.get(key)
        if value is not None:
            choices.append({"number": number, "value": value})
    return choices


def _extract_steps_summary(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for step in lesson.get("steps", []) or []:
        step_type = step.get("type")
        content = step.get(step_type) if isinstance(step_type, str) else None
        if not isinstance(content, dict):
            content = {}
        summaries.append(
            {
                "id": step.get("id"),
                "number": step.get("number"),
                "type": step_type,
                "contentId": step.get("contentId"),
                "title": content.get("title") or content.get("exampleTitle"),
            }
        )
    return summaries


def _extract_content_blocks(lesson: dict[str, Any]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for step in lesson.get("steps", []) or []:
        step_type = step.get("type")
        base = {
            "kind": step_type,
            "step_id": step.get("id"),
            "number": step.get("number"),
            "type": step_type,
            "content_id": step.get("contentId"),
        }

        if isinstance(step.get("tutorial"), dict):
            tutorial = step["tutorial"]
            content = tutorial.get("content")
            blocks.append(
                {
                    **base,
                    "kind": "tutorial",
                    "title": tutorial.get("title"),
                    "content": content,
                    "math_fragments": _extract_math_fragments(content),
                }
            )

        if isinstance(step.get("example"), dict):
            example = step["example"]
            question = example.get("question")
            explanation = example.get("explanation")
            content = example.get("content") or example.get("body") or question or explanation
            blocks.append(
                {
                    **base,
                    "kind": "example",
                    "title": example.get("title"),
                    "content": content,
                    "question": question,
                    "explanation": explanation,
                    "key_prerequisites": example.get("keyPrerequisites") or [],
                    "math_fragments": _extract_math_fragments(content, question, explanation),
                }
            )

        if isinstance(step.get("question"), dict):
            question = step["question"]
            question_example = question.get("example") if isinstance(question.get("example"), dict) else {}
            body = question.get("body")
            content = question.get("content") or question.get("text") or body
            blocks.append(
                {
                    **base,
                    "kind": "question",
                    "title": question.get("exampleTitle"),
                    "body": body,
                    "content": content,
                    "example_title": question_example.get("title"),
                    "format": question.get("format"),
                    "difficulty": question.get("difficulty"),
                    "choices": _choice_values(question),
                    "answer": question.get("answer"),
                    "selects": question.get("selects") or [],
                    "input_answers": question.get("inputAnswers") or [],
                    "free_response": question.get("freeResponse"),
                    "key_prerequisites": question_example.get("keyPrerequisites") or [],
                    "math_fragments": _extract_math_fragments(content, body),
                }
            )

    return blocks


def parse_api_lesson_payload(payload: dict[str, Any], source_path: str) -> dict[str, Any] | None:
    lesson = payload.get("lesson", payload)
    if not isinstance(lesson, dict):
        return None

    topic = lesson.get("topic") if isinstance(lesson.get("topic"), dict) else {}
    topic_id = topic.get("id")
    if topic_id is None:
        return None

    title = topic.get("name")
    prerequisites = _extract_key_prerequisites(lesson)
    return {
        "topic_id": int(topic_id) if str(topic_id).isdigit() else topic_id,
        "title": title,
        "topic_name": title,
        "status": lesson.get("status"),
        "lesson_id": lesson.get("id"),
        "task_id": lesson.get("taskId"),
        "step_count": len(lesson.get("steps", []) or []),
        "steps": _extract_steps_summary(lesson),
        "content_blocks": _extract_content_blocks(lesson),
        "key_prerequisites": prerequisites,
        "prerequisites": prerequisites,
        "source_path": source_path,
    }


def parse_api_lesson_directory(api_dir: Path, processed_dir: Path) -> dict[str, int]:
    lessons: list[dict[str, Any]] = []
    contents: list[dict[str, Any]] = []
    for payload_path in sorted(api_dir.glob("api_lessons_*.json")):
        try:
            payload = json.loads(payload_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        parsed = parse_api_lesson_payload(payload, source_path=str(payload_path))
        if parsed:
            content_blocks = parsed.pop("content_blocks")
            lessons.append(parsed)
            contents.append(
                {
                    "topic_id": parsed["topic_id"],
                    "title": parsed["title"],
                    "topic_name": parsed["topic_name"],
                    "lesson_id": parsed["lesson_id"],
                    "task_id": parsed["task_id"],
                    "status": parsed["status"],
                    "source_path": parsed["source_path"],
                    "content_blocks": content_blocks,
                    "key_prerequisites": parsed["key_prerequisites"],
                }
            )

    processed_dir.mkdir(parents=True, exist_ok=True)
    (processed_dir / "api_lessons.json").write_text(json.dumps(lessons, indent=2), encoding="utf-8")
    (processed_dir / "api_lesson_content.json").write_text(json.dumps(contents, indent=2), encoding="utf-8")
    return {
        "api_lessons": len(lessons),
        "api_prerequisite_edges": sum(len(lesson.get("prerequisites", [])) for lesson in lessons),
        "api_content_blocks": sum(len(content.get("content_blocks", [])) for content in contents),
    }


def inspect_api_for_url(
    page: Page,
    context: BrowserContext,
    url: str,
    api_dir: Path,
    wait_until: str = "networkidle",
    timeout_ms: int = 45_000,
    include_events: bool = False,
) -> dict[str, Any]:
    captured: list[Response] = []

    def on_response(response: Response) -> None:
        if response.request.resource_type not in {"xhr", "fetch"}:
            return
        if _is_interesting_api_response(response, include_events=include_events):
            captured.append(response)

    page.on("response", on_response)
    final_url = url
    page_error: str | None = None
    try:
        page.goto(url, wait_until=wait_until, timeout=timeout_ms)
        final_url = page.url
    except Exception as exc:
        page_error = f"{type(exc).__name__}: {exc}"
        final_url = page.url
    finally:
        page.remove_listener("response", on_response)

    seen_urls: set[str] = set()
    saved: list[dict[str, Any]] = []
    for response in captured:
        if response.url in seen_urls:
            continue
        seen_urls.add(response.url)
        body = _read_response_body(response)
        saved.append(
            save_api_payload(
                api_dir=api_dir,
                url=response.url,
                status=response.status,
                content_type=response.headers.get("content-type"),
                body=body,
                source_page=final_url,
                capture_kind="network",
            )
        )

    direct_api_url = lesson_api_url_from_page_url(final_url)
    if direct_api_url and direct_api_url not in seen_urls:
        direct = _direct_fetch_lesson_api(
            context,
            api_url=direct_api_url,
            page_url=final_url,
            api_dir=api_dir,
            timeout_ms=timeout_ms,
        )
        if direct:
            saved.append(direct)

    return {
        "url": url,
        "final_url": final_url,
        "page_error": page_error,
        "api_responses": saved,
        "api_response_count": len(saved),
    }


def inspect_api_urls(
    urls: list[str],
    profile_dir: Path,
    api_dir: Path,
    processed_dir: Path,
    headless: bool = True,
    wait_until: str = "networkidle",
    timeout_ms: int = 45_000,
    include_events: bool = False,
) -> list[dict[str, Any]]:
    from playwright.sync_api import sync_playwright

    results: list[dict[str, Any]] = []

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            headless=headless,
        )
        page = context.new_page()
        for url in urls:
            results.append(
                inspect_api_for_url(
                    page=page,
                    context=context,
                    url=url,
                    api_dir=api_dir,
                    wait_until=wait_until,
                    timeout_ms=timeout_ms,
                    include_events=include_events,
                )
            )
        context.close()

    processed_dir.mkdir(parents=True, exist_ok=True)
    report_path = processed_dir / "api_report.json"
    report_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results
