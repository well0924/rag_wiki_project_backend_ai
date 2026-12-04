# 검색 평가셋

검색 품질을 숫자로 보기 위한 질문 목록입니다. 답변 문장보다 **검색 단계**(정답 문서를 상위 3개 안에 가져왔는가)를 먼저 봅니다.
배경과 선택지는 백엔드 저장소 `docs/decision-log.md`의 2026-11-19, 2026-11-28 항목에 있습니다.

## 전제 (데모 데이터 기준)

| 계정 | 소속 그룹 | 볼 수 있는 문서 |
|---|---|---|
| demo-a | 경영지원팀, 플랫폼개발팀 | 인사 문서 5개 + 개발 문서 10개 |
| demo-b | 플랫폼개발팀 | 개발 문서 10개 |

- 인사 문서(경영지원팀 공개): 연차_휴가_규정, 재택근무_규정, 복리후생_안내, 경조사_지원_규정, 출장비_정산_규정
- 개발 문서(플랫폼개발팀 공개): 서비스_배포_절차, 장애_대응_가이드, 코드_리뷰_규칙, Git_브랜치_전략, API_설계_가이드, DB_마이그레이션_규칙, 로깅_모니터링_규칙, 신규입사자_개발환경_설정, 캐시_사용_규칙, 파일_업로드_정책
- 문서는 **제목**으로 가리킵니다. 문서 ID는 환경마다 달라서 쓰지 않습니다.
- 운영 DB 확인 결과 (2026-11-29): 15개 제목·공개 그룹이 위와 같고 모두 COMPLETED. 예전 검증용 문서 2개는 별도 그룹(인사팀, 개발팀)이며 데모 계정은 그 그룹에 속하지 않음. 그룹 ID는 운영 기준 플랫폼개발팀=3, 경영지원팀=4 (환경마다 다르므로 스크립트 설정으로 넘김).
- 처음 돌리기 전에 실제 DB의 문서 제목과 공개 그룹이 위와 같은지 확인합니다. 예전 검증용 문서(인사팀_휴가_규정, 개발팀_배포_가이드)가 같은 그룹에 남아 있다면, 지우거나 `expected_docs`에 함께 넣습니다.

## 파일 형식 (`search_eval_set.csv`, UTF-8)

| 열 | 뜻 |
|---|---|
| id | D=문서 표현 그대로, P=다른 표현, M=두 그룹을 다 보는 계정, X=권한 밖, N=어느 문서에도 없음 |
| account | 질문하는 계정. 이 계정의 소속 그룹 ID로 검색 |
| category | direct / paraphrase / mixed_scope / permission / no_answer |
| question | 질문 |
| expected_docs | 정답 문서 제목. 여러 개면 `\|`로 구분하고, 하나만 나와도 정답 |
| blocked_docs | 존재하지만 이 계정이 보면 안 되는 문서. 결과에 나오면 권한 누수 |
| answer_hint | 사람이 답변을 확인할 때 쓰는 정답 요약 (자동 채점에는 쓰지 않음) |
| note | 메모 |

## 지표

| 지표 | 대상 | 계산 | 목표 |
|---|---|---|---|
| hit@3 | direct, paraphrase, mixed_scope | 정답 문서가 상위 3개 안에 있고 유사도 하한을 넘은 질문의 비율 | 높을수록 좋음 |
| hit@3 (하한 무시) | 위와 같음 | 유사도 하한 없이 상위 3개만 봄 | hit@3과 차이가 크면 순위가 아니라 기준값이 문제 |
| 권한 누수 | 모든 질문 | 결과에 질문한 계정의 소속 그룹 밖 문서가 나온 질문 수 | **항상 0** |
| 거절 정확도 | permission, no_answer | 하한을 넘는 청크가 하나도 없는 질문의 비율 | 높을수록 좋음 |

- 질문마다 상위 3개 청크의 문서 제목과 유사도를 그대로 남겨 둡니다. 실패한 질문은 숫자보다 이 기록을 봐야 원인을 알 수 있습니다.
- 기준값은 0.25 / 0.3 / 0.35에서 같이 계산합니다. 하한을 낮추면 hit@3은 오르고 거절 정확도는 내려가니, 두 값을 함께 봐야 합니다.
- 개선안(질문 재작성, 키워드 검색 혼합, 청크 크기)은 **한 번에 하나씩** 바꿔 같은 평가셋으로 다시 잽니다.

## 실행 (`run_search_eval.py`)

서비스의 검색 함수를 그대로 호출하고, 유사도 하한만 꺼서 상위 10개 후보를 받습니다. 하한 값별 채점은 이 후보로 계산하므로 검색은 질문당 한 번입니다.
- LLM은 호출하지 않습니다. 임베딩 API만 질문당 1회 호출합니다.
- DB는 읽기만 하고, 검색 기록(search_history)도 남지 않습니다.
- 권한 누수가 1건이라도 있으면 종료 코드 1로 끝납니다.
- 그룹 ID는 환경마다 다르므로 `--account`로 넘깁니다.

**로컬** (저장소 루트에서. `.env`에 DB 정보, `EMBEDDING_PROVIDER=openai`, `OPENAI_API_KEY`)
```bash
python eval/run_search_eval.py --account demo-a=3,4 --account demo-b=3
```

**운영 서버** (이미지에는 `app/`만 들어 있으므로 `eval/`을 컨테이너에 복사해서 실행)
```bash
# 내 PC → 서버
scp -i <키 파일> -r eval ubuntu@<서버>:~/wiki/
# 서버의 ~/wiki 에서
docker compose cp eval ai:/tmp/eval
docker compose exec ai python /tmp/eval/run_search_eval.py \
  --account demo-a=3,4 --account demo-b=3 --out /tmp/search_eval_result.csv
docker compose cp ai:/tmp/search_eval_result.csv .
```

**로컬 실험 환경** (서버 없이. 개선안 비교는 여기서 함. 배경은 decision-log 2026-12-05)
```bash
# 1. 평가용 DB (운영과 같은 이미지, 이 PC에서만 접속)
docker run -d --name wiki-eval-db -e POSTGRES_PASSWORD=eval -e POSTGRES_DB=wiki -p 127.0.0.1:5433:5432 pgvector/pgvector:pg16
# 2. 운영과 같은 그룹·문서 ID로 시드 (여러 번 실행해도 같은 상태)
docker cp eval/local_seed.sql wiki-eval-db:/tmp/local_seed.sql
docker exec wiki-eval-db psql -U postgres -d wiki -f /tmp/local_seed.sql
# 3. 접속 정보 (PowerShell은 $env:이름="값" 형식). OPENAI_API_KEY는 .env에서 읽음
export POSTGRES_HOST=localhost POSTGRES_PORT=5433 POSTGRES_USER=postgres POSTGRES_PASSWORD=eval POSTGRES_DB=wiki EMBEDDING_PROVIDER=openai LLM_PROVIDER=mock
# 4. 원본 md 파일(eval/demo_docs)로 재인덱싱 (현재 app의 청킹 방식이 그대로 적용됨) → 측정
python eval/reindex_docs.py
python eval/run_search_eval.py --account demo-a=3,4 --account demo-b=3
```
- `eval/demo_docs/`는 운영에 올린 데모 문서 15개의 원본입니다 (파일 이름 = 문서 제목). 문서를 고치면 운영에도 다시 올려야 평가가 맞습니다.
- 재인덱싱 스크립트는 DB 주소가 localhost가 아니면 실행하지 않습니다.
- Windows의 Git Bash에서는 `/tmp` 경로가 바뀌므로 `MSYS_NO_PATHCONV=1`을 앞에 붙입니다.

옵션
- `--thresholds 0.25,0.3,0.32,0.35`: 비교할 하한 값 (0.32가 현재 서비스 값)
- `--show 0.32`: 실패 목록을 보여 줄 하한
- `--out`: 질문별 기록 CSV. Excel에서 바로 열립니다.

출력
- 화면: 지표 표(하한별 hit@3, 거절 정확도, 하한 무시 hit@3, 권한 누수)와 실패한 질문 목록. 실패 목록에는 정답 순위와 상위 3개 제목·점수가 함께 나옵니다.
- CSV: 질문별 정답 순위, 상위 3개 제목·유사도, 하한별 통과 여부, 누수 문서
- 정답 문서가 그 계정에 보이지 않으면 채점 전에 ⚠로 알려 줍니다. 제목이 틀렸거나 문서가 올라가지 않은 경우입니다.

## 질문을 늘릴 때

- 실제로 놓친 질문(👎 피드백, 리허설)을 먼저 넣고 `note`에 출처를 적습니다.
- 정답 문서와 답은 문서 원문을 열어 확인한 뒤 적습니다.
- 한번 정한 질문은 지우거나 고치지 않습니다. 고쳐야 하면 새 id로 추가합니다. 그래야 결과를 비교할 수 있습니다.
