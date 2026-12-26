# RAG 기반 그룹 위키 검색 에이전트 (AI Server)

> Python · FastAPI · Redis Streams · pgvector · SentenceTransformers · OpenAI

---

## 📌 프로젝트 개요

그룹(회사 팀 · 스터디 · 개인 공간)에 올린 문서를 AI가 자동으로 청킹·임베딩하여 벡터 DB에 인덱싱하고,
사용자가 자연어로 질의하면 내가 속한 그룹에 공개된 문서만 참조하여 답변을 생성하는
RAG(Retrieval-Augmented Generation) 기반 위키 검색 서버입니다.

- **데모**: 배포 후 추가 예정
- **Spring Boot 백엔드 저장소**: [rag_wiki_project_backend](https://github.com/well0924/rag_wiki_project_backend)
- **Next.js 프론트 저장소**: [rag_wiki_front](https://github.com/well0924/rag_wiki_front)

### 역할 분담

| 구분 | Spring Boot (Kotlin) | FastAPI (Python, 이 저장소) |
|---|---|---|
| 인증 / 권한 | JWT, 구글 로그인, 그룹(OWNER / MEMBER) 권한 판정 | 전달받은 그룹 ID로 검색 범위 제한 |
| 문서 | 업로드 검증, 텍스트 추출, 원본 저장, 상태 관리 | 청킹, 임베딩, pgvector 적재 |
| 검색 | 검색 기록 / 피드백 저장 | 벡터 검색, LLM 답변 생성, 환각 방지 |
| 테이블 소유 | `documents`, `document_permissions` 등 | `document_chunks` |

![rag_wiki 배포 구조](https://raw.githubusercontent.com/well0924/rag_wiki_project_backend/main/docs/images/architecture.png)

> Spring ↔ FastAPI 간 호출은 모두 `X-Internal-Api-Key` 공유 키로 인증하며, 외부에서는 FastAPI에 직접 접근할 수 없습니다.
> 그림은 [백엔드 저장소](https://github.com/well0924/rag_wiki_project_backend)에서 관리하며, 데이터 구조(ERD)와 권한 규칙은 [비즈니스 로직 상세](https://github.com/well0924/rag_wiki_project_backend/blob/main/docs/business-logic.md)를 참고하세요.

---

## 🛠️ 기술 스택

| 구분 | 기술 |
|---|---|
| Language | Python 3.11 |
| Framework | FastAPI |
| Message Queue | Redis Streams (Consumer Group, PEL 재처리, DLQ) |
| Vector DB | pgvector (PostgreSQL) |
| Embedding (Local) | SentenceTransformers `distiluse-base-multilingual-cased-v1` (512차원) |
| Embedding (Production) | OpenAI `text-embedding-3-small` (1536차원) |
| LLM | OpenAI `gpt-4o-mini` |
| Tokenizer | tiktoken (`cl100k_base`) |
| ORM | SQLAlchemy (비동기, asyncpg) |
| Test / CI | pytest · GitHub Actions · Docker |

---

## 📁 패키지 구조

```
app/
├── config.py              ← Pydantic Settings (환경변수 관리)
├── database.py            ← 비동기 DB 엔진, DocumentChunkEntity, 기동 시 테이블/차원 검증
├── main.py                ← FastAPI 앱 진입점, Redis Streams 워커 시작
├── security.py            ← 서버 간 공유 키(X-Internal-Api-Key) 검증
├── routers/
│   └── search.py          ← RAG 검색 엔드포인트, 벡터 청크 삭제 엔드포인트
├── service/
│   ├── rag_service.py     ← 청킹, 임베딩, pgvector 저장, 권한 필터 검색, LLM 답변 생성(환각 방지)
│   └── worker.py          ← Redis Streams 컨슈머 (상태 콜백, 재시도, DLQ)
└── utile/
    └── embedding.py       ← 로컬 SentenceTransformer 모델 관리 (local 모드에서만 로드)
tests/                     ← pytest 단위 테스트
```

### API

| 메서드 | 경로 | 호출 주체 | 설명 |
|---|---|---|---|
| `POST` | `/api/v1/rag/search` | Spring 검색 API | 권한 필터 검색 + 답변 생성 (`answer`, `referencedChunkIds`, `sources`) |
| `DELETE` | `/api/v1/rag/vector/clear/{document_id}` | Spring Batch | 영구 삭제 대상 문서의 벡터 청크 제거 |
| `GET` | `/` | 헬스체크 | Docker HEALTHCHECK 용 |

---

## 📎 지원 파일 형식 (MVP)

| 형식 | 확장자 | 비고 |
|---|---|---|
| 텍스트 | `.txt` | 기본 텍스트 문서 |
| PDF | `.pdf` | 가이드, 규정, 강의 자료 등 |
| Word | `.docx` | 기획서, 회의록 등 |
| Markdown | `.md` | README, ADR, 포스트모템 등 |

> Spring Boot가 업로드 시 형식을 검증하고 텍스트를 추출한 뒤 본문을 Redis Streams에 발행합니다.
> 이 서버는 추출된 텍스트만 받으므로 파일 형식과 무관하게 동일한 파이프라인으로 처리합니다.

---

## 🔄 문서 인덱싱 파이프라인

Spring Boot 백엔드가 문서 업로드 시 Redis Streams에 이벤트를 발행하면,
FastAPI AI 워커가 이를 소비하여 벡터 인덱싱을 수행합니다.

```mermaid
sequenceDiagram
    autonumber
    participant SB as Spring Boot
    participant RS as Redis Streams
    participant W as FastAPI 워커
    participant OAI as 임베딩 모델
    participant PG as pgvector

    SB->>RS: XADD document:upload:stream (documentId, content)
    W->>RS: XREADGROUP fastapi-ai-group ">"
    RS-->>W: 새 메시지
    W->>SB: PATCH 상태 PROCESSING
    W->>W: 마크다운 섹션(#, ##) 단위 청킹 (500토큰 넘는 섹션만 50토큰 겹쳐 다시 분할)
    W->>OAI: 청크 임베딩 요청
    OAI-->>W: 벡터 목록
    W->>PG: 기존 청크 DELETE + 신규 청크 INSERT (한 트랜잭션)
    W->>SB: PATCH 상태 COMPLETED
    W->>RS: XACK
```

- 같은 문서가 다시 들어와도 기존 청크를 지우고 다시 적재하므로(멱등성) 청크가 중복되지 않습니다.
- 임베딩은 개발 환경에서 로컬 모델, 운영 환경에서 OpenAI API를 사용합니다 (`EMBEDDING_PROVIDER`).
- 청크를 섹션 단위로 나누는 이유: 문서 전체가 청크 1개가 되면 여러 주제가 섞여 질문과의 유사도가 낮아집니다. 평가셋으로 비교한 결과는 아래 [검색 평가](#-검색-평가)에 있습니다.

### 실패 처리 (재시도 / DLQ)

처리에 실패한 메시지는 ACK 하지 않아 Consumer Group의 PEL(Pending Entries List)에 남습니다.
`XREADGROUP >`는 새 메시지만 읽기 때문에, 워커가 30초마다 PEL을 점검해 1분 이상 ACK 되지 않은 메시지를 `XCLAIM`으로 다시 가져옵니다.

```mermaid
flowchart TD
    A["메시지 수신<br/>(새 메시지 또는 PEL 회수)"] --> B{"페이로드 정상?"}
    B -->|아니오| DLQ["DLQ 이동 + ACK<br/>document:upload:dlq"]
    B -->|예| C{"처리 횟수 > 3?"}
    C -->|예| F1["FAILED 콜백"] --> DLQ
    C -->|아니오| D["인덱싱 실행"]
    D -->|성공| OK["COMPLETED 콜백 + ACK"]
    D -->|실패| F2["FAILED 콜백"]
    F2 --> E{"일시적 오류?<br/>(타임아웃, 429, 5xx, DB 연결)"}
    E -->|아니오| DLQ
    E -->|예| G{"3번째 시도?"}
    G -->|예| DLQ
    G -->|아니오| P["ACK 하지 않음 → PEL 유지"]
    P -.->|"1분 후 XCLAIM"| A
```

| 상황 | 처리 |
|---|---|
| 일시적 오류 (네트워크, 타임아웃, OpenAI 429/5xx, DB 연결) | ACK 하지 않음 → 1분 뒤 재처리 (최초 포함 최대 3회) |
| 3회 모두 실패 | `document:upload:dlq` 스트림으로 이동 후 ACK |
| 재시도해도 결과가 같은 오류 (잘못된 입력, 벡터 차원 불일치 등) | 즉시 DLQ로 이동 |
| 페이로드 누락 (`documentId`/`content` 없음) | 즉시 DLQ로 이동 (상태 콜백 없음) |
| 처리 중 워커 종료 | 재기동 후 PEL에서 회수하여 재처리 |

- 실패할 때마다 Spring에 `FAILED`를 알리고, 재시도에 성공하면 `FAILED → PROCESSING → COMPLETED`로 복구됩니다.
- DLQ 메시지에는 원본 필드와 함께 `originalMessageId`, `reason`, `failedAt`이 남아 원인 확인 후 재발행할 수 있습니다 (최근 1,000건 보관).
- 스트림 길이 제한(MAXLEN ~1000)으로 PEL에 있던 메시지가 잘리면, XCLAIM 결과가 비어 재처리 없이 건너뜁니다. 이 경우 DLQ에도 기록되지 않습니다.
- PEL 점검은 한 번에 100건씩 합니다. 대기 메시지가 많으면 회수가 늦어질 수 있습니다.
- `XPENDING`의 `IDLE` 옵션은 Redis 6.2+ 전용이라, 로컬(Redis 5)에서도 동작하도록 경과 시간은 코드에서 직접 비교합니다.

### 동작 캡처

> FastAPI 워커 기동 및 문서 인덱싱 완료 로그

<img width="776" height="236" alt="Image" src="https://github.com/user-attachments/assets/1d1003f2-ffa9-4dc1-bd75-66ea877526ea" />

> Redis Streams 및 캐시 적재 확인

<img width="829" height="144" alt="Image" src="https://github.com/user-attachments/assets/a254cec0-91aa-46d9-b8cb-111d80cc5852" />

---

## 🔍 RAG 검색 파이프라인

```mermaid
sequenceDiagram
    autonumber
    participant SB as Spring Boot
    participant API as FastAPI 검색 API
    participant OAI as OpenAI
    participant PG as pgvector

    SB->>API: POST /api/v1/rag/search (query, userGroupIds)
    API->>OAI: 질문 임베딩
    OAI-->>API: 질문 벡터
    API->>PG: 권한 필터 + 코사인 유사도 상위 3개
    PG-->>API: 청크 + 유사도
    API->>API: 유사도 하한(0.3) 미만 제거
    alt 남은 청크 없음
        API-->>SB: "찾을 수 없습니다" 고정 문구 (LLM 호출 안 함)
    else 근거 청크 있음
        API->>OAI: 문서 근거 + 출처 표기 강제 프롬프트 (temperature 0)
        OAI-->>API: 답변 또는 NO_ANSWER
        API->>API: 인용 번호 검증·재정렬, 인용된 문서만 출처로 정리
        API-->>SB: answer + referencedChunkIds + sources
    end
```

### 권한 기반 필터링 쿼리

```sql
SELECT dc.id, dc.document_id, d.title, dc.content,
       1 - (dc.embedding <=> :query_vector) AS similarity
FROM public.document_chunks dc
INNER JOIN public.documents d ON d.id = dc.document_id
WHERE d.is_deleted = false
  AND EXISTS (
      SELECT 1 FROM public.document_permissions dp
      WHERE dp.document_id = dc.document_id
        AND dp.group_id = ANY(:group_ids)
  )
ORDER BY dc.embedding <=> :query_vector
LIMIT :limit
```

- 사용자의 `group_ids`로 접근 가능한 문서만 유사도 검색 대상에 포함시켜 다른 그룹의 문서가 답변에 노출되지 않도록 합니다.
- 권한 필터를 유사도 정렬 **전에** 적용하므로, 다른 그룹 문서가 상위 3개 자리를 차지해 내 문서가 밀려나는 일이 없습니다.
- 권한 확인을 `JOIN` 대신 `EXISTS`로 수행하여, 여러 허용 그룹에 걸친 문서의 청크가 중복 반환되지 않습니다.
- Soft Delete된 문서(`is_deleted`)는 배치로 벡터가 파기되기 전이라도 즉시 검색에서 제외됩니다.
- 관리자도 예외 없이 소속 그룹에 공개된 문서만 검색합니다 (Spring의 문서 목록 조회 규칙과 동일). 변경 이유는 [권한 모델 변경](https://github.com/well0924/rag_wiki_project_backend/blob/main/docs/permission-model-change.md)에 있습니다.
- 소속 그룹이 없으면 질문 임베딩과 DB 조회를 모두 생략하고 바로 빈 결과를 반환합니다 (OpenAI 호출 비용 없음).

### 환각(Hallucination) 방지

```mermaid
flowchart LR
    Q["질문"] --> S["권한 필터<br/>벡터 검색"]
    S --> T{"유사도 0.3 이상<br/>청크가 있나?"}
    T -->|없음| N["고정 안내 문구<br/>(LLM 미호출)"]
    T -->|있음| L["LLM 답변 생성<br/>문서 근거만 · [n] 인용 · temperature 0"]
    L --> R{"NO_ANSWER?"}
    R -->|예| N
    R -->|아니오| V["인용 번호 검증<br/>없는 번호 제거 · 출처 순서로 재정렬"]
    V --> O["answer + 인용된 문서만 sources"]
```

| 단계 | 장치 | 효과 |
|---|---|---|
| 검색 | 코사인 유사도 하한 `SEARCH_MIN_SIMILARITY` (기본 0.32) | 가장 가까운 청크라도 질문과 무관하면 근거에서 제외 |
| 검색 | 관련 청크 0개면 LLM 호출 생략, 고정 안내 문구 반환 | 근거 없는 답변 원천 차단 + 비용 절감 |
| 생성 | 문서 근거만 사용 / 문장별 출처 `[n]` 표기 강제 / `temperature=0` | 문서 밖 지식·추측 억제 |
| 생성 | 답할 수 없으면 `NO_ANSWER` 신호만 출력 → 서버가 고정 문구로 치환 | 모델이 지어낸 애매한 답변 차단 |
| 생성 | 문서 안의 지시문은 따르지 않도록 명시 (`<documents>` 태그로 분리) | 업로드 문서를 통한 프롬프트 인젝션 완화 |
| 응답 | 모델이 실제 인용한 문서만 `sources`로 반환, 없는 번호 인용은 제거 | 사용자가 원문으로 답변 검증 가능 |

### 동작 캡처

> RAG 검색 요청/응답

<img width="1078" height="247" alt="Image" src="https://github.com/user-attachments/assets/29899cbb-60b9-44ba-b11a-a40562f10838" />

<img width="1314" height="233" alt="Image" src="https://github.com/user-attachments/assets/2e5afa34-0e8c-4ced-b5a9-4dd3a0e2f23e" />

---

## 📊 검색 평가

검색 품질을 감으로 판단하지 않도록 질문 50개짜리 평가셋을 만들어 **검색 단계**(정답 문서를 상위 3개 안에 가져왔는가)를 잽니다. 자세한 형식과 실행 방법은 [`eval/README.md`](eval/README.md)에 있습니다.

| 구분 | 수 | 확인하는 것 |
|---|---|---|
| 문서 표현 그대로 / 다른 표현 / 두 그룹 계정 | 15 / 20 / 3 | 정답 문서를 찾는가 (hit@3) |
| 권한 밖 / 어느 문서에도 없음 | 6 / 6 | 하한을 넘는 근거 없이 거절하는가 |
| 모든 질문 | 50 | 다른 그룹 문서가 섞이는가 (권한 누수) |

**개선 결과 (운영, 2026-12-05)**

| | hit@3 | 하한 무시 hit@3 | 거절 | 권한 누수 |
|---|---|---|---|---|
| 기준: 500토큰 고정 청크, 하한 0.3 | 28/38 (74%) | 36/38 (95%) | 10/12 (83%) | 0 |
| 섹션 단위 청크, 하한 0.32 | **35/38 (92%)** | **38/38 (100%)** | 10/12 (83%) | 0 |

- 처음 측정에서 실패 10건 중 8건은 순위가 아니라 **점수가 하한에 못 미친 것**이었습니다. 문서 전체가 청크 1개라 주제가 섞여 점수가 낮았습니다.
- 섹션 단위로 나누자 점수 분포가 전체적으로 올라가서 하한도 다시 맞췄습니다 (0.3이면 거절이 58%로 떨어짐).
- 한계: 거절 질문이 12개라 1개 차이가 8%p입니다. 실제로 놓친 질문을 계속 추가해 다시 잽니다.
- 측정 기록: [`eval/results/`](eval/results/), 결정 배경: 백엔드 저장소 `docs/decision-log.md`

---

## 🧹 벡터 청크 삭제

Spring Boot 백엔드의 Spring Batch(`documentHardDeleteJob`, 매일 03:00)가 Soft Delete된 문서를 찾아 아래 엔드포인트를 호출합니다.
Python은 해당 `document_id`에 속한 모든 벡터 청크를 pgvector에서 제거하고, Spring은 그 뒤에 원본 파일과 RDB 데이터를 영구 삭제합니다.

```mermaid
sequenceDiagram
    participant B as Spring Batch
    participant API as FastAPI
    participant PG as pgvector
    B->>API: DELETE /api/v1/rag/vector/clear/{document_id}
    API->>PG: DELETE FROM document_chunks WHERE document_id = ?
    API-->>B: 200 OK
    Note over B: 벡터 삭제 성공 후에만 원본 파일 / RDB 영구 삭제
```

> 문서 상태 관리(UPLOADED → PROCESSING → COMPLETED) 및 배치 스케줄링은 [백엔드 저장소](https://github.com/well0924/rag_wiki_project_backend)를 참고하세요.

---

## ⚙️ 환경 설정

임베딩과 답변 생성(LLM)은 환경변수로 각각 따로 전환합니다.

| 환경변수 | 값 | 동작 |
|---|---|---|
| `EMBEDDING_PROVIDER` | `local` (기본) | SentenceTransformers `distiluse-base-multilingual-cased-v1` (512차원) |
| | `openai` | OpenAI text-embedding-3-small (1536차원) |
| `LLM_PROVIDER` | `mock` (기본) | 검색된 청크를 그대로 반환 (GPT 호출 없음) |
| | `openai` | OpenAI gpt-4o-mini |
| `SEARCH_TOP_K` | `3` | LLM에 근거로 넘길 최대 청크 수 |
| `SEARCH_MIN_SIMILARITY` | `0.32` | 유사도 하한 (임베딩 모델마다 점수 분포가 달라 평가셋으로 보정) |
| `INTERNAL_API_KEY` | - | Spring과 공유하는 서버 간 인증 키 (Spring의 `internal.api-key`와 동일) |

예) 임베딩은 로컬 모델로 비용 없이 처리하고 답변만 GPT로 생성: `EMBEDDING_PROVIDER=local`, `LLM_PROVIDER=openai`

- 둘 중 하나라도 `openai`인데 `OPENAI_API_KEY`가 비어 있으면 **서버 시작 시점에 실패**합니다. 설정 클래스가 정의되지 않은 키를 조용히 무시(`extra="ignore"`)하기 때문에, `.env`의 키 이름을 잘못 쓰면 예전에는 서버가 정상 기동한 뒤 문서 업로드 때에야 실패해 DLQ로 갔습니다.
- `local` 임베딩 모드에서는 기동 시 모델을 미리 불러옵니다. 첫 검색이 모델 로딩까지 떠안아 Spring의 요청 시간 제한을 넘기던 문제를 막기 위해서입니다.

`document_chunks` 테이블은 FastAPI가 기동 시 생성합니다 (`CREATE EXTENSION vector` + `create_all`, 이미 있으면 건너뜀).
임베딩 모델에 따라 벡터 차원이 달라지므로, 기존 테이블의 `embedding` 차원이 현재 `EMBEDDING_PROVIDER`와 다르면
기동을 중단합니다. 모델을 바꿀 때는 테이블을 재생성하고 문서를 재인덱싱해야 합니다.

### 로컬 실행

```bash
pip install -r requirements-local.txt   # 로컬 임베딩 모델(torch) 포함
uvicorn app.main:app --reload --port 8000
```

> 운영 이미지는 `EMBEDDING_PROVIDER=openai` 기준으로 `requirements.txt`만 설치하여 torch 없이 가볍게 동작합니다.

---

## 🧪 테스트

DB, Redis, OpenAI 없이 가짜 객체로 핵심 로직만 검증합니다. (DB/Redis가 포함된 전체 흐름은 백엔드 저장소의 통합 테스트에서 확인)

```bash
pip install -r requirements-dev.txt
pytest
```

| 파일 | 검증 내용 |
|---|---|
| `tests/test_chunking.py` | 청크 크기 상한, 청크 간 50토큰 겹침, 원문 누락 없음, 겹침만 든 중복 끝 청크 없음 |
| `tests/test_sections.py` | `#`·`##` 기준 섹션 분할, 제목만 있는 줄은 다음 섹션에 합침, 긴 섹션만 토큰으로 다시 분할 |
| `tests/test_search_eval.py`, `tests/test_reindex_docs.py` | 평가 채점(hit@3, 거절, 권한 누수), Spring과 같은 문자 인코딩 판별, 문서 파일 매칭 |
| `tests/test_rag_answer.py` | 유사도 하한, 근거 없을 때 LLM 미호출, `NO_ANSWER` 치환, 인용 번호 재정렬·중복 제거·지어낸 번호 제거, 소속 그룹이 없으면 임베딩 없이 빈 결과 |
| `tests/test_config.py` | `openai` 모드에서 키가 비어 있으면 기동 실패, 모드별 벡터 차원 |
| `tests/test_embedding.py` | `local` 모드에서만 모델을 미리 불러오고 `openai` 모드에서는 건너뜀 |
| `tests/test_worker.py` | 성공 시 ACK, 일시적 오류 재시도, 3회 실패·재시도 불가 오류 DLQ 이동, PEL 회수 |

---

## 🚀 CI / 배포

```mermaid
flowchart LR
    PR["PR / main push"] --> CI["CI<br/>pytest · import 검증 · Docker 빌드"]
    D["deploy 워크플로<br/>(수동 실행)"] --> IMG["이미지 빌드<br/>ghcr.io/well0924/wiki-ai"]
    IMG --> EC2["EC2<br/>docker compose pull ai && up -d"]
```

- 문서(`*.md`, `docs/`)만 바뀐 경우 CI를 생략하고, 같은 브랜치의 이전 실행은 자동 취소합니다.
- 서버 구성(Caddy, Spring, FastAPI, PostgreSQL, Redis)은 [백엔드 저장소의 `deploy/`](https://github.com/well0924/rag_wiki_project_backend/tree/main/deploy)에서 관리합니다.

---

## 🔗 관련 저장소

- Spring Boot 백엔드: [rag_wiki_project_backend](https://github.com/well0924/rag_wiki_project_backend)
- Next.js 프론트: [rag_wiki_front](https://github.com/well0924/rag_wiki_front)
