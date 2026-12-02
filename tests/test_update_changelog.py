from scripts.update_changelog import parse_git_log, render_changelog


def test_changelog_includes_commit_details_and_skips_automation_commit():
    log = (
        "\x1eabc123456789\x1f2026-12-01\x1fLin Wei\x1f修正報價流程\x1fparent123\n"
        "casemgr/quotes.py\n"
        "tests/test_quotes.py\n"
        "docs/操作指引.md\n\n"
        "\x1edef456789012\x1f2026-12-01\x1fgithub-actions[bot]\x1f"
        "docs: update changelog [skip ci]\x1fparent456\n"
        "CHANGELOG.md\n\n"
    )

    changelog = render_changelog(parse_git_log(log))

    assert "## 2026-12-01" in changelog
    assert "修正報價流程" in changelog
    assert "Lin Wei (`abc1234`)" in changelog
    assert "`casemgr/quotes.py`, `tests/test_quotes.py`, `docs/操作指引.md`" in changelog
    assert "github-actions[bot]" not in changelog
