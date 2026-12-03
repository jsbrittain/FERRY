from app.builders.base import BuildResult, EnvironmentBuilder
from app.builders.conda import CondaBuilder
from app.builders.nextflow import NextflowBuilder
from app.builders.python import PythonBuilder
from app.builders.registry import registry

registry.register("python-", PythonBuilder)
registry.register("conda", CondaBuilder)
# Matches execution environments whose runtime starts with "nextflow".
registry.register("nextflow", NextflowBuilder)

__all__ = [
    "BuildResult",
    "EnvironmentBuilder",
    "CondaBuilder",
    "NextflowBuilder",
    "PythonBuilder",
    "registry",
]
