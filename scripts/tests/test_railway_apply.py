"""
scripts/railway_apply.py: a deploy applies `.railway/` before its code, and destroys nothing no merged PR's plan showed.

Driven through `railway_deploy.put_in_place`, over a real repository whose `.railway/` is a JSON file of resources.
Railway, GitHub and the API's breaking upgrade are stateful fakes.
"""

import importlib.util
import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
CONFIG = ".railway/railway.json"
VERSION_URL = "https://api.example.test/api/v1/version"
KEPT = {"api": {"region": "eu"}}
OLD = {**KEPT, "worker": {"region": "eu"}, "cache": {"region": "eu"}}


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("railway_deploy", SCRIPTS / "railway_deploy.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


railway_deploy = load_script()
railway_apply = railway_deploy.railway_apply


def plan(live: dict, wanted: dict) -> dict:
    """Return the plan from `live` to `wanted`, in the shape `railway config plan --out` writes."""
    changes = []
    for name in sorted({*live, *wanted}):
        change = {"path": f"resources.service.{name}", "summary": f"Change {name}", "severity": "safe"}
        if name not in wanted:
            changes.append(
                change | {"previous": live[name], "summary": f"Delete service {name}", "severity": "destructive"}
            )
        elif name not in live:
            changes.append(change | {"resource": wanted[name]})
        elif live[name] != wanted[name]:
            moved = live[name]["region"] != wanted[name]["region"]
            severity = "destructive" if moved else "safe"
            changes.append(change | {"before": live[name], "after": wanted[name], "severity": severity})
    return {"environmentId": "env", "changeSet": {"changes": changes}}


class Factory:
    """`main` and its merged PRs, the Railway environment `live` and the API running `deployed`; `log` is what happened."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.log: list[str] = []
        self.plans: dict[str, dict] = {}  # by commit of `main`: the plan its PR showed
        self.later_push: dict[str, bool] = {}  # by commit of `main`: its PR had a push after its plan, its run green
        self.live = OLD
        self.apply_code = 0
        self.git("init", "-q")
        self.deployed = self.merge(OLD)

    def git(self, *args: str) -> str:
        command = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
        return subprocess.run(command, cwd=self.path, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603

    def merge(self, wanted: dict, shown: dict | None = None) -> str:
        """Merge a PR leaving `.railway/` at `wanted`, whose plan was `shown` (None: it had none)."""
        (self.path / CONFIG).parent.mkdir(exist_ok=True)
        (self.path / CONFIG).write_text(json.dumps(wanted), encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "c")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        commit = self.git("rev-parse", "HEAD")
        if shown is not None:
            self.plans[commit] = shown
        return commit

    def railway(self, args: list[str], folder: Path) -> int:
        """`railway config`: a plan reads the checkout and the environment, an apply takes the plan alone."""
        self.log.append(args[0])
        if args[0] == "plan":
            wanted = json.loads((folder / CONFIG).read_text(encoding="utf-8"))
            Path(args[args.index("--out") + 1]).write_text(json.dumps(plan(self.live, wanted)), encoding="utf-8")
            return 0
        planned = json.loads(Path(args[args.index("--plan") + 1]).read_text(encoding="utf-8"))["changeSet"]["changes"]
        if any(change["severity"] == "destructive" for change in planned) and "--confirm-destructive" not in args:
            return 1
        if self.apply_code:
            return self.apply_code
        live = dict(self.live)
        for change in planned:
            name = change["path"].rsplit(".", 1)[1]
            if "previous" in change:
                del live[name]
            else:
                live[name] = change["after"] if "after" in change else change["resource"]
        self.live = live
        return 0

    def github(self, path: str) -> object:
        """GitHub's API: a PR, its commits, its plan's run and artifact are named after its merge commit."""
        if path.startswith("commits/"):
            commit = path.split("/")[1]
            head = {"sha": f"{'later' if commit in self.later_push else 'planned'}-{commit}", "ref": commit}
            pull = {"merged_at": "2026-12-24", "merge_commit_sha": commit, "head": head}
            return [pull | {"number": commit, "created_at": "2026-12-23"}]
        if path.startswith("pulls/"):
            commit = path.split("/")[1]
            return [{"sha": f"planned-{commit}"}, {"sha": f"later-{commit}"}]
        if "/workflows/" in path:
            commit = path.split("branch=")[1].split("&", maxsplit=1)[0]
            later = [{"id": "skipped", "head_sha": f"later-{commit}"}] if self.later_push.get(commit) else []
            planned = [{"id": commit, "head_sha": f"planned-{commit}"}] if commit in self.plans else []
            return {"workflow_runs": [run | {"created_at": "2026-12-23"} for run in later + planned]}
        run = path.split("/")[2]
        return {"artifacts": [{"id": run, "name": "railway-plan", "expired": False}] if run in self.plans else []}

    def download(self, path: str) -> bytes:
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            archive.writestr("railway-plan.json", json.dumps(self.plans[path.split("/")[2]]))
        return content.getvalue()

    def upgrade(self, method: str, _url: str, _body: dict | None = None) -> dict:
        self.log.append(method)
        return {"open": True, "open_runs": 0}

    def deploy(self, commit: str) -> int:
        history = self.git("rev-list", "--first-parent", "origin/main").split()
        return railway_deploy.put_in_place(commit, self.deployed, VERSION_URL, history)


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Factory:
    folder = tmp_path / "main ü"
    folder.mkdir()
    monkeypatch.chdir(folder)
    found = Factory(folder)

    def redeploy(services: list[str], commit: str) -> int:
        found.log.extend(services)
        found.deployed = commit
        return 0

    monkeypatch.setattr(railway_deploy.railway_config, "main", found.railway)
    monkeypatch.setattr(railway_deploy.railway_config, "deployed_sha", lambda _url: found.deployed)
    monkeypatch.setattr(railway_apply, "github", found.github)
    monkeypatch.setattr(railway_apply.railway_plans, "github", found.github)
    monkeypatch.setattr(railway_apply, "download", found.download)
    monkeypatch.setattr(railway_deploy, "redeploy", redeploy)
    monkeypatch.setattr(railway_deploy.supabase_deploy, "send_emails", lambda _commit: 0)
    monkeypatch.setattr(railway_deploy.breaking_deploy, "call", found.upgrade)
    monkeypatch.setattr(railway_deploy.breaking_deploy, "breaking_reasons", lambda _old, _new: ["API_COMPAT 1 -> 2"])
    return found


def without(resources: dict, name: str) -> dict:
    return {key: value for key, value in resources.items() if key != name}


def test_one_breaking_deploy_applies_every_waiting_change_before_the_code(factory: Factory) -> None:
    # two PRs, each planned before the other landed: neither plan is the one applied
    factory.merge(without(OLD, "worker"), shown=plan(OLD, without(OLD, "worker")))
    newest = factory.merge(KEPT, shown=plan(OLD, without(OLD, "cache")))

    assert factory.deploy(newest) == 0
    assert factory.live == KEPT
    # planned and checked first, then the runs stopped once, then the configuration, then the code
    assert factory.log == ["plan", "POST", "GET", "apply", "api", "foreman"]


@pytest.mark.parametrize("shown", [None, plan(OLD, without(OLD, "cache"))])
def test_a_destructive_change_no_plan_showed_changes_nothing(factory: Factory, shown: dict | None) -> None:
    assert factory.deploy(factory.merge(without(OLD, "worker"), shown=shown)) == 1
    assert (factory.log, factory.live) == (["plan"], OLD)


@pytest.mark.parametrize("skipped", [True, False])
def test_an_earlier_plan_counts_only_when_the_last_push_skipped_its_own(factory: Factory, *, skipped: bool) -> None:
    commit = factory.merge(KEPT, shown=plan(OLD, KEPT))
    factory.later_push[commit] = skipped  # else merged while its new plan waited for the approval
    assert factory.deploy(commit) == (0 if skipped else 1)
    assert factory.live == (KEPT if skipped else OLD)


def test_a_plan_that_showed_a_creation_does_not_confirm_the_deletion(factory: Factory) -> None:
    created = {**OLD, "new": {"region": "eu"}}
    factory.merge(created, shown=plan(OLD, created))
    factory.live = created  # its deploy applied it, then failed on the code: the API still runs the commit before
    assert factory.deploy(factory.merge(OLD)) == 1
    assert (factory.log, factory.live) == (["plan"], created)


def test_a_failed_apply_deploys_no_code_and_withdraws_the_upgrade(factory: Factory) -> None:
    factory.apply_code = 5
    assert factory.deploy(factory.merge({**OLD, "new": {"region": "eu"}})) == factory.apply_code
    assert factory.log == ["plan", "POST", "GET", "apply", "DELETE"]


def test_going_back_applies_nothing(factory: Factory) -> None:
    before = factory.deployed
    factory.deployed = factory.merge(KEPT)
    factory.live = KEPT
    assert factory.deploy(before) == 0
    assert (factory.log, factory.live) == (["POST", "GET", "api", "foreman"], KEPT)


def test_a_commit_whose_configuration_is_in_place_applies_nothing(factory: Factory) -> None:
    assert factory.deploy(factory.merge(OLD)) == 0
    assert factory.log == ["plan", "POST", "GET", "api", "foreman"]


@pytest.mark.parametrize(("newer_change", "applied"), [(False, True), (True, False)])
def test_with_the_api_down_only_mains_newest_configuration_is_applied(
    factory: Factory, *, newer_change: bool, applied: bool
) -> None:
    commit = factory.merge(without(OLD, "worker"), shown=plan(OLD, without(OLD, "worker")))
    if newer_change:
        factory.merge(KEPT)
    factory.deployed = None
    assert factory.deploy(commit) == 0
    assert factory.live == (without(OLD, "worker") if applied else OLD)


@pytest.mark.parametrize(
    ("shown", "wanted", "confirmed"),
    [
        ([({"region": "eu", "size": 1}, {"region": "us", "size": 1})], ({"region": "eu"}, {"region": "us"}), True),
        # two PRs' changes of one field, one of them safe, are one change of the deploy's plan
        (
            [({"r": "eu", "size": 1}, {"r": "us", "size": 1}), ({"r": "eu", "size": 1}, {"r": "eu", "size": 2})],
            ({"r": "eu", "size": 1}, {"r": "us", "size": 2}),
            True,
        ),
        ([({"region": "eu"}, {"region": "us"})], ({"region": "eu"}, {"region": "asia"}), False),
        # a volume added since is removed too: no plan showed that, an empty one included
        ([({"a": {"at": "/a"}}, {})], ({"a": {"at": "/a"}, "b": {}}, {}), False),
    ],
)
def test_a_destructive_update_is_confirmed_by_each_value_it_moves(
    monkeypatch: pytest.MonkeyPatch,
    shown: list[tuple[dict, dict]],
    wanted: tuple[dict, dict],
    confirmed: bool,  # noqa: FBT001
) -> None:
    def planned(before: dict, after: dict) -> dict:
        change = {"path": "p", "summary": "s", "severity": "destructive", "before": before, "after": after}
        return {"environmentId": "env", "changeSet": {"changes": [change]}}

    plans = {str(number): planned(*pair) for number, pair in enumerate(shown)}
    monkeypatch.setattr(railway_apply, "pr_plan", plans.get)
    assert railway_apply.unreviewed(planned(*wanted), list(plans)) == ([] if confirmed else ["s"])
