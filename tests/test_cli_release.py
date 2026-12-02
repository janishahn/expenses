import pytest

from expenses.cli.release import release_changelog

URL = "https://github.com/janishahn/expenses/compare"


def changelog(unreleased: str) -> str:
    return (
        "# Changelog\n\n## [Unreleased]\n"
        f"{unreleased}\n"
        "## [1.0.0] - 2026-01-01\n\n### Added\n- First.\n\n"
        f"[Unreleased]: {URL}/v1.0.0...HEAD\n"
        f"[1.0.0]: {URL}/v0.9.0...v1.0.0\n"
    )


def test_release_moves_unreleased_into_a_dated_section() -> None:
    text = changelog("\n### Fixed\n- Second.\n")

    assert release_changelog(text, "1.0.1", "1.0.0", "2026-02-03") == (
        "# Changelog\n\n## [Unreleased]\n\n"
        "## [1.0.1] - 2026-02-03\n\n### Fixed\n- Second.\n\n"
        "## [1.0.0] - 2026-01-01\n\n### Added\n- First.\n\n"
        f"[Unreleased]: {URL}/v1.0.1...HEAD\n"
        f"[1.0.1]: {URL}/v1.0.0...v1.0.1\n"
        f"[1.0.0]: {URL}/v0.9.0...v1.0.0\n"
    )


def test_release_refuses_an_empty_unreleased_section() -> None:
    with pytest.raises(SystemExit, match="empty"):
        release_changelog(changelog("\n"), "1.0.1", "1.0.0", "2026-02-03")
