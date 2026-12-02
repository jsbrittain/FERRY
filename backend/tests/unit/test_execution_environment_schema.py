import pytest

from app.schemas.execution_environment import supported_interpreters


@pytest.mark.parametrize(
    "runtime,expected",
    [
        ("nextflow-25.10", ["nextflow"]),
        ("python-3.13", ["python", "shell"]),
        ("python-3.14", ["python", "shell"]),
        ("conda", ["python", "shell"]),
        ("r-4.4", ["r", "shell"]),
        ("julia-1.10", ["python", "shell", "r"]),
    ],
)
def test_supported_interpreters_by_runtime(runtime, expected):
    assert supported_interpreters(runtime) == expected


def test_nextflow_does_not_offer_script_interpreters():
    """A workflow environment runs Nextflow itself; a .py entrypoint there would
    be rejected by the interpreter, so the UI must not offer it."""
    assert supported_interpreters("nextflow-25.10") == ["nextflow"]
