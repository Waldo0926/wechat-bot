"""Exercise the receive script in an isolated deployment tree, without system services."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

import pytest


@pytest.mark.skipif(not shutil.which("rsync"), reason="deployment requires rsync")
def test_receive_keeps_the_app_accessible_and_preserves_runtime_data(tmp_path):
    app = tmp_path / "app"
    app.mkdir(mode=0o755)
    (app / "data").mkdir(mode=0o700)
    (app / "data" / "keep").write_text("runtime data")
    (app / ".env").write_text("runtime settings")
    (app / "old.py").write_text("old version")
    commands = tmp_path / "bin"
    commands.mkdir()
    for name in ("systemctl", "sleep"):
        command = commands / name
        command.write_text("#!/bin/sh\nexit 0\n")
        command.chmod(0o755)
    script = Path(__file__).resolve().parents[1] / "deploy" / "receive.sh"
    receiver = tmp_path / "receive.sh"
    receiver.write_text(script.read_text().replace("/opt/wechat-bot", str(app)))
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode="w:gz") as archive:
        for name, content in {"wxbot/__init__.py": b"", "deploy/install.sh": b"#!/bin/sh\nexit 0\n"}.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(content))
    result = subprocess.run(
        ["sh", str(receiver)], input=payload.getvalue(), capture_output=True,
        env={**os.environ, "SSH_ORIGINAL_COMMAND": "a" * 40, "PATH": str(commands) + os.pathsep + os.environ["PATH"]},
    )
    assert result.returncode == 0, result.stderr.decode()
    assert app.stat().st_mode & 0o777 == 0o755
    assert (app / "data").stat().st_mode & 0o777 == 0o700
    assert (app / "data" / "keep").read_text() == "runtime data"
    assert (app / ".env").read_text() == "runtime settings"
    assert (app / "DEPLOYED_COMMIT").read_text().strip() == "a" * 40
    assert (tmp_path / "app.previous" / "old.py").read_text() == "old version"


def test_systemd_unit_sets_memory_limits():
    unit = (Path(__file__).resolve().parents[1] / "deploy" / "wechat-bot.service").read_text(encoding="utf-8")
    lines = [line.strip() for line in unit.splitlines()]
    assert "MemoryHigh=3G" in lines
    assert "MemoryMax=4G" in lines
