"""What the workflows promise, read from their files: GitHub is never asked."""

import os
import re
import subprocess
from pathlib import Path
from typing import Any

import yaml

from checks import stamp
from ci.setup import REQUIRED_CHECKS
from migrations.prove import WORK

GATES = {"check": 30, "verify": 120, "migrations": 30}  # the minutes after which each is ended, everywhere
FOLDER = stamp.ROOT / ".github"


def workflow(name: str) -> dict[Any, Any]:
    content = yaml.safe_load((FOLDER / "workflows" / f"{name}.yml").read_text())
    content["on"] = content.pop(True)  # YAML reads the key `on` as true
    return content


def steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return job["steps"]


def step(job: dict[str, Any], **wanted: Any) -> dict[str, Any]:
    """The only step with these values."""
    (found,) = [one for one in steps(job) if wanted.items() <= one.items()]
    return found


def checkout_of(job: dict[str, Any]) -> dict[str, Any]:
    (found,) = [one for one in steps(job) if one.get("uses", "").startswith("actions/checkout@")]
    return found


def files_of_lfs(job: str) -> dict[str, bool]:
    """What its checkout needs to get the pictures of the website, and CQL and E. Every gate needs some of them."""
    return {"lfs": True} if job in GATES else {}


PULL_REQUEST = {  # it relies on dvc.lock, but for the migrations, which have no record there
    "check": "just check --recorded",
    "verify": "just verify --recorded",
    "migrations": "just prove-all-migrations --if-touched",
}
FULL = {"check": "just check --full", "verify": "just verify --full", "migrations": "just prove-all-migrations"}


def test_ci_runs_only_for_pull_requests():
    assert workflow("ci")["on"] == {"pull_request": {"branches": ["main"]}}


def test_only_the_release_runs_on_main():
    pushed = [file.stem for file in (FOLDER / "workflows").glob("*.yml") if "push" in workflow(file.stem)["on"]]
    assert pushed == ["release"]


def test_only_a_newer_push_to_a_pull_request_cancels_a_run():
    """Every pull request has a group of its own."""
    assert workflow("ci")["concurrency"] == {"group": "ci-${{ github.ref }}", "cancel-in-progress": True}


def test_the_jobs_are_the_gates_with_their_limits():
    jobs = workflow("ci")["jobs"]
    assert set(jobs) == set(GATES)
    for gate, limit in GATES.items():
        job = jobs[gate]
        assert job["name"] == gate  # the protection of main requires it by this name
        assert job["runs-on"] == "ubuntu-24.04"
        assert "if" not in job and "needs" not in job  # a skipped job would count as passed
        ran = step(job, run=PULL_REQUEST[gate])
        assert ran["timeout-minutes"] == limit
        assert limit < job["timeout-minutes"]
        assert "if" not in ran and "continue-on-error" not in ran


def test_the_commit_that_was_pushed_is_tested_not_githubs_own_merge():
    for name, job in workflow("ci")["jobs"].items():
        pushed = {"ref": "${{ github.event.pull_request.head.sha }}", "fetch-depth": 0, "persist-credentials": False}
        assert checkout_of(job)["with"] == pushed | files_of_lfs(name)


def test_only_the_setup_keeps_something_between_runs():
    for name in ("ci", "release"):
        for job in workflow(name)["jobs"].values():
            assert not any("actions/cache" in one.get("uses", "") for one in steps(job))


def test_the_setup_pins_what_draws_the_pictures():
    setup = yaml.safe_load((FOLDER / "actions/setup/action.yml").read_text())["runs"]
    used = {name: one for one in steps(setup) for name, _, _ in [one["uses"].partition("@")]}
    node = used["actions/setup-node"]["with"]
    assert node["node-version-file"] == ".node-version"
    assert (stamp.ROOT / node["cache-dependency-path"]).exists()
    cache = used["nix-community/cache-nix-action"]["with"]
    read = ["website/nixpkgs.json", "website/browser.py"]  # the version, and the list of the packages
    assert f"hashFiles({', '.join(f"'{file}'" for file in read)})" in cache["primary-key"]
    assert all((stamp.ROOT / file).exists() for file in read)
    names = list(used)
    assert names.index("cachix/install-nix-action") < names.index("nix-community/cache-nix-action")
    for name in ("actions/setup-node", "cachix/install-nix-action", "nix-community/cache-nix-action"):
        assert re.fullmatch(r"[0-9a-f]{40}", used[name]["uses"].partition("@")[2])


def test_installing_nix_leaves_temporary_files_outside_the_home_folder():
    """Else the containers of the tests get mounts below it, and an empty home folder to hold them."""
    setup = yaml.safe_load((FOLDER / "actions/setup/action.yml").read_text())["runs"]
    (nix,) = [one for one in steps(setup) if one["uses"].startswith("cachix/install-nix-action@")]
    assert nix["env"] == {"TMPDIR": "/tmp"}


def own_limit(gate: str, folder: Path, *arguments: str) -> int:
    """The minutes after which omc/bin/<gate> ends itself.

    Stand-ins for what it may start only show how they were called. Without one for uv, a gate that lost its limit would
    really run in here, and this test in it again.
    """
    for name in ("timeout", "uv"):
        (folder / name).write_text('#!/bin/sh\necho "${0##*/} $@"\n')
        (folder / name).chmod(0o755)
    path = f"{folder}{os.pathsep}{os.environ['PATH']}"
    command = [stamp.ROOT / "omc/bin" / gate, *arguments]
    shown = subprocess.run(command, env=os.environ | {"PATH": path}, capture_output=True, text=True, check=True).stdout
    found = re.fullmatch(rf"timeout --kill-after=10 (\d+)m uv run --frozen python -m checks\.run {gate}(.*)\n", shown)
    assert found and found[2].split() == list(arguments), shown
    return int(found[1])


def test_the_gates_end_themselves_after_the_same_limits(tmp_path: Path):
    for gate in ("check", "verify"):
        for arguments in ([], ["--full"], ["--recorded"]):
            assert own_limit(gate, tmp_path, *arguments) == GATES[gate]


def test_the_page_about_the_tests_names_these_limits():
    page = (stamp.ROOT / "docs/architecture/testing.md").read_text()
    limits = re.findall(r"^\| `(\w+)` \| (\d+) minutes \|$", page, re.MULTILINE)
    assert {gate: int(limit) for gate, limit in limits} == GATES


def test_the_job_of_the_migrations_keeps_the_proofs_that_failed():
    for name in ("ci", "release"):
        job = workflow(name)["jobs"]["migrations"]
        (kept,) = [one for one in steps(job) if one.get("uses", "").startswith("actions/upload-artifact@")]
        assert kept["if"] == "always()"
        assert stamp.ROOT / kept["with"]["path"] == WORK


def test_verify_checks_the_design():
    job = workflow("ci")["jobs"]["verify"]
    assert "if" not in step(job, run="just design-integrity-check")


def passes(one: dict[str, Any], folder: Path) -> bool:
    """Runs a step's command in the folder, with the shell GitHub gives it."""
    shell = {None: ["bash", "-e"], "bash": ["bash", "--noprofile", "--norc", "-eo", "pipefail"]}[one.get("shell")]
    return subprocess.run([*shell, "-c", one["run"]], cwd=folder, capture_output=True).returncode == 0


def test_a_gate_that_changes_a_file_fails(tmp_path: Path):
    clean, recorded, changed, broken = (tmp_path / name for name in ("clean", "recorded", "changed", "broken"))
    for folder in (clean, recorded, changed):
        subprocess.run(["git", "init", "--quiet", folder], check=True)
    (recorded / "dvc.lock").touch()
    (changed / "new.txt").touch()
    broken.mkdir()
    (broken / ".git").write_text("no repository")  # so that git status itself fails
    release = workflow("release")["jobs"]
    for job in [*workflow("ci")["jobs"].values(), *(release[gate] for gate in GATES)]:
        unchanged = step(job, name="The gate changed no file")
        assert unchanged["if"] == "success() || failure()"
        assert "git status --porcelain --untracked-files=all" in unchanged["run"]
        assert passes(unchanged, clean)
        assert passes(unchanged, recorded)  # on main it can be outdated after two merges
        assert not passes(unchanged, changed)
        assert not passes(unchanged, broken)


def test_no_workflow_reads_a_secret_or_may_write_by_itself():
    for file in FOLDER.rglob("*.yml"):
        assert "secrets" not in file.read_text(), file
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert workflow(file.stem)["permissions"] == {"contents": "read"}
    for job in workflow("ci")["jobs"].values():
        assert "permissions" not in job


def test_every_action_is_pinned_to_a_commit():
    """GitHub refuses any other, since a tag can be moved to other code. The version stands beside it for Dependabot."""
    used = [
        line.split("uses:")[1].strip()
        for file in FOLDER.rglob("*.yml")
        for line in file.read_text().splitlines()
        if "uses:" in line and "uses: ./" not in line
    ]
    assert used
    for one in used:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", one), one


def test_pull_requests_never_run_with_the_rights_of_main():
    for file in (FOLDER / "workflows").glob("*.yml"):
        assert not {"pull_request_target", "workflow_run"} & set(workflow(file.stem)["on"])


def test_every_merge_starts_a_release_and_only_the_newest_waits():
    release = workflow("release")
    assert release["on"] == {"push": {"branches": ["main"]}}
    assert release["concurrency"] == {"group": "release", "cancel-in-progress": False}


def test_a_release_runs_every_gate_in_full_first():
    jobs = workflow("release")["jobs"]
    assert set(jobs) == {*GATES, "release"}
    assert all("if" not in job for job in jobs.values())
    for gate, limit in GATES.items():
        assert step(jobs[gate], run=FULL[gate])["timeout-minutes"] == limit
        assert limit < jobs[gate]["timeout-minutes"]
        assert not any("continue-on-error" in one for one in steps(jobs[gate]))
    assert set(jobs["release"]["needs"]) == set(GATES)


def test_the_full_run_on_main_uses_new_seeds():
    """A pull request tries the migrations with the same ones each time, so that it can't fail by chance."""
    jobs = workflow("release")["jobs"]
    assert step(jobs["migrations"], run=FULL["migrations"])["env"] == {"MIGRATION_SEEDS": "new"}
    assert "MIGRATION_SEEDS" not in step(jobs["verify"], run=FULL["verify"]).get("env", {})
    assert "MIGRATION_SEEDS" not in (FOLDER / "workflows/ci.yml").read_text()


def test_only_the_job_that_releases_may_write_and_it_takes_the_tested_commit():
    jobs = workflow("release")["jobs"]
    assert [name for name, job in jobs.items() if "permissions" in job] == ["release"]
    assert jobs["release"]["permissions"] == {"contents": "write"}
    for name, job in jobs.items():
        tested = {"ref": "${{ github.sha }}", "fetch-depth": 0, "persist-credentials": False}
        assert checkout_of(job)["with"] == tested | files_of_lfs(name)


def test_a_release_carries_the_package_that_it_builds_itself():
    """Only the last step gets the token: what builds the website is code of others."""
    job = workflow("release")["jobs"]["release"]
    python = "uv run --no-project --python 3.14 python -m"
    assert [one["run"] for one in steps(job) if "run" in one] == [
        f"{python} website package",
        "uv build --clear",
        f"{python} website packed dist/*.whl",
        f"{python} ci.release ${{{{ github.run_number }}}} dist/*.whl",
    ]
    assert ["env" in one for one in steps(job) if "run" in one] == [False, False, False, True]
    (node,) = [one for one in steps(job) if one.get("uses", "").startswith("actions/setup-node@")]
    assert node["with"] == {"node-version-file": ".node-version"}  # and nothing kept from another run


def test_the_protection_requires_exactly_the_jobs_of_ci():
    assert set(REQUIRED_CHECKS) == set(workflow("ci")["jobs"])
