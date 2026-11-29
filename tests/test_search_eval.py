import pytest

from eval.run_search_eval import (
    expected_rank, is_hit, is_rejected, leaked_titles, parse_accounts, split_titles, summarize,
)


def chunk(title, similarity, document_id=1):
    return {"title": title, "similarity": similarity, "document_id": document_id}


def test_split_titles_ignores_blanks():
    assert split_titles("서비스_배포_절차| 장애_대응_가이드 ") == ["서비스_배포_절차", "장애_대응_가이드"]
    assert split_titles("") == []


def test_parse_accounts():
    assert parse_accounts(["demo-a=3,4", "demo-b=3"]) == {"demo-a": [3, 4], "demo-b": [3]}
    with pytest.raises(ValueError):
        parse_accounts(["demo-a"])


def test_hit_requires_top3_and_threshold():
    candidates = [chunk("A", 0.5), chunk("B", 0.4), chunk("C", 0.35), chunk("정답", 0.34)]
    # 4등이면 하한과 상관없이 실패
    assert not is_hit(candidates, ["정답"], None)
    assert expected_rank(candidates, ["정답"]) == 4

    candidates = [chunk("정답", 0.28), chunk("B", 0.2)]
    assert is_hit(candidates, ["정답"], None)
    assert is_hit(candidates, ["정답"], 0.25)
    assert not is_hit(candidates, ["정답"], 0.3)


def test_hit_accepts_any_of_multiple_expected_docs():
    assert is_hit([chunk("장애_대응_가이드", 0.5)], ["서비스_배포_절차", "장애_대응_가이드"], 0.3)


def test_rejected_when_no_chunk_reaches_threshold():
    assert is_rejected([chunk("A", 0.29), chunk("B", 0.1)], 0.3)
    assert not is_rejected([chunk("A", 0.3)], 0.3)  # 하한과 같은 점수는 통과 (서비스와 동일)
    assert is_rejected([], 0.3)


def test_leak_detects_doc_outside_permission_and_blocked_title():
    candidates = [chunk("서비스_배포_절차", 0.5, 3), chunk("연차_휴가_규정", 0.4, 13)]
    assert leaked_titles(candidates, {3}, []) == ["연차_휴가_규정"]
    assert leaked_titles(candidates, {3, 13}, ["연차_휴가_규정"]) == ["연차_휴가_규정"]
    assert leaked_titles(candidates, {3, 13}, []) == []


def test_summarize_counts_per_threshold():
    results = [
        {"category": "direct", "expected": ["A"], "candidates": [chunk("A", 0.32)], "leaked": []},
        {"category": "paraphrase", "expected": ["A"], "candidates": [chunk("A", 0.27)], "leaked": []},
        {"category": "no_answer", "expected": [], "candidates": [chunk("A", 0.28)], "leaked": []},
    ]
    s = summarize(results, [0.25, 0.3])
    rows = dict(s["rows"])
    assert rows["hit@3 전체"] == [(2, 2), (1, 2)]
    assert rows["거절 no_answer"] == [(0, 1), (1, 1)]
    assert s["hit_no_floor"] == (2, 2)
    assert s["leaks"] == []
