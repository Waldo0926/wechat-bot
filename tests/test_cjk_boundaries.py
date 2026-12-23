"""\\b is no boundary next to Chinese in Python, where 大 is a word character like any letter."""
from __future__ import annotations

import pytest

from wxbot import brain, watch
from wxbot.kb import tokens


@pytest.mark.parametrize("question", [
    "nottingham大学怎么申请", "Nottingham 大学怎么申请", "ucsi大学好吗", "去inti读预科", "taylor's学费多少"])
def test_other_universities_are_seen_next_to_chinese(question):
    assert brain.out_of_scope(question) == "other_uni"


@pytest.mark.parametrize("question", ["printing在哪", "international学生怎么选课", "monash和nottingham大学有什么区别"])
def test_longer_words_and_monash_questions_are_left_alone(question):
    assert brain.out_of_scope(question) is None


def test_a_level_is_one_token_with_or_without_a_space():
    for question in ("最多可以选level 3吗", "最多可以选 level 3 吗", "选level3的课"):
        assert "level3" in tokens(question), question


def test_written_dates_are_seen_next_to_chinese():
    for text in ("截止日是2027-10-04之前", "10 May截止", "5 月 11 日"):
        assert watch._WRITTEN_DATE.search(text), text
    assert not watch._WRITTEN_DATE.search("每学期最少 18 学分")
