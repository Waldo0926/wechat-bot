"""Tests for Q&A review_after dates, import/export round-trips, and due lists."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from wxbot import __main__ as cli, config, qa_reviews
from wxbot.kb import KB

QA_DIR = Path(__file__).resolve().parent.parent / "qa"


def test_every_qa_file_entry_has_valid_review_after_and_2026_only_items_are_due():
    files = sorted(QA_DIR.glob("*.json"))
    entries = qa_reviews.collect_file_reviews(files, as_of="2027-01-02")
    summary = qa_reviews.summarise_reviews(entries, as_of="2027-01-02")

    assert summary["total"] == 99
    assert summary["missing_count"] == 0
    assert summary["only_2026_count"] == 12
    assert summary["due_count"] == 12
    assert all(item["only_2026"] for item in summary["due"])
    assert summary["upcoming_count"] == 87


def test_import_and_export_round_trip_review_after_without_changing_answers(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    items = [
        {
            "phrases": ["学费怎么交"],
            "answer": "看官网缴费页。",
            "url": "https://www.monash.edu.my/fees",
            "review_after": "2026-12-01",
        },
        {
            "phrases": ["学校地址"],
            "answer": "Jalan Lagoon Selatan",
            "review_after": "2027-12-01",
        },
    ]
    assert kb.import_qa(items) == (2, 0, 0)
    exported = kb.export_qa()
    assert [e["review_after"] for e in exported] == ["2026-12-01", "2027-12-01"]
    assert [e["answer"] for e in exported] == ["看官网缴费页。", "Jalan Lagoon Selatan"]

    # Existing owner-set review date is preserved on a plain re-import.
    custom_ts = qa_reviews.parse_review_date("2028-06-01")
    kb.set_review(1, custom_ts)
    assert kb.import_qa(items) == (0, 0, 0)
    assert qa_reviews.format_review_date(kb.get_qa(1)["review_after"]) == "2028-06-01"


def test_import_fills_missing_review_after_on_existing_row(tmp_path):
    kb = KB(tmp_path / "kb.sqlite")
    kb.add_qa("图书馆几点关门", "晚上十点")
    assert kb.get_qa(1)["review_after"] is None

    kb.import_qa([
        {"phrases": ["图书馆几点关门"], "answer": "晚上十点", "review_after": "2027-12-01"}
    ])
    assert qa_reviews.format_review_date(kb.get_qa(1)["review_after"]) == "2027-12-01"
    assert kb.get_qa(1)["answer"] == "晚上十点"


def test_parse_review_date_rejects_invalid_strings():
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        qa_reviews.parse_review_date("2027/12/01")


def test_qa_reviews_cli_works_for_files_and_sqlite_db(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["wxbot", "qa-reviews", "--as-of", "2027-01-02", "--json"]
    )
    cli.main()
    file_out = json.loads(capsys.readouterr().out)
    assert file_out["missing_count"] == 0
    assert file_out["due_count"] == 12

    db_path = tmp_path / "kb.sqlite"
    kb = KB(db_path)
    kb.import_qa([
        {"phrases": ["测试到期"], "answer": "2026年标准", "review_after": "2026-12-01"},
        {"phrases": ["测试未到期"], "answer": "2027年标准", "review_after": "2027-12-01"},
        {"phrases": ["测试缺失"], "answer": "无日期"},
    ])
    monkeypatch.setattr(config, "DB_FILE", db_path)
    monkeypatch.setattr(
        sys, "argv", ["wxbot", "qa-reviews", "--db", "--as-of", "2027-01-02", "--json"]
    )
    cli.main()
    db_out = json.loads(capsys.readouterr().out)
    assert db_out["total"] == 3
    assert db_out["due_count"] == 1
    assert db_out["missing_count"] == 1
    assert db_out["upcoming_count"] == 1
