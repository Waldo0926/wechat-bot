"""Q&A review-date parsing and due-list reporting.

Each curated Q&A entry in ``qa/*.json`` (and the ``qa`` table in ``kb.sqlite``)
can carry an ISO ``YYYY-MM-DD`` ``review_after`` date so time-sensitive answers
are reviewed annually (every December) without ever rewriting answers
automatically.
"""
from __future__ import annotations

import datetime
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .kb import KB

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_review_date(value: str | int | float | None) -> float | None:
    """Convert an ISO YYYY-MM-DD date string or epoch timestamp to a UTC epoch float."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not _ISO_DATE.fullmatch(text):
        raise ValueError(f"invalid review_after date {value!r}; expected YYYY-MM-DD")
    dt = datetime.datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    return dt.timestamp()


def format_review_date(ts: float | None) -> str | None:
    """Format an epoch timestamp as an ISO YYYY-MM-DD date in UTC."""
    if ts is None:
        return None
    return datetime.datetime.fromtimestamp(float(ts), tz=datetime.timezone.utc).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class ReviewEntry:
    source: str
    question: str
    review_after: str | None
    status: str  # "due" | "missing" | "upcoming"
    only_2026: bool = False
    qa_id: int | None = None


def _mentions_only_2026(text: str) -> bool:
    return "2026" in text and "2027" not in text


def collect_file_reviews(files: list[Path], *, as_of: str) -> list[ReviewEntry]:
    """Read Q&A JSON files and classify each entry against ``as_of`` (YYYY-MM-DD)."""
    parse_review_date(as_of)  # validate format
    entries: list[ReviewEntry] = []
    for path in files:
        items = json.loads(path.read_text(encoding="utf-8"))
        for item in items:
            phrases = item.get("phrases") or []
            question = phrases[0] if phrases else ""
            raw = item.get("review_after")
            review_str = str(raw).strip() if raw not in (None, "") else None
            if review_str is not None:
                parse_review_date(review_str)
                status = "due" if review_str <= as_of else "upcoming"
            else:
                status = "missing"
            blob = f"{item.get('answer', '')} {' '.join(phrases)}"
            entries.append(
                ReviewEntry(
                    source=path.name,
                    question=question,
                    review_after=review_str,
                    status=status,
                    only_2026=_mentions_only_2026(blob),
                )
            )
    return entries


def collect_db_reviews(kb: KB, *, as_of: str) -> list[ReviewEntry]:
    """Read all Q&A rows from ``kb`` and classify each against ``as_of`` (YYYY-MM-DD)."""
    parse_review_date(as_of)
    rows = kb.db.execute(
        "SELECT qa.id, qa.answer, qa.review_after, "
        "(SELECT text FROM qa_phrase WHERE qa_id=qa.id ORDER BY id LIMIT 1) AS question "
        "FROM qa ORDER BY qa.id"
    ).fetchall()
    entries: list[ReviewEntry] = []
    for row in rows:
        review_str = format_review_date(row["review_after"])
        if review_str is None:
            status = "missing"
        else:
            status = "due" if review_str <= as_of else "upcoming"
        question = row["question"] or ""
        blob = f"{row['answer'] or ''} {question}"
        entries.append(
            ReviewEntry(
                source="kb.sqlite",
                question=question,
                review_after=review_str,
                status=status,
                only_2026=_mentions_only_2026(blob),
                qa_id=int(row["id"]),
            )
        )
    return entries


def summarise_reviews(entries: list[ReviewEntry], *, as_of: str) -> dict[str, Any]:
    due = sorted(
        [e for e in entries if e.status == "due"],
        key=lambda e: (e.review_after or "", e.source, e.question),
    )
    missing = [e for e in entries if e.status == "missing"]
    upcoming = sorted(
        [e for e in entries if e.status == "upcoming"],
        key=lambda e: (e.review_after or "", e.source, e.question),
    )
    return {
        "as_of": as_of,
        "total": len(entries),
        "due_count": len(due),
        "missing_count": len(missing),
        "upcoming_count": len(upcoming),
        "only_2026_count": sum(1 for e in entries if e.only_2026),
        "due": [asdict(e) for e in due],
        "missing": [asdict(e) for e in missing],
        "upcoming": [asdict(e) for e in upcoming],
    }


def format_report(summary: dict[str, Any], *, include_upcoming: bool = False) -> str:
    lines = [
        f"Q&A review status as of {summary['as_of']}: "
        f"total={summary['total']}, due={summary['due_count']}, "
        f"missing={summary['missing_count']}, upcoming={summary['upcoming_count']} "
        f"(2026-only mentions={summary['only_2026_count']})"
    ]
    if summary["due"]:
        lines.append("\nDue for review:")
        for item in summary["due"]:
            tag = " [2026-only]" if item["only_2026"] else ""
            prefix = f"#{item['qa_id']} " if item["qa_id"] is not None else ""
            lines.append(f"  - [{item['review_after']}] {item['source']} {prefix}{item['question']}{tag}")
    if summary["missing"]:
        lines.append("\nMissing review_after date:")
        for item in summary["missing"]:
            prefix = f"#{item['qa_id']} " if item["qa_id"] is not None else ""
            lines.append(f"  - {item['source']} {prefix}{item['question']}")
    if include_upcoming and summary["upcoming"]:
        lines.append("\nUpcoming:")
        for item in summary["upcoming"]:
            prefix = f"#{item['qa_id']} " if item["qa_id"] is not None else ""
            lines.append(f"  - [{item['review_after']}] {item['source']} {prefix}{item['question']}")
    return "\n".join(lines)
