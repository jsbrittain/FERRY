from app.cli import role_capabilities_cmd


def test_prints_every_role_and_capability(capsys):
    role_capabilities_cmd()
    output = capsys.readouterr().out

    for role in ("researcher", "moderator", "maintainer", "admin"):
        assert f"| {role} |" in output
    assert "`bundle.create`" in output
    assert "`audit.read`" in output
