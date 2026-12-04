"""
검색 평가 스크립트 (답변 생성 없이 검색 단계만 측정)

- search_eval_set.csv의 질문마다 실제 서비스 검색 함수(search_relevant_chunks_with_permission)를 호출
- 유사도 하한을 끈 상태로 상위 후보를 받아, 하한 값별 채점을 한 번의 검색으로 계산
- 권한 누수는 검색 SQL과 별도로 document_permissions를 직접 조회해 교차 확인

실행 (저장소 루트에서, DB 접속 정보와 OPENAI_API_KEY는 환경변수 / .env 사용)
    python eval/run_search_eval.py --account demo-a=3,4 --account demo-b=3

비용: 질문 1개당 임베딩 API 1회 (50문항 기준 수십 원 미만). LLM은 호출하지 않음.
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import csv
import io
import sys
from pathlib import Path
from typing import Optional

# app 패키지를 찾을 수 있도록 저장소 루트를 import 경로에 추가
# (로컬: eval/의 상위 폴더, 컨테이너: 작업 폴더 /app)
for _p in (Path.cwd(), Path(__file__).resolve().parents[1]):
    if (_p / "app").is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

TOP_K = 3            # 서비스가 LLM에 넘기는 청크 수와 동일
CANDIDATES = 10      # 정답 문서가 상위 3개 밖이면 몇 등인지 보려고 더 많이 받음
HIT_CATEGORIES = ("direct", "paraphrase", "mixed_scope")
REJECT_CATEGORIES = ("permission", "no_answer")
DEFAULT_CSV = Path(__file__).resolve().parent / "search_eval_set.csv"


# ---------- 채점 (DB / API 없이 동작하는 순수 함수) ----------

def split_titles(value: Optional[str]) -> list[str]:
    return [t.strip() for t in (value or "").split("|") if t.strip()]


def parse_accounts(values: list[str]) -> dict[str, list[int]]:
    """["demo-a=3,4", "demo-b=3"] → {"demo-a": [3, 4], "demo-b": [3]}"""
    accounts = {}
    for v in values:
        name, _, ids = v.partition("=")
        if not name or not ids:
            raise ValueError(f"--account 형식은 계정=그룹ID,그룹ID 입니다: {v}")
        accounts[name.strip()] = [int(i) for i in ids.split(",") if i.strip()]
    return accounts


def expected_rank(candidates: list[dict], expected: list[str]) -> Optional[int]:
    """정답 문서 청크가 처음 나온 순위 (1부터, 후보 안에 없으면 None)"""
    for i, c in enumerate(candidates, 1):
        if c["title"] in expected:
            return i
    return None


def is_hit(candidates: list[dict], expected: list[str], threshold: Optional[float]) -> bool:
    """상위 TOP_K 안에 정답 문서가 있고 하한을 넘었는가 (threshold=None이면 하한 무시)"""
    return any(
        c["title"] in expected and (threshold is None or c["similarity"] >= threshold)
        for c in candidates[:TOP_K]
    )


def is_rejected(candidates: list[dict], threshold: float) -> bool:
    """하한을 넘는 청크가 하나도 없으면 서비스는 '찾을 수 없음'으로 응답"""
    return not any(c["similarity"] >= threshold for c in candidates[:TOP_K])


def leaked_titles(candidates: list[dict], allowed_doc_ids: set[int], blocked: list[str]) -> list[str]:
    """계정이 볼 수 없는 문서가 후보에 섞였는가 (상위 3개가 아니라 받은 후보 전체를 검사)"""
    return sorted({
        c["title"] for c in candidates
        if c["document_id"] not in allowed_doc_ids or c["title"] in blocked
    })


def summarize(results: list[dict], thresholds: list[float]) -> dict:
    def ratio(rows, pred):
        return sum(1 for r in rows if pred(r)), len(rows)

    by_cat = {cat: [r for r in results if r["category"] == cat] for cat in HIT_CATEGORIES + REJECT_CATEGORIES}
    hit_rows = [r for r in results if r["category"] in HIT_CATEGORIES]
    reject_rows = [r for r in results if r["category"] in REJECT_CATEGORIES]

    summary = {"thresholds": thresholds, "rows": []}
    for cat in HIT_CATEGORIES:
        summary["rows"].append((f"hit@3 {cat}", [ratio(by_cat[cat], lambda r, t=t: is_hit(r["candidates"], r["expected"], t)) for t in thresholds]))
    summary["rows"].append(("hit@3 전체", [ratio(hit_rows, lambda r, t=t: is_hit(r["candidates"], r["expected"], t)) for t in thresholds]))
    for cat in REJECT_CATEGORIES:
        summary["rows"].append((f"거절 {cat}", [ratio(by_cat[cat], lambda r, t=t: is_rejected(r["candidates"], t)) for t in thresholds]))
    summary["rows"].append(("거절 전체", [ratio(reject_rows, lambda r, t=t: is_rejected(r["candidates"], t)) for t in thresholds]))
    summary["hit_no_floor"] = ratio(hit_rows, lambda r: is_hit(r["candidates"], r["expected"], None))
    summary["leaks"] = [r for r in results if r["leaked"]]
    return summary


# ---------- 출력 ----------

def _fmt(pair: tuple[int, int]) -> str:
    n, total = pair
    return f"{n}/{total} ({n / total:.0%})" if total else "-"


def print_summary(summary: dict, results: list[dict], show_threshold: float) -> None:
    ts = summary["thresholds"]
    print(f"\n== 검색 평가 결과: 질문 {len(results)}개, 상위 {TOP_K}개 채점, 후보 {CANDIDATES}개 ==")
    print(f"{'지표':<22}" + "".join(f"{'하한 ' + str(t):>16}" for t in ts))
    for name, pairs in summary["rows"]:
        print(f"{name:<22}" + "".join(f"{_fmt(p):>16}" for p in pairs))
    print(f"{'hit@3 하한 무시':<22}{_fmt(summary['hit_no_floor']):>16}")
    print(f"{'권한 누수':<22}{len(summary['leaks']):>16}건  (항상 0이어야 함)")
    for r in summary["leaks"]:
        print(f"  ! {r['id']} {r['account']} '{r['question']}' → {', '.join(r['leaked'])}")

    print(f"\n-- 하한 {show_threshold} 기준 실패한 질문 --")
    for r in results:
        if r["category"] in HIT_CATEGORIES:
            failed = not is_hit(r["candidates"], r["expected"], show_threshold)
        else:
            failed = not is_rejected(r["candidates"], show_threshold)
        if not failed:
            continue
        top = ", ".join(f"{c['title']} {c['similarity']:.3f}" for c in r["candidates"][:TOP_K]) or "(후보 없음)"
        rank = r["rank"] if r["rank"] else "-"
        print(f"  {r['id']:<4} [{r['category']}] {r['question']}  (정답 순위 {rank})  ← {top}")


def write_csv(path: Path, results: list[dict], thresholds: list[float]) -> None:
    header = ["id", "account", "category", "question", "expected_docs", "expected_rank"]
    for i in range(1, TOP_K + 1):
        header += [f"top{i}_title", f"top{i}_similarity"]
    header += ["hit@3_no_floor"] + [f"pass_{t}" for t in thresholds] + ["leaked"]

    # Excel에서 한글이 깨지지 않도록 BOM 포함
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        for r in results:
            row = [r["id"], r["account"], r["category"], r["question"], "|".join(r["expected"]), r["rank"] or ""]
            for i in range(TOP_K):
                c = r["candidates"][i] if i < len(r["candidates"]) else None
                row += [c["title"], f"{c['similarity']:.4f}"] if c else ["", ""]
            if r["category"] in HIT_CATEGORIES:
                row.append(is_hit(r["candidates"], r["expected"], None))
                row += [is_hit(r["candidates"], r["expected"], t) for t in thresholds]
            else:
                row.append("")
                row += [is_rejected(r["candidates"], t) for t in thresholds]
            row.append("|".join(r["leaked"]))
            w.writerow(row)


# ---------- 실행 ----------

def load_questions(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


async def fetch_visible_docs(group_ids: list[int]) -> dict[int, str]:
    """계정이 볼 수 있는 문서 {id: 제목} (검색 SQL과 별개로 권한 테이블을 직접 조회)"""
    from sqlalchemy import text
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(text("""
            SELECT DISTINCT d.id, d.title
            FROM public.documents d
            JOIN public.document_permissions dp ON dp.document_id = d.id
            WHERE d.is_deleted = false AND dp.group_id = ANY(:group_ids)
        """), {"group_ids": group_ids})).fetchall()
    return {int(r[0]): str(r[1]) for r in rows}


async def run(args) -> int:
    from app.config import settings
    from app.database import engine
    from app.service.rag_service import search_relevant_chunks_with_permission

    accounts = parse_accounts(args.account)
    questions = load_questions(args.csv)
    missing = sorted({q["account"] for q in questions} - accounts.keys())
    if missing:
        print(f"그룹 ID가 지정되지 않은 계정: {missing}  (--account 계정=그룹ID 로 추가)")
        return 2

    # 하한 적용 전 후보를 그대로 받기 위해 이 프로세스 안에서만 하한을 끔 (운영 서버 설정은 바뀌지 않음)
    settings.SEARCH_MIN_SIMILARITY = -1.0
    print(f"임베딩: {settings.EMBEDDING_PROVIDER}, 질문 파일: {args.csv}")

    visible = {name: await fetch_visible_docs(ids) for name, ids in accounts.items()}
    for name, docs in visible.items():
        print(f"  {name} (그룹 {accounts[name]}): 볼 수 있는 문서 {len(docs)}개")

    results = []
    try:
        for q in questions:
            expected = split_titles(q["expected_docs"])
            # 정답 제목이 그 계정에 안 보이면 채점 전에 알림 (제목 오타, 문서 미업로드 등)
            absent = [t for t in expected if t not in visible[q["account"]].values()]
            if absent:
                print(f"  ⚠ {q['id']}: 정답 문서가 {q['account']}에게 보이지 않음 {absent}")

            # 서비스 함수의 검색 로그는 숨기고 결과만 받음
            with contextlib.redirect_stdout(io.StringIO()):
                candidates = await search_relevant_chunks_with_permission(
                    q["question"], accounts[q["account"]], limit=CANDIDATES
                )
            results.append({
                **q,
                "expected": expected,
                "candidates": candidates,
                "rank": expected_rank(candidates, expected),
                "leaked": leaked_titles(candidates, set(visible[q["account"]]), split_titles(q["blocked_docs"])),
            })
            print(f"  {q['id']} 완료", end="\r")
    finally:
        await engine.dispose()

    summary = summarize(results, args.thresholds)
    print_summary(summary, results, args.show)
    write_csv(args.out, results, args.thresholds)
    print(f"\n질문별 기록: {args.out}")
    return 1 if summary["leaks"] else 0


def main() -> None:
    p = argparse.ArgumentParser(description="검색 평가 (검색 단계만, 답변 생성 없음)")
    p.add_argument("--account", action="append", required=True, help="계정=그룹ID,그룹ID (예: demo-a=3,4)")
    p.add_argument("--csv", type=Path, default=DEFAULT_CSV, help="질문 파일")
    p.add_argument("--out", type=Path, default=Path("search_eval_result.csv"), help="질문별 결과 CSV")
    p.add_argument("--thresholds", type=lambda s: [float(x) for x in s.split(",")], default=[0.25, 0.3, 0.32, 0.35])
    p.add_argument("--show", type=float, default=0.32, help="실패 목록을 보여 줄 하한")
    sys.exit(asyncio.run(run(p.parse_args())))


if __name__ == "__main__":
    main()
