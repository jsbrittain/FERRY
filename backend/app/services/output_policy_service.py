"""Deterministic output release policy.

Release is the platform's egress boundary. Human review samples; the local LLM
advisory reads only a slice of text. This module applies deterministic checks to
the complete output set, twice: when the worker registers it (so the reviewer
sees the flags) and again immediately before the release package is built (so
the released files are the ones that were checked).

The checks are heuristics, not proof. They are deliberately conservative about
what they block (binaries, archives, oversized output) and use flags for
judgement calls (unexpected files, possible identifiers, encoded blobs).
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.models.audit_event import WORKER_USER_ID, AuditEventType
from app.models.output_set import OutputSet, OutputSetStatus
from app.services.audit_service import create_audit_event

POLICY_VERSION = "2026.12.2"

TEXT_SAMPLE_BYTES = 2 * 1024 * 1024
BASE64_BLOB = re.compile(r"[A-Za-z0-9+/]{512,}={0,2}")

# Extensions that are never a legitimate analysis output.
BLOCKED_EXTENSIONS = {
    ".exe",
    ".dll",
    ".so",
    ".dylib",
    ".bin",
    ".msi",
    ".bat",
    ".cmd",
    ".ps1",
    ".scr",
    ".com",
    ".jar",
}

EXECUTABLE_MAGIC = (
    b"\x7fELF",
    b"MZ",
    b"\xfe\xed\xfa\xce",
    b"\xcf\xfa\xed\xfe",
    b"\xca\xfe\xba\xbe",
    b"\x00asm",
)

ARCHIVE_MAGIC = (
    b"PK\x03\x04",
    b"\x1f\x8b",
    b"7z\xbc\xaf\x27\x1c",
    b"Rar!\x1a\x07",
)

TEXT_EXTENSIONS = {
    ".csv",
    ".tsv",
    ".txt",
    ".json",
    ".md",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".htm",
    ".log",
    ".cfg",
    ".conf",
    ".ini",
    ".rst",
    ".toml",
    ".sql",
}

PII_PATTERNS = {
    "possible_email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    # Grouped digits only. A bare decimal such as 14.577 must not match.
    "possible_phone": re.compile(
        r"(?:\+\d{1,3}[\s.-]?)?\(?\d{2,4}\)?[\s.-]\d{3,4}[\s.-]\d{3,4}"
    ),
    "possible_postcode": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b"),
    "possible_date": re.compile(r"\b\d{2}/\d{2}/(?:19|20)\d{2}\b"),
}

PII_LABELS = {
    "possible_email": "email address",
    "possible_phone": "phone number",
    "possible_postcode": "postcode",
    "possible_date": "date",
}


@dataclass(frozen=True)
class ReleasePolicy:
    max_file_bytes: int = 256 * 1024 * 1024
    max_total_bytes: int = 1024 * 1024 * 1024
    max_rows: int = 1_000_000
    max_columns: int = 512
    anomaly_factor: float = 5.0


@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    message: str
    path: str | None = None


@dataclass
class PolicyReport:
    version: str
    status: str
    findings: list[Finding] = field(default_factory=list)
    checked_files: int = 0
    total_bytes: int = 0
    evaluated_at: str = ""

    def as_dict(self) -> dict:
        return {
            "version": self.version,
            "status": self.status,
            "findings": [asdict(finding) for finding in self.findings],
            "checked_files": self.checked_files,
            "total_bytes": self.total_bytes,
            "evaluated_at": self.evaluated_at,
        }


POLICY_CHECKS = [
    {
        "label": "Declared outputs",
        "result": "flag",
        "description": "Files not listed in outputs.yml, or no declaration provided.",
    },
    {
        "label": "File types",
        "result": "block",
        "description": "Executables, binaries and undeclared archives.",
    },
    {
        "label": "Size",
        "result": "block",
        "description": "A file or the whole set above the platform limit.",
    },
    {
        "label": "Table shape",
        "result": "flag",
        "description": "Too many rows or columns in a table.",
    },
    {
        "label": "Identifiers",
        "result": "flag",
        "description": "Email addresses, phone numbers, postcodes or dates.",
    },
    {
        "label": "Encoded content",
        "result": "flag",
        "description": "Long base64-like blocks.",
    },
    {
        "label": "Anomaly",
        "result": "flag",
        "description": "A set much larger than the previous release.",
    },
]


def policy_summary() -> dict:
    """The user-facing summary of the current policy."""
    return {"version": POLICY_VERSION, "checks": POLICY_CHECKS}


def _normalise(path: str) -> str:
    return path.strip().lstrip("./").replace("\\", "/")


def _sample(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(TEXT_SAMPLE_BYTES)


def _check_tabular(path: Path, policy: ReleasePolicy) -> list[Finding]:
    findings: list[Finding] = []
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        with path.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            first = handle.readline()
            header = next(csv.reader(io.StringIO(first), delimiter=delimiter), [])
            if len(header) > policy.max_columns:
                findings.append(
                    Finding(
                        "tabular_columns",
                        "flag",
                        (
                            f"header has {len(header)} columns "
                            f"(limit {policy.max_columns})"
                        ),
                        path.name,
                    )
                )
            rows = 0
            for _line in handle:
                rows += 1
                if rows > policy.max_rows:
                    findings.append(
                        Finding(
                            "tabular_rows",
                            "flag",
                            f"more than {policy.max_rows} data rows",
                            path.name,
                        )
                    )
                    break
    except OSError:
        findings.append(
            Finding("unreadable", "flag", "file could not be read", path.name)
        )
    return findings


def _check_text(path: Path, sample: bytes) -> list[Finding]:
    findings: list[Finding] = []
    text = sample.decode("utf-8", "replace")
    if BASE64_BLOB.search(text):
        findings.append(
            Finding(
                "encoded_blob",
                "flag",
                "long base64-like blob; verify it is not encoded data",
                path.name,
            )
        )
    for rule, pattern in PII_PATTERNS.items():
        if pattern.search(text):
            findings.append(
                Finding(
                    rule,
                    "flag",
                    f"possible {PII_LABELS[rule]} detected",
                    path.name,
                )
            )
    return findings


def evaluate_outputs(
    root: Path,
    declared_outputs: list[str],
    *,
    outputs_declared: bool | None = None,
    previous: dict | None = None,
    policy: ReleasePolicy | None = None,
) -> PolicyReport:
    policy = policy or ReleasePolicy()
    findings: list[Finding] = []
    declared = {_normalise(item) for item in declared_outputs if item.strip()}
    if outputs_declared is None:
        # Direct callers that pass a list are treated as declared; the worker
        # and release paths pass the bundle's explicit flag.
        outputs_declared = bool(declared)

    files: list[Path] = []
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                findings.append(
                    Finding(
                        "symlink",
                        "block",
                        "symlinks are not allowed in output sets",
                        str(path.relative_to(root)),
                    )
                )
                continue
            if path.is_file():
                files.append(path)

    total_bytes = 0
    actual: set[str] = set()

    for path in files:
        relative = path.relative_to(root).as_posix()
        actual.add(relative)
        size = path.stat().st_size
        total_bytes += size

        if size > policy.max_file_bytes:
            findings.append(
                Finding(
                    "file_size",
                    "block",
                    (
                        f"{size} bytes exceeds the per-file limit of "
                        f"{policy.max_file_bytes}"
                    ),
                    relative,
                )
            )

        suffix = path.suffix.lower()
        if suffix in BLOCKED_EXTENSIONS:
            findings.append(
                Finding(
                    "blocked_extension",
                    "block",
                    f"extension {suffix} is not permitted",
                    relative,
                )
            )

        try:
            head = _sample(path)[:16]
        except OSError:
            findings.append(
                Finding("unreadable", "flag", "file could not be read", relative)
            )
            continue

        if head.startswith(EXECUTABLE_MAGIC):
            findings.append(
                Finding(
                    "executable_content",
                    "block",
                    "file content is executable or a binary object",
                    relative,
                )
            )
            continue

        if head.startswith(ARCHIVE_MAGIC):
            severity = "flag" if relative in declared else "block"
            findings.append(
                Finding(
                    "archive_content",
                    severity,
                    "archive content; declare it explicitly if it is intended",
                    relative,
                )
            )
            continue

        if suffix in TEXT_EXTENSIONS or b"\x00" not in head:
            findings.extend(_check_text(path, _sample(path)))
            if suffix in {".csv", ".tsv"}:
                findings.extend(_check_tabular(path, policy))

    if total_bytes > policy.max_total_bytes:
        findings.append(
            Finding(
                "total_size",
                "block",
                (
                    f"{total_bytes} bytes exceeds the release limit of "
                    f"{policy.max_total_bytes}"
                ),
            )
        )

    if outputs_declared:
        unexpected = sorted(actual - declared)
        if unexpected:
            shown = ", ".join(unexpected[:10])
            findings.append(
                Finding(
                    "unexpected_files",
                    "flag",
                    f"{len(unexpected)} file(s) not declared by the bundle: {shown}",
                )
            )
        missing = sorted(declared - actual)
        if missing:
            findings.append(
                Finding(
                    "missing_declared_outputs",
                    "flag",
                    f"declared output(s) missing: {', '.join(missing[:10])}",
                )
            )
    elif files:
        findings.append(
            Finding(
                "missing_outputs_declaration",
                "flag",
                "no outputs.yml declaration; the unexpected-file check could not run",
            )
        )

    if previous:
        previous_bytes = int(previous.get("total_bytes") or 0)
        previous_files = int(previous.get("file_count") or 0)
        if previous_bytes and total_bytes > previous_bytes * policy.anomaly_factor:
            findings.append(
                Finding(
                    "size_anomaly",
                    "flag",
                    (
                        f"release is {total_bytes / previous_bytes:.1f}x "
                        "the previous release"
                    ),
                )
            )
        if previous_files and len(files) > previous_files * policy.anomaly_factor:
            findings.append(
                Finding(
                    "file_count_anomaly",
                    "flag",
                    (
                        f"{len(files)} files is more than "
                        f"{policy.anomaly_factor}x the previous release"
                    ),
                )
            )

    status = "pass"
    if any(finding.severity == "block" for finding in findings):
        status = "block"
    elif findings:
        status = "flag"

    return PolicyReport(
        version=POLICY_VERSION,
        status=status,
        findings=findings,
        checked_files=len(files),
        total_bytes=total_bytes,
        evaluated_at=datetime.now(timezone.utc).isoformat(),
    )


def _previous_release_metrics(db: Session, output_set: OutputSet) -> dict | None:
    from app.models.execution_request import ExecutionRequest

    request = output_set.execution_request
    previous = (
        db.query(OutputSet)
        .join(ExecutionRequest, OutputSet.execution_request_id == ExecutionRequest.id)
        .filter(
            ExecutionRequest.analysis_bundle_id == request.analysis_bundle_id,
            OutputSet.status == OutputSetStatus.RELEASED,
            OutputSet.id != output_set.id,
        )
        .order_by(OutputSet.released_at.desc())
        .first()
    )
    if previous is None:
        return None
    outputs = previous.outputs
    return {
        "total_bytes": sum(output.size for output in outputs),
        "file_count": len(outputs),
    }


def evaluate_output_set(
    db: Session,
    output_set: OutputSet,
    *,
    root: Path,
    stage: str,
    actor_id=WORKER_USER_ID,
) -> dict:
    """Evaluate the policy, persist the report, and audit a non-pass result."""
    request = output_set.execution_request
    declared = list(request.analysis_bundle.outputs or [])
    outputs_declared = bool(
        getattr(request.analysis_bundle, "outputs_declared", False)
    ) or bool(declared)
    report = evaluate_outputs(
        root,
        declared,
        outputs_declared=outputs_declared,
        previous=_previous_release_metrics(db, output_set),
    )
    output_set.policy_report = report.as_dict()
    output_set.policy_version = report.version
    db.flush()

    if report.status != "pass":
        create_audit_event(
            db,
            event_type=AuditEventType.OUTPUT_SET_POLICY_FLAGGED,
            actor_id=actor_id,
            project_id=request.project_id,
            resource_type="output_set",
            resource_id=output_set.id,
            metadata={
                "stage": stage,
                "status": report.status,
                "version": report.version,
                "rules": sorted({finding.rule for finding in report.findings}),
            },
        )
    return output_set.policy_report


def blocked_rules(report: dict) -> list[str]:
    return [
        finding["rule"]
        for finding in report.get("findings", [])
        if finding.get("severity") == "block"
    ]
