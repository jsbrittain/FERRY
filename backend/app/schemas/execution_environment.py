import uuid
from datetime import datetime

from pydantic import BaseModel, computed_field


def _display_name(runtime: str) -> str:
    lang, *rest = runtime.split("-")
    version_parts = []
    for part in rest:
        if part and part[0].isdigit():
            version_parts.append(part)
        else:
            break
    lang_map = {
        "python": "Python",
        "r": "R",
        "conda": "Conda",
        "nextflow": "Nextflow",
    }
    label = lang_map.get(lang, lang.capitalize())
    version = ".".join(version_parts) if version_parts else ""
    return f"{label} {version}".strip()


def supported_interpreters(runtime: str) -> list[str]:
    """Interpreters an execution environment can run.

    Derived from the runtime, mirroring the Environment Builder registry. The
    workflow class runs Nextflow inside a container that hosts its own daemon;
    language environments run their interpreter (and shell) directly.
    """
    if runtime.startswith("nextflow"):
        return ["nextflow"]
    if runtime.startswith(("python", "conda")):
        return ["python", "shell"]
    if runtime.startswith("r-"):
        return ["r", "shell"]
    return ["python", "shell", "r"]


class ExecutionEnvironmentRead(BaseModel):
    id: uuid.UUID
    identifier: str
    name: str
    runtime: str
    description: str
    status: str
    image_reference: str
    runtime_digest: str = ""
    validation_setup_command: str | None = None
    created_at: datetime
    updated_at: datetime

    @computed_field
    @property
    def display_name(self) -> str:
        return _display_name(self.runtime)

    @computed_field
    @property
    def supported_interpreters(self) -> list[str]:
        return supported_interpreters(self.runtime)

    model_config = {"from_attributes": True}


class ExecutionEnvironmentAdminRead(ExecutionEnvironmentRead):
    definition_path: str | None = None
