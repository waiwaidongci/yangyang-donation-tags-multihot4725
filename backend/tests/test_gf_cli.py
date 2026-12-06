"""End-to-end test that the demo script regenerates its artifacts."""
import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SCRIPT = BACKEND / "scripts" / "run_group_forward.py"
DEMO_DIR = BACKEND / "demo" / "group_forward"
ROOT_REPORT = BACKEND.parents[0] / "GROUP_FORWARD_READBACK.md"


def test_demo_script_runs_and_writes_verified_artifacts():
    completed = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=str(BACKEND),
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout
    assert (DEMO_DIR / "group_forward_case.json").is_file()
    assert (DEMO_DIR / "group_forward_journal.json").is_file()
    assert (DEMO_DIR / "group_forward_groups.csv").is_file()
    assert (DEMO_DIR / "READBACK.md").is_file()
    assert ROOT_REPORT.is_file()

    readback = json.loads((DEMO_DIR / "group_forward_readback.json").read_text(encoding="utf-8"))
    verification = readback["verification"]
    assert verification["west_exact_dp_matches_bruteforce"]["blocks_match"] is True
    storm = verification["concurrent_same_key_sign_storm"]
    assert storm["exactly_one_new_receipt"] is True
    assert storm["replayed_calls"] == 7
    assert verification["withdraw_keeps_history"]["seed_withdrawn_still_present"] is True
    assert verification["original_readback_immutable"]["mutation_isolated"] is True

    csv_text = (DEMO_DIR / "group_forward_groups.csv").read_text(encoding="utf-8")
    assert csv_text.splitlines()[0].startswith("station_id,source,group_id")
    assert "west_partner" in csv_text and "market_partner" in csv_text
