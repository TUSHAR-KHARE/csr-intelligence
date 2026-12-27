"""Run export-controller protocol/concurrency tests without a browser."""
from pathlib import Path
import subprocess

def test_export_controller_contracts():
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run(['node','--test','tests/web_export.test.mjs'],cwd=root,capture_output=True,text=True,timeout=40)
    assert result.returncode==0,result.stdout+result.stderr
