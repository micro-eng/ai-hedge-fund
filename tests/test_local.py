"""Local doctor: bootstrap dirs, refuse cloud VMs, don't leak secrets."""

from pathlib import Path

from src.factory.local import doctor, in_cursor_cloud, main


def test_bootstrap_creates_dirs_and_env(tmp_path):
    (tmp_path / "src/factory").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[tool.poetry]\n")
    (tmp_path / "src/factory/system.py").write_text("# marker\n")
    (tmp_path / ".env.example").write_text("FINANCIAL_DATASETS_API_KEY=your-financial-datasets-api-key\n")
    report = doctor(
        root=tmp_path,
        bootstrap=True,
        probe=lambda host: False,
        cloud=False,
    )
    assert (tmp_path / "memory/history").is_dir()
    assert (tmp_path / "data/factory").is_dir()
    assert (tmp_path / "logs").is_dir()
    assert (tmp_path / ".env").exists()
    assert report["created"]
    assert report["cloud_agent"] is False


def test_doctor_reports_cloud_as_blocker(tmp_path):
    (tmp_path / "src/factory").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[tool.poetry]\n")
    (tmp_path / "src/factory/system.py").write_text("# marker\n")
    report = doctor(root=tmp_path, bootstrap=True, probe=lambda host: True, cloud=True)
    assert report["cloud_agent"] is True
    assert any("Cloud Agent" in item for item in report["blockers"])


def test_healthy_local_has_next_commands(tmp_path, monkeypatch):
    (tmp_path / "src/factory").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[tool.poetry]\n")
    (tmp_path / "src/factory/system.py").write_text("# marker\n")
    (tmp_path / ".env").write_text("FINANCIAL_DATASETS_API_KEY=fd-test-key\n")
    monkeypatch.setenv("FINANCIAL_DATASETS_API_KEY", "fd-test-key")
    monkeypatch.setenv("OLLAMA_FLEET", "http://127.0.0.1:11434")
    report = doctor(root=tmp_path, bootstrap=True, probe=lambda host: True, cloud=False)
    assert report["blockers"] == []
    assert report["fleet_ok"] is True
    assert report["vendor_key_configured"] is True
    assert any("paper_session" in item for item in report["next"])


def test_cli_cloud_exit_code(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "src/factory").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text("[tool.poetry]\n")
    (tmp_path / "src/factory/system.py").write_text("# marker\n")
    monkeypatch.setattr("src.factory.local.in_cursor_cloud", lambda: True)
    assert main(["--bootstrap", "--json"]) == 3


def test_cloud_layout_helper_matches_opt_cursor():
    expected = Path("/opt/cursor/cloud-agent-tools").is_dir()
    assert in_cursor_cloud() is expected
