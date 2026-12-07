"""scr01_power_monitor.py の単体テスト。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "monitor"))
import scr01_power_monitor as mon  # noqa: E402


class Scr01PowerMonitorTests(unittest.TestCase):
    def test_parse_probe_output_extracts_fields_and_partial_errors(self) -> None:
        raw = "\n".join(
            [
                "LEVEL=85",
                "STATUS=Not charging",
                "NET_MODE=11",
                "STORE_MODE=0",
                "NORMAL_MODE_BYPASS=0",
                "WAN_PING=3 packets transmitted, 3 received, 0% packet loss",
            ]
        )
        fixed_now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone(timedelta(hours=9)))
        parsed = mon.parse_probe_output(raw, now=fixed_now)
        self.assertEqual(parsed["level"], "85")
        self.assertEqual(parsed["net_mode"], "11")
        self.assertEqual(parsed["store_mode"], "0")
        self.assertEqual(parsed["normal_mode_bypass"], "0")
        self.assertNotIn("error", parsed)

        partial = mon.parse_probe_output("LEVEL=85\nERR:exit_code_1", now=fixed_now)
        self.assertEqual(partial["level"], "85")
        self.assertEqual(partial["error"], "ERR:exit_code_1")

    def test_adb_shell_preserves_nonzero_error_even_with_stdout(self) -> None:
        fake_proc = subprocess.CompletedProcess(
            args=["adb", "shell", "echo"],
            returncode=1,
            stdout="LEVEL=77\n",
            stderr="device closed",
        )
        with patch("scr01_power_monitor.subprocess.run", return_value=fake_proc):
            out = mon.adb_shell("adb", "127.0.0.1:15403", "echo")
        parsed = mon.parse_probe_output(out)
        self.assertEqual(parsed["level"], "77")
        self.assertIn("device closed", parsed["error"])

    def test_collect_and_heal_triggers_on_partial_net_drift_and_quotes_su(self) -> None:
        commands: list[str] = []

        def fake_runner(adb_bin: str, target: str, cmd: str) -> str:
            commands.append(cmd)
            if len(commands) == 1:
                return (
                    "SERIAL=TEST01\nLEVEL=80\nNET_MODE=11\nNET_MODE_ALL=26,26\n"
                    "MHS_AUTO_HP=1\nSTORE_MODE=0\nNORMAL_MODE_BYPASS=1\n"
                )
            if len(commands) == 2:
                return "NET_MODE=11\nNET_MODE_ALL=11,11\nMHS_AUTO_HP=0\n"
            return "STORE_MODE=0\nNORMAL_MODE_BYPASS=0\n"

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "nested" / "power.jsonl"
            data = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                ping_target="1.1.1.1",
                expected_net_mode="11",
                expected_serial="TEST01",
                shell_runner=fake_runner,
            )
            self.assertTrue(data["healed_net_mode"])
            self.assertTrue(data["healed_store_mode"])
            self.assertNotIn("error", data)
            self.assertEqual(len(commands), 3)
            self.assertIn("preferred_network_mode 11,11", commands[1])
            self.assertIn("getprop ro.serialno", commands[1])
            # su -c の内側が単一引用符で括られていること（外側シェルで $(cat ...) を展開させない）
            self.assertIn("su -c '", commands[2])
            self.assertIn("getprop ro.serialno", commands[2])
            lines = log_file.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            loaded = json.loads(lines[0])
            self.assertEqual(loaded["level"], "80")

    def test_collect_and_heal_rejects_unreadable_safety_controls_and_serial_mismatch(self) -> None:
        def empty_safety_runner(adb_bin: str, target: str, cmd: str) -> str:
            return "SERIAL=TEST01\nLEVEL=80\nNET_MODE=11\nSTORE_MODE=\nNORMAL_MODE_BYPASS=\n"

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "power.jsonl"
            data = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                shell_runner=empty_safety_runner,
            )
            self.assertIn("safety_read_failed", data["error"])

        commands: list[str] = []

        def wrong_serial_runner(adb_bin: str, target: str, cmd: str) -> str:
            commands.append(cmd)
            return "SERIAL=OTHER99\nNET_MODE=26\nSTORE_MODE=1\nNORMAL_MODE_BYPASS=1\n"

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "power2.jsonl"
            data2 = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                expected_serial="TEST01",
                shell_runner=wrong_serial_runner,
            )
            self.assertIn("serial_mismatch", data2["error"])
            self.assertEqual(len(commands), 1)

    def test_collect_and_heal_dry_run_skips_heal_commands(self) -> None:
        commands: list[str] = []

        def fake_runner(adb_bin: str, target: str, cmd: str) -> str:
            commands.append(cmd)
            return "LEVEL=82\nNET_MODE=9\nSTORE_MODE=0\nNORMAL_MODE_BYPASS=1\n"

        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "power.jsonl"
            data = mon.collect_and_heal(
                adb_bin="adb",
                target="127.0.0.1:15403",
                log_path=log_file,
                dry_run_heal=True,
                shell_runner=fake_runner,
            )
            self.assertTrue(data["would_heal_net_mode"])
            self.assertTrue(data["would_heal_store_mode"])
            self.assertEqual(len(commands), 1)


if __name__ == "__main__":
    unittest.main()
