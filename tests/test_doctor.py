import base64
import csv
import hashlib
import io
from email.message import Message
from pathlib import Path

from whypip.doctor import assess_root_evidence, doctor_data, render_doctor, run_doctor


class FakeDistribution:
    def __init__(self, root, name, version="1.0", requires=(), requested=False, record=True):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.metadata = Message()
        self.metadata["Name"] = name
        self.metadata["Version"] = version
        for requirement in requires:
            self.metadata["Requires-Dist"] = requirement
        self.metadata_text = self.metadata.as_string()
        self.files = {}
        self.requested = requested
        self.record_enabled = record
        self.version = version
        self._refresh_record()

    def _refresh_record(self):
        rows = []
        for relative, content in sorted(self.files.items()):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
            rows.append((relative, "sha256=" + digest, str(len(content))))
        rows.append(("demo.dist-info/RECORD", "", ""))
        stream = io.StringIO()
        csv.writer(stream, lineterminator="\n").writerows(rows)
        self.record_text = stream.getvalue()
        record_path = self.root / "demo.dist-info" / "RECORD"
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(self.record_text, encoding="utf-8")

    def read_text(self, filename):
        if filename == "METADATA":
            return self.metadata_text
        if filename == "RECORD":
            return self.record_text if self.record_enabled else None
        if filename == "REQUESTED":
            return "" if self.requested else None
        return None

    def locate_file(self, path):
        return self.root / path


def test_doctor_reports_missing_and_incompatible_dependencies(tmp_path):
    root = FakeDistribution(tmp_path / "root", "application", requires=["missing>=2", "widget<1"])
    widget = FakeDistribution(tmp_path / "widget", "widget", version="1.5")
    report = run_doctor([root, widget])
    findings = {item.code for item in report.findings}
    assert "dependency_missing" in findings
    assert "dependency_version_mismatch" in findings
    assert report.error_count == 2


def test_doctor_uses_requested_marker_and_never_guesses_orphans(tmp_path):
    app = FakeDistribution(tmp_path / "app", "application", requires=["framework>=1"], requested=True)
    framework = FakeDistribution(tmp_path / "framework", "framework", requires=["leaf"])
    leaf = FakeDistribution(tmp_path / "leaf", "leaf")
    unmarked = FakeDistribution(tmp_path / "unmarked", "unmarked")
    report = run_doctor([unmarked, leaf, framework, app])
    statuses = {item.canonical_name: item.status for item in report.orphan_assessments}
    assert statuses == {
        "application": "requested",
        "framework": "dependency",
        "leaf": "dependency",
        "unmarked": "unknown",
    }
    assert "not a removal recommendation" in render_doctor(report)
    assert report.orphan_counts == {"requested": 1, "dependency": 2, "unknown": 1}


def test_doctor_does_not_treat_missing_requested_as_orphan(tmp_path):
    package = FakeDistribution(tmp_path / "package", "package")
    report = run_doctor([package])
    assert report.orphan_assessments[0].status == "unknown"


def test_doctor_validates_record_hash_and_size(tmp_path):
    package = FakeDistribution(tmp_path / "package", "package")
    package.files["demo.py"] = b"print('valid')\n"
    package._refresh_record()
    report = run_doctor([package])
    assert not {item.code for item in report.findings}.intersection(
        {"record_hash_mismatch", "record_size_mismatch"}
    )
    (package.root / "demo.py").write_bytes(b"tampered")
    report = run_doctor([package])
    assert {item.code for item in report.findings}.intersection(
        {"record_hash_mismatch", "record_size_mismatch"}
    ) == {"record_hash_mismatch", "record_size_mismatch"}


def test_doctor_reports_missing_record_file_and_malformed_record(tmp_path):
    missing = FakeDistribution(tmp_path / "missing", "missing")
    missing.files["lost.py"] = b"x"
    missing._refresh_record()
    (missing.root / "lost.py").unlink()
    report = run_doctor([missing])
    assert "record_file_missing" in {item.code for item in report.findings}

    malformed = FakeDistribution(tmp_path / "malformed", "malformed")
    malformed.record_text = '"unterminated\n'
    report = run_doctor([malformed])
    assert "record_malformed" in {item.code for item in report.findings}


def test_doctor_reports_duplicate_metadata_and_malformed_fields(tmp_path):
    first = FakeDistribution(tmp_path / "first", "same")
    second = FakeDistribution(tmp_path / "second", "SAME")
    report = run_doctor([first, second])
    assert "metadata_duplicate_distribution" in {item.code for item in report.findings}
    assert all(item.status == "unknown" for item in report.orphan_assessments)


def test_doctor_json_contract_is_versioned_and_deterministic(tmp_path):
    package = FakeDistribution(tmp_path / "package", "package", requested=True)
    first = doctor_data(run_doctor([package]))
    second = doctor_data(run_doctor([package]))
    assert first == second
    assert first["schema_version"] == "whypip.doctor.v1"
    assert first["summary"]["orphan_status"]["requested"] == 1


def test_orphan_reachability_does_not_leak_extras_from_unrelated_packages(tmp_path):
    app = FakeDistribution(
        tmp_path / "app", "application", requires=["framework"], requested=True
    )
    framework = FakeDistribution(
        tmp_path / "framework",
        "framework",
        requires=['plugin; extra == "gui"'],
    )
    unrelated = FakeDistribution(
        tmp_path / "unrelated",
        "unrelated",
        requires=["framework[gui]"],
    )
    plugin = FakeDistribution(tmp_path / "plugin", "plugin")
    report = run_doctor([app, framework, unrelated, plugin])
    statuses = {item.canonical_name: item.status for item in report.orphan_assessments}
    assert statuses["framework"] == "dependency"
    assert statuses["plugin"] == "unknown"
    assert statuses["unrelated"] == "unknown"


def test_unreadable_requested_marker_produces_unknown(tmp_path):
    class UnreadableRequested(FakeDistribution):
        def read_text(self, filename):
            if filename == "REQUESTED":
                raise OSError("permission denied")
            return super().read_text(filename)

    package = UnreadableRequested(tmp_path / "package", "package")
    report = run_doctor([package])
    assert report.orphan_assessments[0].status == "unknown"
    assert "could not be read" in report.orphan_assessments[0].reason


def test_doctor_accepts_legacy_pkg_info_metadata(tmp_path):
    class LegacyDistribution(FakeDistribution):
        def read_text(self, filename):
            if filename == "METADATA":
                return None
            if filename == "PKG-INFO":
                return self.metadata_text
            return super().read_text(filename)

    package = LegacyDistribution(tmp_path / "legacy", "legacy")
    report = run_doctor([package])
    assert "metadata_missing" not in {item.code for item in report.findings}
    assert report.orphan_assessments[0].status == "unknown"


def test_doctor_reports_malformed_metadata(tmp_path):
    package = FakeDistribution(tmp_path / "malformed", "malformed")
    package.metadata_text = "Name: malformed\nVersion 1.0\n\n"
    report = run_doctor([package])
    codes = {item.code for item in report.findings}
    assert "metadata_malformed" in codes
    assert "metadata_version_missing" in codes


def test_doctor_ignores_missing_bytecode_cache_entries(tmp_path):
    package = FakeDistribution(tmp_path / "cache", "cache")
    package.files["__pycache__/module.cpython-311.pyc"] = b"compiled"
    package._refresh_record()
    (package.root / "__pycache__" / "module.cpython-311.pyc").unlink()
    report = run_doctor([package])
    assert "record_file_missing" not in {item.code for item in report.findings}


def test_doctor_supports_additional_fixed_length_hashes(tmp_path):
    package = FakeDistribution(tmp_path / "hashes", "hashes")
    package.files["module.py"] = b"content"
    package._refresh_record()
    digest = base64.urlsafe_b64encode(hashlib.sha224(b"content").digest()).decode().rstrip("=")
    package.record_text = "module.py,sha224={0},7\ndemo.dist-info/RECORD,,\n".format(digest)
    (package.root / "demo.dist-info" / "RECORD").write_text(package.record_text, encoding="utf-8")
    report = run_doctor([package])
    codes = {item.code for item in report.findings}
    assert "record_unsupported_hash" not in codes
    assert "record_hash_mismatch" not in codes


def test_doctor_handles_variable_length_hash_algorithms(tmp_path):
    package = FakeDistribution(tmp_path / "shake", "shake")
    package.files["module.py"] = b"content"
    package._refresh_record()
    digest = base64.urlsafe_b64encode(hashlib.shake_128(b"content").digest(32)).decode().rstrip("=")
    package.record_text = "module.py,shake_128={0},7\ndemo.dist-info/RECORD,,\n".format(digest)
    (package.root / "demo.dist-info" / "RECORD").write_text(package.record_text, encoding="utf-8")
    report = run_doctor([package])
    assert "record_unsupported_hash" in {item.code for item in report.findings}


def test_assess_root_evidence_does_not_scan_record(tmp_path):
    class RecordMustNotBeRead(FakeDistribution):
        def read_text(self, filename):
            if filename == "RECORD":
                raise AssertionError("root evidence assessment must not scan RECORD")
            return super().read_text(filename)

    app = RecordMustNotBeRead(
        tmp_path / "app", "application", requires=["framework"], requested=True
    )
    framework = RecordMustNotBeRead(tmp_path / "framework", "framework")

    assessments = assess_root_evidence([app, framework])

    statuses = {item.canonical_name: item.status for item in assessments}
    assert statuses == {"application": "requested", "framework": "dependency"}


def test_doctor_uses_foreign_python_marker_environment_for_dependency_checks(tmp_path):
    application = FakeDistribution(
        tmp_path / "application",
        "application",
        requires=["old-runtime; python_version < '3.10'"],
    )

    host_report = run_doctor([application], environment={"python_version": "3.11"})
    foreign_report = run_doctor(
        [application],
        environment={"python_version": "3.9", "python_full_version": "3.9.18"},
    )

    assert "dependency_missing" not in {item.code for item in host_report.findings}
    assert "dependency_missing" in {item.code for item in foreign_report.findings}


def test_doctor_uses_foreign_python_marker_environment_for_root_evidence(tmp_path):
    application = FakeDistribution(
        tmp_path / "application",
        "application",
        requires=["legacy-runtime; python_version < '3.10'"],
        requested=True,
    )
    dependency = FakeDistribution(tmp_path / "legacy", "legacy-runtime")

    foreign = run_doctor(
        [application, dependency],
        environment={"python_version": "3.9", "python_full_version": "3.9.18"},
    )
    modern = run_doctor(
        [application, dependency],
        environment={"python_version": "3.11", "python_full_version": "3.11.18"},
    )

    foreign_status = {
        item.canonical_name: item.status for item in foreign.orphan_assessments
    }
    modern_status = {
        item.canonical_name: item.status for item in modern.orphan_assessments
    }
    assert foreign_status["legacy-runtime"] == "dependency"
    assert modern_status["legacy-runtime"] == "unknown"
