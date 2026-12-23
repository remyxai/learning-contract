"""Pytest wrapper for the script-based test suite."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent

def test_contract_suite():
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "test_contract.py")],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert r.returncode == 0, r.stdout + r.stderr

def test_fixtures_conformance():
    r = subprocess.run([sys.executable, str(ROOT / "tests" / "test_fixtures.py")],
                       capture_output=True, text=True, cwd=str(ROOT))
    assert "21/21 fixtures conformant" in r.stdout, r.stdout + r.stderr
    assert r.returncode == 0
