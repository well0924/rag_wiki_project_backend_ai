-- 로컬 평가 DB용 최소 스키마 + 데모 데이터 (운영 DB와 같은 그룹 ID / 문서 ID)
-- - 검색과 평가에 필요한 컬럼만 만듦 (Spring이 쓰는 전체 스키마가 아님 → Spring을 이 DB에 연결하지 말 것)
-- - 운영 기준 (2026-11-29 확인): 플랫폼개발팀=3, 경영지원팀=4, 문서 ID는 아래와 같음
-- - 예전 검증용 문서(1, 2)는 데모 계정이 속하지 않은 그룹이라 평가 결과에 영향이 없어 넣지 않음
-- - document_chunks는 AI 서버의 init_db()가 만들고, 청크는 reindex_docs.py가 채움
-- 실행: psql -U postgres -d wiki -f eval/local_seed.sql  (여러 번 실행해도 같은 상태)

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.user_groups (
    id BIGINT PRIMARY KEY,
    group_name VARCHAR(100) NOT NULL
);

CREATE TABLE IF NOT EXISTS public.documents (
    id BIGINT PRIMARY KEY,
    title VARCHAR(255) NOT NULL,
    is_deleted BOOLEAN NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS public.document_permissions (
    id BIGSERIAL PRIMARY KEY,
    document_id BIGINT NOT NULL,
    group_id BIGINT NOT NULL,
    UNIQUE (document_id, group_id)
);

INSERT INTO public.user_groups (id, group_name) VALUES
    (3, '플랫폼개발팀'),
    (4, '경영지원팀')
ON CONFLICT (id) DO UPDATE SET group_name = EXCLUDED.group_name;

INSERT INTO public.documents (id, title) VALUES
    (3, '서비스_배포_절차'),
    (4, 'API_설계_가이드'),
    (5, 'DB_마이그레이션_규칙'),
    (6, 'Git_브랜치_전략'),
    (7, '로깅_모니터링_규칙'),
    (8, '신규입사자_개발환경_설정'),
    (9, '장애_대응_가이드'),
    (10, '코드_리뷰_규칙'),
    (20, '캐시_사용_규칙'),
    (21, '파일_업로드_정책'),
    (11, '경조사_지원_규정'),
    (12, '복리후생_안내'),
    (13, '연차_휴가_규정'),
    (14, '재택근무_규정'),
    (15, '출장비_정산_규정')
ON CONFLICT (id) DO UPDATE SET title = EXCLUDED.title, is_deleted = false;

INSERT INTO public.document_permissions (document_id, group_id) VALUES
    (3, 3), (4, 3), (5, 3), (6, 3), (7, 3), (8, 3), (9, 3), (10, 3), (20, 3), (21, 3),
    (11, 4), (12, 4), (13, 4), (14, 4), (15, 4)
ON CONFLICT (document_id, group_id) DO NOTHING;
