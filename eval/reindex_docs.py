"""
평가용 재인덱싱 스크립트 (Spring / Redis 없이 문서 원본을 다시 청킹·임베딩)

- 폴더 안의 .md / .txt 파일 중, 파일 이름(확장자 제외)이 DB의 문서 제목과 같은 것만 처리
- 본문은 Spring과 같은 방식으로 읽음 (UTF-8, 실패하면 MS949)
- 서비스의 인덱싱 함수(process_and_store_document)를 그대로 호출 → 청킹 방식을 바꾸면 그 결과가 그대로 반영됨
- 문서 ID와 권한은 DB에 있는 그대로 두고 document_chunks만 교체

실행 (저장소 루트에서)
    python eval/reindex_docs.py --docs "<데모 문서 폴더>" --dry-run   # 어떤 파일이 어느 문서로 가는지 확인
    python eval/reindex_docs.py --docs "<데모 문서 폴더>"

안전장치: 운영 DB를 실수로 바꾸지 않도록 POSTGRES_HOST가 localhost가 아니면 실행하지 않음 (--allow-remote로 해제)
비용: 문서당 임베딩 API 1회 (데모 문서 17개 기준 몇 원 수준)
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import io
import sys
from pathlib import Path

for _p in (Path.cwd(), Path(__file__).resolve().parents[1]):
    if (_p / "app").is_dir() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def decode_like_spring(raw: bytes) -> str:
    """Spring DocumentTextExtractor.decodeText와 같은 규칙 (UTF-8 엄격 → 실패 시 MS949)"""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp949")


def match_files(docs_dir: Path, titles: dict[str, int]) -> list[tuple[int, str, Path]]:
    """폴더(하위 폴더 포함)에서 제목이 같은 파일을 찾아 (문서 ID, 제목, 경로) 목록으로"""
    matched = []
    for path in sorted(docs_dir.rglob("*")):
        if path.suffix.lower() in (".md", ".txt") and path.stem in titles:
            matched.append((titles[path.stem], path.stem, path))
    return matched


async def fetch_titles() -> dict[str, int]:
    """삭제되지 않은 문서 {제목: ID}. 같은 제목이 여럿이면 실행을 멈춤"""
    from sqlalchemy import text
    from app.database import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        rows = (await session.execute(text(
            "SELECT id, title FROM public.documents WHERE is_deleted = false"
        ))).fetchall()
    titles: dict[str, int] = {}
    for doc_id, title in rows:
        if title in titles:
            raise RuntimeError(f"삭제되지 않은 같은 제목 문서가 여러 개입니다: {title}")
        titles[str(title)] = int(doc_id)
    return titles


async def run(args) -> int:
    from app.config import settings
    from app.database import engine, init_db
    from app.service.rag_service import process_and_store_document

    if settings.POSTGRES_HOST not in LOCAL_HOSTS and not args.allow_remote:
        print(f"POSTGRES_HOST={settings.POSTGRES_HOST} 는 로컬이 아닙니다. 운영 DB 보호를 위해 중단합니다.")
        return 2

    print(f"DB: {settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}, 임베딩: {settings.EMBEDDING_PROVIDER}")
    try:
        # document_chunks 테이블이 없으면 만들고, 있으면 벡터 차원이 현재 임베딩 모델과 같은지 확인 (서버 기동 시와 같은 검사)
        await init_db()
        titles = await fetch_titles()
        matched = match_files(args.docs, titles)
        unmatched = sorted(set(titles) - {t for _, t, _ in matched})
        for doc_id, title, path in matched:
            print(f"  {doc_id:>4}  {title}  ← {path.relative_to(args.docs)}")
        if unmatched:
            print(f"  파일이 없어 건너뛰는 문서: {unmatched}")
        if args.dry_run:
            return 0

        for doc_id, title, path in matched:
            content = decode_like_spring(path.read_bytes())
            with contextlib.redirect_stdout(io.StringIO()):
                await process_and_store_document(doc_id, content)
            print(f"  재인덱싱 완료: {doc_id} {title}")
    finally:
        await engine.dispose()
    print(f"\n{len(matched)}개 문서 재인덱싱 완료. 이어서 run_search_eval.py로 측정하세요.")
    return 0


def main() -> None:
    p = argparse.ArgumentParser(description="평가용 재인덱싱 (로컬 DB 전용)")
    p.add_argument("--docs", type=Path, default=Path(__file__).resolve().parent / "demo_docs",
                   help="문서 원본 폴더 (하위 폴더 포함, 기본: eval/demo_docs)")
    p.add_argument("--dry-run", action="store_true", help="매칭 결과만 보여 주고 끝냄")
    p.add_argument("--allow-remote", action="store_true", help="로컬이 아닌 DB에도 실행 (주의)")
    sys.exit(asyncio.run(run(p.parse_args())))


if __name__ == "__main__":
    main()
