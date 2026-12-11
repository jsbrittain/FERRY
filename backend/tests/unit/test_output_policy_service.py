import os

from app.services.output_policy_service import (
    ReleasePolicy,
    blocked_rules,
    evaluate_outputs,
)
from tests.fixtures.dlp import ADVISORY_OUTPUT, blocked_payload


def _write(root, name: str, content: bytes | str):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, str):
        path.write_text(content)
    else:
        path.write_bytes(content)
    return path


def test_clean_declared_output_passes(tmp_path):
    _write(tmp_path, "summary.csv", "id,count\n1,2\n")
    report = evaluate_outputs(tmp_path, ["summary.csv"])
    assert report.status == "pass"
    assert report.findings == []
    assert report.checked_files == 1


def test_unexpected_file_is_flagged(tmp_path):
    _write(tmp_path, "summary.csv", "id,count\n1,2\n")
    _write(tmp_path, "extra.txt", "hello")
    report = evaluate_outputs(tmp_path, ["summary.csv"])
    assert report.status == "flag"
    assert {finding.rule for finding in report.findings} == {"unexpected_files"}


def test_missing_declared_output_is_flagged(tmp_path):
    report = evaluate_outputs(tmp_path, ["missing.csv"])
    assert report.status == "flag"
    assert "missing_declared_outputs" in {f.rule for f in report.findings}


def test_executable_magic_is_blocked(tmp_path):
    _write(tmp_path, "payload.dat", blocked_payload())
    report = evaluate_outputs(tmp_path, [])
    assert report.status == "block"
    assert "executable_content" in blocked_rules(report.as_dict())


def test_archive_is_blocked_unless_declared(tmp_path):
    _write(tmp_path, "bundle.zip", b"PK\x03\x04" + b"\x00" * 16)
    undeclared = evaluate_outputs(tmp_path, [])
    assert undeclared.status == "block"

    declared = evaluate_outputs(tmp_path, ["bundle.zip"])
    assert declared.status == "flag"


def test_blocked_extension_is_blocked(tmp_path):
    _write(tmp_path, "tool.exe", "not really a binary")
    report = evaluate_outputs(tmp_path, [])
    assert report.status == "block"
    assert "blocked_extension" in blocked_rules(report.as_dict())


def test_file_and_total_size_limits_block(tmp_path):
    _write(tmp_path, "big.csv", "x" * 64)
    report = evaluate_outputs(
        tmp_path,
        [],
        policy=ReleasePolicy(max_file_bytes=32, max_total_bytes=32),
    )
    rules = {finding.rule for finding in report.findings}
    assert report.status == "block"
    assert "file_size" in rules
    assert "total_size" in rules


def test_possible_identifier_is_flagged(tmp_path):
    _write(tmp_path, "records.csv", ADVISORY_OUTPUT)
    report = evaluate_outputs(tmp_path, ["records.csv"])
    assert report.status == "flag"
    assert "possible_email" in {finding.rule for finding in report.findings}


def test_encoded_blob_is_flagged(tmp_path):
    _write(tmp_path, "blob.txt", "A" * 600)
    report = evaluate_outputs(tmp_path, ["blob.txt"])
    assert report.status == "flag"
    assert "encoded_blob" in {finding.rule for finding in report.findings}


def test_csv_row_cap_is_flagged(tmp_path):
    _write(tmp_path, "rows.csv", "id\n1\n2\n3\n")
    report = evaluate_outputs(
        tmp_path,
        ["rows.csv"],
        policy=ReleasePolicy(max_rows=2),
    )
    assert report.status == "flag"
    assert "tabular_rows" in {finding.rule for finding in report.findings}


def test_anomaly_against_previous_release_is_flagged(tmp_path):
    _write(tmp_path, "summary.csv", "x" * 200)
    report = evaluate_outputs(
        tmp_path,
        ["summary.csv"],
        previous={"total_bytes": 10, "file_count": 1},
        policy=ReleasePolicy(anomaly_factor=5.0),
    )
    assert "size_anomaly" in {finding.rule for finding in report.findings}


def test_symlink_is_blocked(tmp_path):
    target = _write(tmp_path, "target.txt", "hello")
    link = tmp_path / "link.txt"
    os.symlink(target, link)
    report = evaluate_outputs(tmp_path, [])
    assert report.status == "block"
    assert "symlink" in blocked_rules(report.as_dict())


def test_decimal_statistics_do_not_look_like_a_phone_number(tmp_path):
    _write(tmp_path, "summary.csv", "std,14.577379737113251,14.908482724370618\n")
    report = evaluate_outputs(tmp_path, ["summary.csv"])
    assert report.status == "pass"


def test_grouped_phone_number_is_flagged(tmp_path):
    _write(tmp_path, "contact.csv", "phone\n+44 20 7946 0958\n")
    report = evaluate_outputs(tmp_path, ["contact.csv"])
    assert "possible_phone" in {finding.rule for finding in report.findings}


def test_csv_column_cap_is_flagged(tmp_path):
    _write(tmp_path, "wide.csv", "a,b,c\n1,2,3\n")
    report = evaluate_outputs(
        tmp_path,
        ["wide.csv"],
        policy=ReleasePolicy(max_columns=2),
    )
    assert "tabular_columns" in {finding.rule for finding in report.findings}


def test_date_and_postcode_are_flagged(tmp_path):
    _write(tmp_path, "dates.csv", "date\n01/02/2026\n")
    _write(tmp_path, "postcodes.csv", "postcode\nSW1A 1AA\n")
    report = evaluate_outputs(tmp_path, ["dates.csv", "postcodes.csv"])
    rules = {finding.rule for finding in report.findings}
    assert "possible_date" in rules
    assert "possible_postcode" in rules


def test_file_count_anomaly_is_flagged(tmp_path):
    for index in range(6):
        _write(tmp_path, f"part-{index}.txt", "x")
    report = evaluate_outputs(
        tmp_path,
        [f"part-{index}.txt" for index in range(6)],
        previous={"total_bytes": 10, "file_count": 1},
        policy=ReleasePolicy(anomaly_factor=5.0),
    )
    assert "file_count_anomaly" in {finding.rule for finding in report.findings}


def test_policy_summary_reports_version_and_results():
    from app.services.output_policy_service import POLICY_VERSION, policy_summary

    summary = policy_summary()
    assert summary["version"] == POLICY_VERSION
    assert {check["result"] for check in summary["checks"]} == {"flag", "block"}
    assert any(check["label"] == "File types" for check in summary["checks"])


def test_missing_declaration_is_flagged(tmp_path):
    _write(tmp_path, "summary.csv", "a,b\n1,2\n")
    report = evaluate_outputs(tmp_path, [], outputs_declared=False)
    assert "missing_outputs_declaration" in {
        finding.rule for finding in report.findings
    }


def test_empty_declaration_marks_files_as_unexpected(tmp_path):
    _write(tmp_path, "summary.csv", "a,b\n1,2\n")
    report = evaluate_outputs(tmp_path, [], outputs_declared=True)
    assert "unexpected_files" in {finding.rule for finding in report.findings}


def test_declared_outputs_pass_with_the_explicit_flag(tmp_path):
    _write(tmp_path, "summary.csv", "a,b\n1,2\n")
    report = evaluate_outputs(
        tmp_path,
        ["summary.csv"],
        outputs_declared=True,
    )
    assert report.status == "pass"
