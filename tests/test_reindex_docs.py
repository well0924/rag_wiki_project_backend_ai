from eval.reindex_docs import decode_like_spring, match_files


def test_decode_utf8_and_ms949_fallback():
    assert decode_like_spring("연차 규정".encode("utf-8")) == "연차 규정"
    assert decode_like_spring("연차 규정".encode("cp949")) == "연차 규정"


def test_match_files_by_title_in_subfolders(tmp_path):
    (tmp_path / "인사팀").mkdir()
    (tmp_path / "인사팀" / "연차_휴가_규정.md").write_text("본문", encoding="utf-8")
    (tmp_path / "_사용안내.md").write_text("안내", encoding="utf-8")
    (tmp_path / "연차_휴가_규정.pdf").write_bytes(b"%PDF")

    matched = match_files(tmp_path, {"연차_휴가_규정": 13, "재택근무_규정": 14})

    assert [(doc_id, title) for doc_id, title, _ in matched] == [(13, "연차_휴가_규정")]
