from fact.core.payload_text import CUT_MARKER, cut_text, limit_text


def test_limit_text_short_unchanged() -> None:
    assert limit_text("hello", 10) == "hello"


def test_limit_text_cuts_to_bytes() -> None:
    assert limit_text("abcdef", 3) == "abc"


def test_limit_text_cuts_on_character_boundary() -> None:
    s = "aé€😀"  # 1, 2, 3 and 4 bytes
    assert limit_text(s, 2) == "a"
    assert limit_text(s, 3) == "aé"
    assert limit_text(s, 5) == "aé"
    assert limit_text(s, 6) == "aé€"
    assert limit_text(s, 9) == "aé€"
    assert limit_text(s, 10) == s
    for n in range(len(s.encode()) + 1):
        assert len(limit_text(s, n).encode()) <= n


def test_limit_text_non_positive() -> None:
    assert limit_text("abc", 0) == ""
    assert limit_text("abc", -1) == ""


LIMIT = 500


def test_cut_text_leaves_text_within_the_limit_alone() -> None:
    assert cut_text("hello", 10) == "hello"


def test_cut_text_says_what_it_cut_within_the_limit() -> None:
    text = "é" * 1000  # 2,000 bytes
    head = cut_text(text, LIMIT)
    assert len(head.encode()) <= LIMIT
    assert head.startswith("é")
    assert f"{CUT_MARKER}: its end is cut," in head
    assert "of 2000 bytes kept, the limit is 500]" in head
    tail = cut_text(text, LIMIT, tail=True, whole="in the step's log", total=9000)
    assert len(tail.encode()) <= LIMIT
    assert tail.startswith(f"{CUT_MARKER}: its start is cut,")
    assert "of 9000 bytes kept, the limit is 500; the whole text is in the step's log]" in tail
    assert tail.endswith("é")


def test_cut_text_keeps_a_part_already_within_the_limit_whole() -> None:
    part = "FAILED tests/test_a.py::test_b\n[... 12 lines left out ...]"
    cut = cut_text(part, LIMIT, tail=True, total=9000, cut="the log away from where the job failed")
    assert (
        cut
        == f"{CUT_MARKER}: the log away from where the job failed is cut, {len(part)} of 9000 bytes kept, the limit is 500]\n\n{part}"
    )
