from pathlib import Path

import pytest

from app.execution.command import (
    build_check_command,
    build_command,
    bundle_params_file,
    container_env,
)
from app.execution.profiles import (
    STANDARD_PROFILE_NAME,
    WORKFLOW_PROFILE_NAME,
    profile_for,
)
from app.schemas.analysis_bundle import Interpreter


class TestBuildCommand:
    @pytest.mark.parametrize(
        "interpreter,executable",
        [
            (Interpreter.PYTHON, "python"),
            (Interpreter.SHELL, "bash"),
            (Interpreter.R, "Rscript"),
        ],
    )
    def test_script_interpreters(self, interpreter, executable):
        command = build_command(
            interpreter=interpreter, entrypoint="run.py", arguments=""
        )
        assert command == [executable, "/analysis/run.py"]

    def test_arguments_are_split(self):
        command = build_command(
            interpreter=Interpreter.PYTHON,
            entrypoint="run.py",
            arguments='--input "/data/a b.csv" --n 3',
        )
        assert command == [
            "python",
            "/analysis/run.py",
            "--input",
            "/data/a b.csv",
            "--n",
            "3",
        ]

    def test_shell_interpreter_is_bash(self):
        command = build_command(interpreter=Interpreter.SHELL, entrypoint="run.sh")
        assert command[0] == "bash"

    def test_nextflow_uses_run_subcommand(self):
        command = build_command(interpreter=Interpreter.NEXTFLOW, entrypoint="main.nf")
        assert command == ["nextflow", "run", "/analysis/main.nf"]

    def test_nextflow_with_params_file(self):
        command = build_command(
            interpreter=Interpreter.NEXTFLOW,
            entrypoint="main.nf",
            params_file="/analysis/params/ferry.yml",
        )
        assert command == [
            "nextflow",
            "run",
            "/analysis/main.nf",
            "-params-file",
            "/analysis/params/ferry.yml",
        ]

    def test_nextflow_appends_arguments_after_params(self):
        command = build_command(
            interpreter=Interpreter.NEXTFLOW,
            entrypoint="main.nf",
            arguments="-resume",
            params_file="/analysis/params/ferry.yml",
        )
        assert command[-1] == "-resume"
        assert command.index("-params-file") < command.index("-resume")

    def test_empty_entrypoint_targets_analysis_root(self):
        command = build_command(interpreter=Interpreter.PYTHON, entrypoint="")
        assert command == ["python", "/analysis"]


class TestProfiles:
    def test_standard_runtime_keeps_defaults(self):
        profile = profile_for("python-3.14")
        assert profile.name == STANDARD_PROFILE_NAME
        assert profile.runtime is None
        assert profile.user is None
        assert profile.pids_limit is None

    def test_nextflow_runtime_uses_sysbox(self):
        profile = profile_for("nextflow-1.0")
        assert profile.name == WORKFLOW_PROFILE_NAME
        assert profile.runtime == "sysbox-runc"
        assert profile.user == "root"
        assert profile.pids_limit and profile.pids_limit >= 2048

    def test_unknown_runtime_is_standard(self):
        assert profile_for("conda") == profile_for("python-3.13")

    def test_bundle_params_file_detected(self, tmp_path: Path):
        assert bundle_params_file(tmp_path) is None
        (tmp_path / "params").mkdir()
        (tmp_path / "params" / "ferry.yml").write_text("outdir: /output\n")
        assert bundle_params_file(tmp_path) == "/analysis/params/ferry.yml"

    def test_container_env_sets_home_and_heap_bound_for_nextflow(self):
        env = container_env(Interpreter.NEXTFLOW)
        assert env["HOME"] == "/work"
        assert env["NXF_HOME"] == "/work/.nxf"
        assert env["NXF_OPTS"] == "-XX:MaxRAMPercentage=25.0"

    def test_container_env_is_empty_for_other_interpreters(self):
        assert container_env(Interpreter.PYTHON) == {}
        assert container_env(Interpreter.SHELL) == {}


class TestBuildCheckCommand:
    def test_python_compiles_without_writing_bytecode(self):
        command = build_check_command(
            interpreter=Interpreter.PYTHON, entrypoint="run.py"
        )
        assert command[:2] == ["python", "-c"]
        assert "compile(" in command[2]
        assert "/analysis/run.py" in command[2]

    def test_shell_uses_syntax_check(self):
        command = build_check_command(
            interpreter=Interpreter.SHELL, entrypoint="run.sh"
        )
        assert command == ["bash", "-n", "/analysis/run.sh"]

    def test_r_parses_the_file(self):
        command = build_check_command(interpreter=Interpreter.R, entrypoint="run.R")
        assert command[0] == "Rscript"
        assert "parse(" in command[2]

    def test_nextflow_inspects_with_params(self):
        command = build_check_command(
            interpreter=Interpreter.NEXTFLOW,
            entrypoint="main.nf",
            params_file="/analysis/params/ferry.yml",
        )
        assert command[:3] == ["nextflow", "inspect", "/analysis/main.nf"]
        assert "-format" in command
        assert "-params-file" in command
