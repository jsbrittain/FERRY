from pathlib import Path

from app.services.dockerfile_policy import validate_custom_dockerfile


def _validate(tmp_path: Path, content: str) -> str | None:
    path = tmp_path / "Dockerfile"
    path.write_text(content)
    return validate_custom_dockerfile(path)


def test_extends_the_supplied_base_image(tmp_path):
    assert (
        _validate(
            tmp_path,
            "ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nRUN pip install requests\n",
        )
        is None
    )


def test_allows_multi_stage_from_the_supplied_base(tmp_path):
    assert (
        _validate(
            tmp_path,
            "ARG BASE_IMAGE\n"
            "FROM ${BASE_IMAGE} AS build\n"
            "RUN echo build\n"
            "FROM build AS final\n"
            "COPY --from=build /tmp/x /tmp/x\n",
        )
        is None
    )


def test_rejects_an_arbitrary_base_image(tmp_path):
    error = _validate(tmp_path, "FROM nginx:latest\n")
    assert error is not None
    assert "FROM ${BASE_IMAGE}" in error


def test_rejects_an_add_url(tmp_path):
    error = _validate(
        tmp_path,
        "ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nADD https://example.com/x /x\n",
    )
    assert error is not None
    assert "ADD from a URL" in error


def test_rejects_add_url_in_json_form(tmp_path):
    error = _validate(
        tmp_path,
        'ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nADD ["https://example.com/x", "/x"]\n',
    )
    assert error is not None
    assert "ADD from a URL" in error


def test_rejects_copy_from_an_arbitrary_image(tmp_path):
    error = _validate(
        tmp_path,
        "ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\nCOPY --from=nginx:latest /x /x\n",
    )
    assert error is not None
    assert "--from=nginx:latest" in error


def test_rejects_run_mount_from_an_arbitrary_image(tmp_path):
    error = _validate(
        tmp_path,
        "ARG BASE_IMAGE\nFROM ${BASE_IMAGE}\n"
        "RUN --mount=type=bind,from=nginx:latest,target=/x true\n",
    )
    assert error is not None
    assert "--from=nginx:latest" in error


def test_handles_continuations_and_comments(tmp_path):
    assert (
        _validate(
            tmp_path,
            "# comment\n"
            "ARG BASE_IMAGE\n"
            "FROM ${BASE_IMAGE} \\\n"
            "  AS build\n"
            "RUN echo ok\n",
        )
        is None
    )


def test_rejects_an_empty_dockerfile(tmp_path):
    error = _validate(tmp_path, "\n")
    assert error == "Custom Build Dockerfile is empty"


def test_rejects_an_unreadable_path(tmp_path):
    error = validate_custom_dockerfile(tmp_path / "missing")
    assert error is not None
    assert "Could not read Dockerfile" in error
