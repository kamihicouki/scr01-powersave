"""scr01_power_monitor.py の単体テスト。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "monitor"))
import scr01_power_monitor as mon  # noqa: E402


class Scr01PowerMonitorTests(unittest.TestCase):
    def test_parse_probe_output_extracts_fields(self) -> None:
        raw = "\n".join(
            [
                "LEVEL=85",
                "STATUS=Not charging",
                "NET_MODE=11",
                "STORE_MODE=0",
                "WAN_PING=3 packets transmitted, 3 received, 0% packet loss",
            ]
        )
        fixed_now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone(timedelta(hours=9)))
        parsed = mon.parse_probe_output(raw, now=fixed_now)
        self.assertEqual(parsed["level"], "85")
        self.assertEqual(parsed["net_mode"], "11")
        self.assertEqual(parsed["store_mode"], "0")
        self.assertNotIn("error", parsed)

    def test_parse_probe_output_handles_error(self) -> None:
        parsed = mon.parse_probe_output("ERR:device offline")
        self.assertEqual(parsed["error"], "ERR:device offline")

    def test_collect_and_heal_triggers_net_and_store_mode_fixes(self) -> None:
        commands: list[str] = []

        def fake_runner(adb_bin: str, target: str, cmd: str) -> str:
            commands.append(cmd)
            if len(commands) == 1:
                return "LEVEL=80\nNET_MODE=26\nSTORE_MODE=1\n"
            return ""

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "nested" / "power.jsonl"
            data = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                ping_target="1.1.1.1",
                expected_net_mode="11",
                shell_runner=fake_runner,
            )
            self.assertTrue(data["healed_net_mode"])
            self.assertTrue(data["healed_store_mode"])
            self.assertEqual(len(commands), 3)
            self.assertIn("preferred_network_mode1 11", commands[1])
            self.assertIn("store_mode", commands[2])
            lines = log_file.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            loaded = json.loads(lines[0])
            self.assertEqual(loaded["level"], "80")

    def test_collect_and_heal_dry_run_skips_heal_commands(self) -> None:
        commands: list[str] = []

        def fake_runner(adb_bin: str, target: str, cmd: str) -> str:
            commands.append(cmd)
            return "LEVEL=82\nNET_MODE=9\nSTORE_MODE=1\n"

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "power.jsonl"
            data = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                dry_run_heal=True,
                shell_runner=fake_runner,
            )
            self.assertTrue(data["healed_net_mode"])
            self.assertTrue(data["healed_store_mode"])
            self.assertEqual(len(commands), 1)


if __name__ == "__main__":
    unittest.main()
