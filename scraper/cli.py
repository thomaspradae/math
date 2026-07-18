from __future__ import annotations

import argparse
import json
from pathlib import Path

from scraper.parse import parse_raw_directory
from scraper.graph import write_graph


DEFAULT_PROFILE_DIR = Path("browser-profile")
DEFAULT_RAW_DIR = Path("data/raw")
DEFAULT_API_DIR = Path("data/api")
DEFAULT_PROCESSED_DIR = Path("data/processed")


def cmd_login(args: argparse.Namespace) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=str(args.profile),
            headless=False,
        )
        page = context.new_page()
        page.goto(args.login_url, wait_until="domcontentloaded")
        input("Log in in the opened browser, then press Enter here to close it...")
        context.close()


def cmd_probe(args: argparse.Namespace) -> None:
    from scraper.fetch import fetch_urls

    results = fetch_urls(
        urls=args.urls,
        profile_dir=Path(args.profile),
        raw_dir=Path(args.raw_dir),
        headless=not args.headed,
        wait_until=args.wait_until,
        timeout_ms=args.timeout_ms,
    )

    processed_dir = Path(args.processed_dir)
    processed_dir.mkdir(parents=True, exist_ok=True)
    report_path = processed_dir / "access_report.json"
    report_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    print(f"\nWrote {report_path}")


def cmd_inspect_api(args: argparse.Namespace) -> None:
    from scraper.api import inspect_api_urls

    results = inspect_api_urls(
        urls=args.urls,
        profile_dir=Path(args.profile),
        api_dir=Path(args.api_dir),
        processed_dir=Path(args.processed_dir),
        headless=not args.headed,
        wait_until=args.wait_until,
        timeout_ms=args.timeout_ms,
        include_events=args.include_events,
    )
    print(json.dumps(results, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'api_report.json'}")


def cmd_fetch_lessons_from_links(args: argparse.Namespace) -> None:
    from scraper.api import fetch_lesson_apis_from_links

    report = fetch_lesson_apis_from_links(
        profile_dir=Path(args.profile),
        api_dir=Path(args.api_dir),
        processed_dir=Path(args.processed_dir),
        limit=args.limit,
        force=args.force,
        headless=not args.headed,
        delay_seconds=args.delay_seconds,
        timeout_ms=args.timeout_ms,
    )
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'fetch_lessons_report.json'}")


def cmd_fetch_missing_graph_lessons(args: argparse.Namespace) -> None:
    from scraper.api import fetch_missing_graph_lessons

    report = fetch_missing_graph_lessons(
        profile_dir=Path(args.profile),
        api_dir=Path(args.api_dir),
        processed_dir=Path(args.processed_dir),
        limit=args.limit,
        force=args.force,
        headless=not args.headed,
        delay_seconds=args.delay_seconds,
        timeout_ms=args.timeout_ms,
        progress_every=args.progress_every,
    )
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'fetch_missing_graph_lessons_report.json'}")


def cmd_fetch_lessons_from_course(args: argparse.Namespace) -> None:
    from scraper.api import fetch_lesson_apis_from_course_topics

    report = fetch_lesson_apis_from_course_topics(
        profile_dir=Path(args.profile),
        api_dir=Path(args.api_dir),
        processed_dir=Path(args.processed_dir),
        limit=args.limit,
        force=args.force,
        headless=not args.headed,
        delay_seconds=args.delay_seconds,
        timeout_ms=args.timeout_ms,
        progress_every=args.progress_every,
    )
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'fetch_course_lessons_report.json'}")


def cmd_scan_topic_range(args: argparse.Namespace) -> None:
    from scraper.api import fetch_lesson_api_range

    report = fetch_lesson_api_range(
        profile_dir=Path(args.profile),
        api_dir=Path(args.api_dir),
        processed_dir=Path(args.processed_dir),
        start_id=args.start_id,
        end_id=args.end_id,
        force=args.force,
        headless=not args.headed,
        delay_seconds=args.delay_seconds,
        timeout_ms=args.timeout_ms,
        max_count=args.max_count,
        progress_every=args.progress_every,
    )
    print(json.dumps({key: value for key, value in report.items() if key != "results"}, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'scan_topic_range_report.json'}")


def cmd_parse_api_lessons(args: argparse.Namespace) -> None:
    from scraper.api import parse_api_lesson_directory

    summary = parse_api_lesson_directory(Path(args.api_dir), Path(args.processed_dir))
    print(json.dumps(summary, indent=2))


def cmd_parse_raw(args: argparse.Namespace) -> None:
    summary = parse_raw_directory(Path(args.raw_dir), Path(args.processed_dir))
    print(json.dumps(summary, indent=2))


def cmd_build_graph(args: argparse.Namespace) -> None:
    stats = write_graph(Path(args.processed_dir))
    print(json.dumps(stats, indent=2))


def cmd_map_course(args: argparse.Namespace) -> None:
    from scraper.course import map_course_urls

    summary = map_course_urls(
        urls=args.urls,
        profile_dir=Path(args.profile),
        raw_dir=Path(args.raw_dir),
        processed_dir=Path(args.processed_dir),
        headless=not args.headed,
        wait_until=args.wait_until,
        timeout_ms=args.timeout_ms,
    )
    print(json.dumps({key: value for key, value in summary.items() if key != "fetch_results"}, indent=2))
    print(f"\nWrote {Path(args.processed_dir) / 'course_maps.json'}")
    print(f"Wrote {Path(args.processed_dir) / 'course_topics.json'}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mathacademy-mapper",
        description="Map and parse MathAcademy pages available to your logged-in browser session.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    login = subparsers.add_parser("login", help="Open a persistent browser profile and log in manually.")
    login.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    login.add_argument("--login-url", default="https://www.mathacademy.com/login")
    login.set_defaults(func=cmd_login)

    probe = subparsers.add_parser("probe", help="Fetch and classify one or more URLs with the saved browser session.")
    probe.add_argument("urls", nargs="+")
    probe.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    probe.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    probe.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    probe.add_argument("--headed", action="store_true", help="Show Chromium while probing.")
    probe.add_argument("--wait-until", default="networkidle", choices=["commit", "domcontentloaded", "load", "networkidle"])
    probe.add_argument("--timeout-ms", type=int, default=45_000)
    probe.set_defaults(func=cmd_probe)

    map_course = subparsers.add_parser(
        "map-course",
        help="Fetch course progress pages and parse ordered units/modules/topics.",
    )
    map_course.add_argument("urls", nargs="+")
    map_course.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    map_course.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    map_course.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    map_course.add_argument("--headed", action="store_true", help="Show Chromium while mapping.")
    map_course.add_argument(
        "--wait-until",
        default="networkidle",
        choices=["commit", "domcontentloaded", "load", "networkidle"],
    )
    map_course.add_argument("--timeout-ms", type=int, default=45_000)
    map_course.set_defaults(func=cmd_map_course)

    inspect_api = subparsers.add_parser(
        "inspect-api",
        help="Load pages and save JSON API responses visible to the logged-in browser session.",
    )
    inspect_api.add_argument("urls", nargs="+")
    inspect_api.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    inspect_api.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    inspect_api.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    inspect_api.add_argument("--headed", action="store_true", help="Show Chromium while inspecting.")
    inspect_api.add_argument(
        "--include-events",
        action="store_true",
        help="Also save noisy task event endpoints.",
    )
    inspect_api.add_argument("--wait-until", default="networkidle", choices=["commit", "domcontentloaded", "load", "networkidle"])
    inspect_api.add_argument("--timeout-ms", type=int, default=45_000)
    inspect_api.set_defaults(func=cmd_inspect_api)

    fetch_lessons = subparsers.add_parser(
        "fetch-lessons-from-links",
        help="Fetch /api/lessons/{topic_id} for topic IDs in discovered_links.json.",
    )
    fetch_lessons.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    fetch_lessons.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    fetch_lessons.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    fetch_lessons.add_argument("--limit", type=int, default=None)
    fetch_lessons.add_argument("--force", action="store_true", help="Refetch lessons already saved under data/api.")
    fetch_lessons.add_argument("--headed", action="store_true", help="Show Chromium while fetching.")
    fetch_lessons.add_argument("--delay-seconds", type=float, default=0.2)
    fetch_lessons.add_argument("--timeout-ms", type=int, default=45_000)
    fetch_lessons.set_defaults(func=cmd_fetch_lessons_from_links)

    fetch_graph = subparsers.add_parser(
        "fetch-missing-graph-lessons",
        help="Fetch /api/lessons/{topic_id} for topic nodes in knowledge_graph.json that are not saved yet.",
    )
    fetch_graph.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    fetch_graph.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    fetch_graph.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    fetch_graph.add_argument("--limit", type=int, default=None)
    fetch_graph.add_argument("--force", action="store_true", help="Refetch lessons already saved under data/api.")
    fetch_graph.add_argument("--headed", action="store_true", help="Show Chromium while fetching.")
    fetch_graph.add_argument("--delay-seconds", type=float, default=0.1)
    fetch_graph.add_argument("--timeout-ms", type=int, default=45_000)
    fetch_graph.add_argument("--progress-every", type=int, default=1)
    fetch_graph.set_defaults(func=cmd_fetch_missing_graph_lessons)

    fetch_course = subparsers.add_parser(
        "fetch-lessons-from-course",
        help="Fetch /api/lessons/{topic_id} for topic IDs in course_topics.json.",
    )
    fetch_course.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    fetch_course.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    fetch_course.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    fetch_course.add_argument("--limit", type=int, default=None)
    fetch_course.add_argument("--force", action="store_true", help="Refetch lessons already saved under data/api.")
    fetch_course.add_argument("--headed", action="store_true", help="Show Chromium while fetching.")
    fetch_course.add_argument("--delay-seconds", type=float, default=0.1)
    fetch_course.add_argument("--timeout-ms", type=int, default=45_000)
    fetch_course.add_argument("--progress-every", type=int, default=1)
    fetch_course.set_defaults(func=cmd_fetch_lessons_from_course)

    scan_range = subparsers.add_parser(
        "scan-topic-range",
        help="Fetch /api/lessons/{topic_id} for a bounded numeric topic ID range.",
    )
    scan_range.add_argument("start_id", type=int)
    scan_range.add_argument("end_id", type=int)
    scan_range.add_argument("--profile", default=str(DEFAULT_PROFILE_DIR))
    scan_range.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    scan_range.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    scan_range.add_argument("--force", action="store_true", help="Refetch lessons already saved under data/api.")
    scan_range.add_argument("--headed", action="store_true", help="Show Chromium while fetching.")
    scan_range.add_argument("--delay-seconds", type=float, default=0.25)
    scan_range.add_argument("--timeout-ms", type=int, default=45_000)
    scan_range.add_argument("--progress-every", type=int, default=1)
    scan_range.add_argument(
        "--max-count",
        type=int,
        default=200,
        help="Safety cap for range size. Increase intentionally for larger scans.",
    )
    scan_range.set_defaults(func=cmd_scan_topic_range)

    parse_api = subparsers.add_parser(
        "parse-api-lessons",
        help="Normalize saved /api/lessons payloads into data/processed/api_lessons.json.",
    )
    parse_api.add_argument("--api-dir", default=str(DEFAULT_API_DIR))
    parse_api.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    parse_api.set_defaults(func=cmd_parse_api_lessons)

    parse_raw = subparsers.add_parser("parse-raw", help="Parse all saved raw HTML files into structured JSON.")
    parse_raw.add_argument("--raw-dir", default=str(DEFAULT_RAW_DIR))
    parse_raw.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    parse_raw.set_defaults(func=cmd_parse_raw)

    build_graph = subparsers.add_parser(
        "build-graph",
        help="Build a topic prerequisite graph from parsed lessons and discovered topic links.",
    )
    build_graph.add_argument("--processed-dir", default=str(DEFAULT_PROCESSED_DIR))
    build_graph.set_defaults(func=cmd_build_graph)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
