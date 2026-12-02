import argparse
import datetime
import re
import subprocess
import tomllib
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
COMPARE_URL = "https://github.com/janishahn/expenses/compare"


def release_changelog(text: str, version: str, previous: str, today: str) -> str:
    head, rest = text.split("## [Unreleased]\n", 1)
    unreleased, sep, older = rest.partition("\n## [")
    if not unreleased.strip():
        raise SystemExit("CHANGELOG.md [Unreleased] is empty; write it first.")
    old_link = f"[Unreleased]: {COMPARE_URL}/v{previous}...HEAD"
    if old_link not in older:
        raise SystemExit(f"CHANGELOG.md has no link line `{old_link}`.")
    older = older.replace(
        old_link,
        f"[Unreleased]: {COMPARE_URL}/v{version}...HEAD\n"
        f"[{version}]: {COMPARE_URL}/v{previous}...v{version}",
    )
    return (
        f"{head}## [Unreleased]\n\n## [{version}] - {today}\n\n"
        f"{unreleased.strip()}\n{sep}{older}"
    )


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT_DIR, check=True, capture_output=True, text=True
    ).stdout.strip()


def run(*args: str) -> None:
    subprocess.run(args, cwd=ROOT_DIR, check=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Open the release PR for X.Y.Z from the latest origin/main."
    )
    parser.add_argument("version")
    version = parser.parse_args().version
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"Expected a version like 1.2.3, got {version!r}.")

    changed = git("status", "--porcelain").splitlines()
    if any(line[3:] != "CHANGELOG.md" for line in changed):
        raise SystemExit("Only CHANGELOG.md may have uncommitted changes.")
    run("git", "fetch", "--tags", "origin", "main")
    if git("tag", "--list", f"v{version}"):
        raise SystemExit(f"Tag v{version} already exists.")
    previous = tomllib.loads(git("show", "origin/main:pyproject.toml"))["project"][
        "version"
    ]
    changelog = ROOT_DIR / "CHANGELOG.md"
    today = datetime.datetime.now().astimezone().date().isoformat()
    # Check the changelog before creating the branch, so a refusal leaves no branch.
    release_changelog(changelog.read_text(), version, previous, today)

    branch = f"release/{version}"
    run("git", "switch", "-c", branch, "origin/main")
    changelog.write_text(
        release_changelog(changelog.read_text(), version, previous, today)
    )
    pyproject = ROOT_DIR / "pyproject.toml"
    pyproject_text = pyproject.read_text()
    pyproject.write_text(
        pyproject_text.replace(f'version = "{previous}"', f'version = "{version}"', 1)
    )
    run("uv", "lock")

    title = f"Release {version}"
    run("git", "add", "pyproject.toml", "uv.lock", "CHANGELOG.md")
    run("git", "commit", "-m", title)
    run("git", "push", "-u", "origin", branch)
    run(
        "gh", "pr", "create", "--base", "main", "--head", branch, "--title", title,
        "--body", f"Release {version}. Merge after the Full tests run on `{branch}` passes.",
    )  # fmt: skip
    run("gh", "workflow", "run", "full-tests.yml", "--ref", branch)
    print(
        f"Started Full tests on {branch}. Once it passes: gh pr merge --auto --squash"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
