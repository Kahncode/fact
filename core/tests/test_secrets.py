import base64
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest
from fact.core import secrets
from fact.core.secrets import MARKER, Finding, SecretsError, scan, scrub, scrub_held, scrub_held_head, scrub_texts

pytestmark = pytest.mark.real_betterleaks

# Made-up samples, built from parts so no scanner mistakes this file for a leak
_BODY = "Zx9Qw3Er7Ty1Ui5Op2As6Df0Gh4Jk8Lm3Nb7Vc"
# 43 URL-safe characters, as fact mints
_MINTED = "Qm7_Rt2-Kp9Wx4Zv8Ny3Hb6Jc1Ld5Fg0Ts7Ue2Ai4Ow"
GITHUB = "ghp_" + _BODY[:36]
ANTHROPIC = "sk-ant-" + "api03-" + (_BODY * 3)[:93] + "AA"
POOL = "fact_pool_" + _MINTED
RUN = "fact_run_" + _MINTED[::-1]
API = "fact_api_" + _MINTED[1:] + "q"
PEM = "\n".join(
    [
        "-----BEGIN " + "RSA PRIVATE KEY-----",
        "MIIEowIBAAKCAQEA" + _BODY,
        _BODY + "Qq1Ww2Ee3Rr4",
        "-----END " + "RSA PRIVATE KEY-----",
    ]
)
SHA = "3f786850e387550fdab836ed7e6dc881de23001b"
UUID = "123e4567-e89b-12d3-a456-426614174000"


def test_known_tokens_are_scrubbed_and_shas_and_uuids_stay() -> None:
    text = "\n".join(
        [
            f"export GITHUB_TOKEN={GITHUB}",
            f"key {ANTHROPIC} used",
            f"pool: {POOL}",
            f'{{"token": "{RUN}"}}',
            "key:",
            PEM,
            f"commit {SHA} for run {UUID}",
            f"api: {API}",
        ]
    )
    scrubbed = scrub(text, {})
    assert scrubbed.text == "\n".join(
        [
            f"export GITHUB_TOKEN={MARKER}",
            f"key {MARKER} used",
            f"pool: {MARKER}",
            f'{{"token": "{MARKER}"}}',
            "key:",
            MARKER,
            f"commit {SHA} for run {UUID}",
            f"api: {MARKER}",
        ]
    )
    assert {f.line for f in scrubbed.findings} == {1, 2, 3, 4, 6, 11}


def test_a_token_in_an_encoded_fragment_scrubs_the_fragment() -> None:
    encoded = base64.b64encode(f"GITHUB_TOKEN={GITHUB}".encode()).decode()
    assert scrub(f"env {encoded} end", {}).text == f"env {MARKER} end"


def test_held_secrets_are_scrubbed_as_written_and_encoded_and_named_without_their_value() -> None:
    value = "our-s3cr3t/val+ue"  # nothing a rule knows
    forms = [value, base64.b64encode(value.encode()).decode(), quote(value, safe=""), json.dumps(value)[1:-1]]
    held = {"GitHub App key": PEM, "service token": value, "short": "x1"}
    text = "\n".join([*forms, PEM.splitlines()[1], "x1 stays"])

    scrubbed = scrub(text, held)

    assert scrubbed.text == "\n".join([MARKER] * (len(forms) + 1) + ["x1 stays"])
    assert Finding(line=1, held="service token") in scrubbed.findings
    assert Finding(line=5, held="GitHub App key") in scrubbed.findings
    assert value not in repr(scrubbed.findings)
    assert scan(text, held) == list(scrubbed.findings)


def test_several_texts_are_scrubbed_in_one_scan_each_finding_on_its_own_line() -> None:
    texts = ["nothing here", f"one\ntwo {GITHUB}", "", f"held {POOL[::-1]} and {GITHUB}"]

    scrubbed = scrub_texts(texts, {"pool token": POOL[::-1]})

    assert [s.text for s in scrubbed] == ["nothing here", f"one\ntwo {MARKER}", "", f"held {MARKER} and {MARKER}"]
    assert [len(s.findings) for s in scrubbed] == [0, 1, 0, 2]
    assert scrubbed[1].findings[0].line == 2  # noqa: PLR2004 - its own text's second line
    assert Finding(line=1, held="pool token") in scrubbed[3].findings


def test_a_text_written_in_pieces_holds_back_what_could_begin_a_secret_until_the_next_piece() -> None:
    held = {"one": "abcdefgh12", "two": "gh12345678"}  # the second begins where the first ends

    assert scrub_held_head("so: abcd", held) == ("so: ", "abcd")  # may begin `one`
    assert scrub_held_head("so: abcdefgh12", held) == ("so: ", "abcdefgh12")  # whole, but may run into `two`
    assert scrub_held_head("so: abcdefgh1x", held) == ("so: abcdefgh1x", "")  # can begin nothing any more
    assert scrub_held_head("so: abcd", {}) == ("so: abcd", "")

    written, unwritten = [], ""
    for piece in ["so: ab", "cdefgh1", "2 and gh1", "2345678 done"]:
        head, unwritten = scrub_held_head(unwritten + piece, held)
        written.append(head)
    written.append(scrub_held(unwritten, held))  # the last piece, whole
    assert "".join(written) == f"so: {MARKER} and {MARKER} done"


def test_allow_comments_ignore_files_and_configs_change_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fingerprint = ":github-pat:1"
    (tmp_path / ".betterleaksignore").write_text(fingerprint + "\n")
    (tmp_path / ".gitleaksignore").write_text(fingerprint + "\n")
    allow_all = '[[allowlists]]\nregexes = [".*"]\n'
    (tmp_path / ".betterleaks.toml").write_text(allow_all)
    (tmp_path / ".gitleaks.toml").write_text(allow_all)
    monkeypatch.chdir(tmp_path)
    assert scrub(f"token = {GITHUB}  # betterleaks:allow gitleaks:allow", {}).text.startswith(f"token = {MARKER}")


def test_a_scan_never_asks_for_validation_or_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Betterleaks would send what it finds to the credential's provider."""
    for name in ("BETTERLEAKS_VALIDATE", "BETTERLEAKS_ANALYZE"):
        monkeypatch.setenv(name, "true")
    ran: list[tuple[list[str], dict[str, str]]] = []
    real = subprocess.run

    def run(command: list[str], *, env: dict[str, str], **options: object) -> object:
        ran.append((command, env))
        return real(command, env=env, **options)

    monkeypatch.setattr(secrets.subprocess, "run", run)
    assert scrub(GITHUB, {}).text == MARKER

    ((command, env),) = ran
    assert not {"-v", "--validate", "-a", "--analyze"} & {argument.split("=")[0] for argument in command}
    assert not [name for name in env if name.upper().startswith("BETTERLEAKS_")]


@pytest.mark.parametrize("report", ["", "[]", '{"findings": [], "scan": {"state": "incomplete"}}'])
def test_a_scan_without_the_report_of_a_complete_scan_raises(report: str, monkeypatch: pytest.MonkeyPatch) -> None:
    done = subprocess.CompletedProcess([], 0, stdout=report.encode(), stderr=b"")
    monkeypatch.setattr(secrets.subprocess, "run", lambda *_args, **_options: done)
    with pytest.raises(SecretsError):
        scrub(GITHUB, {})


def test_a_scan_that_cannot_run_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(secrets, "_binary", lambda: tmp_path / "missing")
    with pytest.raises(SecretsError):
        scrub(GITHUB, {})
