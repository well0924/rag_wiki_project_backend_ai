from app.service.rag_service import split_into_sections, split_text_into_chunks

DOC = """# 장애 대응 가이드

## 1. 장애 등급
- P1: 15분 안

## 2. 온콜
- 매주 월요일 오전 10시에 교대합니다.
### 2-1. 연락처
- 장애 채널
"""


def test_splits_by_h1_h2_and_merges_title_only_part_into_next_section():
    sections = split_into_sections(DOC)

    assert len(sections) == 2
    # 본문 없는 "# 장애 대응 가이드"는 첫 섹션 앞에 붙음
    assert sections[0].startswith("# 장애 대응 가이드\n\n## 1. 장애 등급")
    # ###은 나누지 않고 상위 섹션에 포함
    assert sections[1].startswith("## 2. 온콜") and "### 2-1. 연락처" in sections[1]


def test_text_without_headings_is_one_section():
    text = "연차 신청은 사내 포털에서 합니다.\n#해시태그는 제목이 아님"

    assert split_into_sections(text) == [text]


def test_text_before_first_heading_is_kept():
    sections = split_into_sections("머리말 문장\n\n## 섹션\n본문")

    assert sections == ["머리말 문장", "## 섹션\n본문"]


def test_empty_and_heading_only_text():
    assert split_into_sections("   ") == []
    assert split_into_sections("# 제목만") == ["# 제목만"]


def test_long_section_is_split_by_tokens():
    long_body = " ".join(f"word{i}" for i in range(1500))
    chunks = split_text_into_chunks(f"## 짧은 섹션\n본문\n\n## 긴 섹션\n{long_body}", chunk_size=500, chunk_overlap=50)

    assert chunks[0] == "## 짧은 섹션\n본문"
    assert len(chunks) > 2
