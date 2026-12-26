"""Keep local WP4 development monitoring out of public synthetic demo uploads."""

from __future__ import annotations

import importlib.util
import json
import socket
import sys
import types
from pathlib import Path

from rossmann_forecasting.app import demo_bundle


def test_hf_builder_ignores_local_wp4_artifacts_without_release_authorization(
    tmp_path: Path, monkeypatch
) -> None:
    uploads: dict[str, bytes] = {}

    class RecordingHfApi:
        def __init__(self, token: str) -> None:
            assert token == "synthetic-test-token"

        def upload_file(
            self,
            *,
            path_or_fileobj: bytes | Path,
            path_in_repo: str,
            repo_id: str,
            repo_type: str,
        ) -> None:
            assert repo_id == "fixture/synthetic-demo"
            assert repo_type == "space"
            uploads[path_in_repo] = (
                path_or_fileobj.read_bytes()
                if isinstance(path_or_fileobj, Path)
                else path_or_fileobj
            )

    huggingface_hub = types.ModuleType("huggingface_hub")
    huggingface_hub.HfApi = RecordingHfApi
    monkeypatch.setitem(sys.modules, "huggingface_hub", huggingface_hub)
    monkeypatch.setenv("HF_TOKEN", "synthetic-test-token")
    monkeypatch.setenv("HF_SPACE_REPO", "fixture/synthetic-demo")
    monkeypatch.delenv("WP4_MONITORING_RELEASE_AUTHORIZED", raising=False)

    builder_path = Path(__file__).resolve().parents[1] / "scripts" / "build_hf_space_app.py"
    specification = importlib.util.spec_from_file_location(
        "hf_space_builder_under_test", builder_path
    )
    assert specification is not None and specification.loader is not None
    builder = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(builder)

    repository_root = tmp_path / "repo"
    bundle_path = repository_root / "artifacts/public_demo/demo_bundle.json"
    bundle_path.parent.mkdir(parents=True)
    bundle = demo_bundle.create_demo_bundle()
    bundle_path.write_text(json.dumps(bundle, ensure_ascii=False), encoding="utf-8")

    local_monitoring = (
        repository_root / "reports/generated/development_monitoring/20261225T142040.820445Z"
    )
    local_monitoring.mkdir(parents=True)
    (local_monitoring.parent / "current.json").write_text(
        json.dumps({"run_directory": local_monitoring.name}), encoding="utf-8"
    )
    (local_monitoring / "monitoring_summary.json").write_text(
        '{"private_wp4_sentinel": "real-development-summary-991122"}', encoding="utf-8"
    )
    (local_monitoring / "model_monitoring_report.html").write_text(
        "real-development-report-883311", encoding="utf-8"
    )

    builder.REPOSITORY_ROOT = repository_root
    builder.BUNDLE_PATH = bundle_path

    def forbidden_network(*args, **kwargs) -> None:
        raise AssertionError("The mocked public-builder test must not use the network.")

    monkeypatch.setattr(socket, "socket", forbidden_network)
    builder.main()

    assert set(uploads) == {"README.md", "index.html"}
    html = uploads["index.html"].decode("utf-8")
    bundle_start = html.index("const BUNDLE = ") + len("const BUNDLE = ")
    embedded_bundle, _ = json.JSONDecoder().raw_decode(html[bundle_start:])
    assert embedded_bundle == bundle
    assert bundle["catalog"]["evidence_kind"] == "controlled_synthetic_demo"
    assert "real-development-summary-991122" not in html
    assert "real-development-report-883311" not in html
    assert "model_monitoring_report.html" not in html
    assert "Monitoring Scope" in html
    assert "no chronological monitoring series" in html
    assert "Interactive FastAPI Endpoint Tester" in html
