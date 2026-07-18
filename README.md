# MathAcademy Mapper

Small, browser-backed mapper for MathAcademy pages that your own logged-in account can normally access.

It does four things:

- Reuses a local Playwright browser profile so you can log in manually once.
- Visits seed URLs and saves raw HTML to `data/raw/`.
- Classifies pages as lesson, progress/KG, login/redirect, locked/unavailable, or unknown.
- Parses saved HTML into structured JSON in `data/processed/`.

This intentionally does not bypass locks, CAPTCHA, bot checks, or account permissions. It maps and extracts content the active session can load.

## Agent Context / Handoff

This project started as a simple Math Academy scraper, but the scraper itself is now mostly working. The important current milestone is that it can combine two different structures:

- Course order: `Course -> Units -> Modules/Sections -> Topics`
- Knowledge graph order: `Prerequisite topic -> Dependent topic`

Those are intentionally separate. Course order tells us how Math Academy sequences topics for a student. The prerequisite graph tells us what each topic depends on and what it unlocks.

Current processed state in `data/processed/`:

- `course_maps.json`: 4 mapped courses from the Mathematics for Machine Learning sequence.
- `course_topics.json`: 1,341 ordered course-topic positions.
- `api_lessons.json`: 1,389 parsed lesson API records.
- `api_lesson_content.json`: 1,389 lessons with 16,195 extracted content blocks.
- `knowledge_graph.json`: 1,471 topic nodes and 4,124 prerequisite edges.

Mapped courses:

- Course `113`: Mathematical Foundations I, 357 topics.
- Course `111`: Mathematical Foundations II, 360 topics.
- Course `136`: Mathematical Foundations III, 323 topics.
- Course `145`: Mathematics for Machine Learning, 301 topics.

Key discoveries:

- Accessible topic pages expose clean JSON at `/api/lessons/{topic_id}`.
- The lesson payload shape is `data["lesson"]["topic"]` and `data["lesson"]["steps"]`.
- Step content can appear under `step["tutorial"]`, `step["example"]`, or `step["question"]`.
- Prerequisites can appear under `step["example"]["keyPrerequisites"]` and also under `step["question"]["example"]["keyPrerequisites"]`.
- Math Academy inline math uses markup like `[math]...[/math]`; keep that raw markup for now. Rendering conversion should happen later in the app layer.

The current parser writes lesson metadata for graph building and a separate content file for the future app:

- `api_lessons.json` keeps `topic_id`, `topic_name`, `steps`, `prerequisites`, and source metadata.
- `api_lesson_content.json` keeps `topic_id`, `title`, `lesson_id`, `content_blocks`, and `key_prerequisites`.

The next real milestone is not random graph expansion. The next step is to use the mapped course topics as the spine:

1. Keep fetching missing lesson APIs from `course_topics.json`.
2. Re-run `parse-api-lessons`.
3. Re-run `build-graph`.
4. Build an app that can show both:
   - Course view: `Foundations II -> Unit 1 -> Section 1.1 -> Topic 1.1.1`
   - Graph view: `This topic depends on A, B, C and unlocks X, Y, Z`

The eventual AI layer should attach to each topic:

- original Math Academy explanation
- intuition-first explanation
- formal/proof explanation
- prerequisite recap
- generated practice

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

## 1. Create a logged-in browser profile

```bash
python -m scraper.cli login
```

Log in normally in the opened browser. When done, return to the terminal and press Enter.

## 2. Probe a few URLs

```bash
python -m scraper.cli probe \
  "https://www.mathacademy.com/tasks/8480816/topics/434/review" \
  "https://www.mathacademy.com/courses/multivariable-calculus" \
  "https://www.mathacademy.com/topics/1920?courseId=145"
```

The command writes:

- raw HTML files under `data/raw/`
- per-page metadata JSON next to each raw file
- an access report at `data/processed/access_report.json`

## 3. Map Course Progress Pages

Course progress pages expose the ordered course structure as HTML:

```bash
python -m scraper.cli map-course --headed \
  "https://www.mathacademy.com/courses/113/progress" \
  "https://www.mathacademy.com/courses/111/progress" \
  "https://www.mathacademy.com/courses/136/progress" \
  "https://www.mathacademy.com/courses/145/progress"
```

This writes:

- `data/processed/course_maps.json`: nested `course -> units -> modules -> topics`
- `data/processed/course_topics.json`: flat ordered topic list
- `data/processed/map_course_report.json`: fetch and parse summary

Each topic record includes `course_id`, `unit_id`, module number/title, topic order number, topic ID, title, URL, and progress color.

Fetch lesson JSON for the mapped course topics:

```bash
python -m scraper.cli fetch-lessons-from-course --limit 50 --delay-seconds 0.1
python -m scraper.cli parse-api-lessons
python -m scraper.cli build-graph
```

This writes `data/processed/fetch_course_lessons_report.json`. After `build-graph`, topic nodes include `course_positions` when the topic appears in a mapped course.

## 4. Parse all saved raw HTML

```bash
python -m scraper.cli parse-raw
```

The parsed output goes to:

- `data/processed/lessons.json`
- `data/processed/knowledge_graphs.json`
- `data/processed/discovered_links.json`

## 5. Inspect lesson API JSON

Topic pages can expose clean lesson JSON through `/api/lessons/{topic_id}`. Capture it with:

```bash
python -m scraper.cli inspect-api \
  "https://www.mathacademy.com/topics/1920?courseId=145"
```

This writes:

- API payloads under `data/api/`
- metadata next to each payload
- `data/processed/api_report.json`

By default it skips noisy `/events` endpoints. Add `--include-events` if you need those.

## Current discovery

Observed topic pages call:

```text
/api/lessons/{topic_id}
```

This endpoint appears to return the structured lesson payload for accessible topics.

## 6. Fetch lesson APIs from discovered topics

After probing course or progress pages and running `parse-raw`, fetch lesson JSON for discovered topic links:

```bash
python -m scraper.cli fetch-lessons-from-links --limit 20
python -m scraper.cli parse-api-lessons
```

This writes:

- `data/processed/fetch_lessons_report.json`
- lesson API payloads under `data/api/`
- normalized lesson metadata at `data/processed/api_lessons.json`
- extracted lesson text/math content at `data/processed/api_lesson_content.json`

The fetcher only uses topic IDs already discovered in saved pages. It skips existing successful lesson payloads unless you pass `--force`.

## 7. Scan a bounded topic ID range

If discovery is sparse, you can test whether topic IDs are clustered numerically:

```bash
python -m scraper.cli scan-topic-range 1900 2000 --headed
python -m scraper.cli parse-api-lessons
python -m scraper.cli build-graph
```

The scanner fetches `/api/lessons/{topic_id}` for that bounded range using your normal logged-in session. It prints progress as it runs and writes `data/processed/scan_topic_range_report.json` with status counts and 100-ID bucket stats. If interrupted with Ctrl-C, it keeps a partial report.

For a quick smoke test, start tiny:

```bash
python -m scraper.cli scan-topic-range 1900 1910 --delay-seconds 0 --progress-every 1
```

By default, it refuses ranges larger than 200 IDs. Increase that only intentionally:

```bash
python -m scraper.cli scan-topic-range 0 2000 --max-count 2001 --delay-seconds 0.5
```

## 8. Build a prerequisite graph

If lesson pages expose prerequisite topic links, you can reconstruct a graph locally:

```bash
python -m scraper.cli build-graph
```

This writes `data/processed/knowledge_graph.json` with:

- `nodes`: topics found from lesson pages and topic links
- `edges`: prerequisite relationships as `prerequisite -> dependent topic`
- `stats`: counts for quick sanity checks

## 9. Expand from the graph frontier

After building a graph, many prerequisite topic nodes may not have lesson payloads saved yet. Fetch the missing graph topics:

```bash
python -m scraper.cli fetch-missing-graph-lessons --limit 50 --delay-seconds 0.1
python -m scraper.cli parse-api-lessons
python -m scraper.cli build-graph
```

Repeat that loop to grow from discovered prerequisites instead of scanning numeric ranges blindly.

This writes `data/processed/fetch_missing_graph_lessons_report.json`.

## Useful options

```bash
python -m scraper.cli probe --headed "https://www.mathacademy.com/courses/113/progress?unitId=709"
python -m scraper.cli probe --profile browser-profile --raw-dir data/raw "https://..."
python -m scraper.cli parse-raw --raw-dir data/raw --processed-dir data/processed
```

## Suggested first run

Start with exactly three pages:

1. One lesson/review you can already open.
2. One course progress page after enrolling.
3. One topic link from that course.

Then inspect `data/processed/access_report.json` to see whether enrollment exposed lesson content or only metadata.
