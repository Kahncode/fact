from fact.core.github import ScrubbedField
from fact.core.secrets import Finding
from fact.worker.scrubbed_posts import scrubbed_notification


def test_a_notification_shows_three_lines_under_where_they_went_and_counts_the_rest() -> None:
    def field(path: str, *lines: str) -> ScrubbedField:
        return ScrubbedField("PATCH", path, "body", (Finding(1, rule="github-pat"),), lines)

    fields = [field("/repos/o/r/pulls/7", "one", "two"), field("/repos/o/r/issues/comments/5", "three", "four", "five")]

    body = scrubbed_notification("r1", "s1", fields).body

    assert "In the PR body on o/r#7:\none\ntwo\n\nIn a comment on o/r:\nthree\n\nAnd 2 more lines." in body
    assert "four" not in body
