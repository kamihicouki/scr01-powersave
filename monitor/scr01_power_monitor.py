#!/usr/bin/env python3
"""SCR01 遠隔電力・電波・スループット監視および自己修復スクリプト。

ADB（USB または Hermes ADB Tunnel 経由）で SCR01 のバッテリー・CPU・通信統計を収集し、
JSONL 形式で記録する。4G LTE 固定設定の逸脱や store_mode / normal_mode_bypass の
意図しない有効化を検知した場合は自動的に修復し、成否を検証する。
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
from typing import Any

JST = timezone(timedelta(hours=9))

DEVICE_PROBE_SCRIPT = r'''
echo "SERIAL=$(getprop ro.serialno 2>/dev/null)"
echo "MODEL=$(getprop ro.product.model 2>/dev/null)"
echo "LEVEL=$(cat /sys/class/power_supply/battery/capacity 2>/dev/null)"
echo "STATUS=$(cat /sys/class/power_supply/battery/status 2>/dev/null)"
echo "CURR_NOW=$(cat /sys/class/power_supply/battery/current_now 2>/dev/null)"
echo "CURR_AVG=$(cat /sys/class/power_supply/battery/current_avg 2>/dev/null)"
echo "UA_NOW=$(cat /sys/class/power_supply/battery/batt_current_ua_now 2>/dev/null)"
echo "CHG_TEMP=$(cat /sys/class/power_supply/battery/chg_temp 2>/dev/null)"
echo "CHG_SRC=$(cat /sys/class/power_supply/battery/batt_charging_source 2>/dev/null)"
SM=$(cat /sys/class/power_supply/battery/store_mode 2>/dev/null)
if [ -z "$SM" ]; then SM=$(su -c 'cat /sys/class/power_supply/battery/store_mode 2>/dev/null' 2>/dev/null); fi
echo "STORE_MODE=$SM"
NMB=$(cat /sys/class/power_supply/battery/normal_mode_bypass 2>/dev/null)
if [ -z "$NMB" ]; then NMB=$(su -c 'cat /sys/class/power_supply/battery/normal_mode_bypass 2>/dev/null' 2>/dev/null); fi
echo "NORMAL_MODE_BYPASS=$NMB"
echo "VOLT=$(cat /sys/class/power_supply/battery/voltage_now 2>/dev/null)"
echo "TEMP=$(cat /sys/class/power_supply/battery/temp 2>/dev/null)"
echo "CHG_CNT=$(cat /sys/class/power_supply/battery/charge_counter 2>/dev/null)"
echo "CPU0_CUR=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq 2>/dev/null)"
echo "CPU0_MAX=$(cat /sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq 2>/dev/null)"
echo "CPU6_CUR=$(cat /sys/devices/system/cpu/cpufreq/policy6/scaling_cur_freq 2>/dev/null)"
echo "CPU6_MAX=$(cat /sys/devices/system/cpu/cpufreq/policy6/scaling_max_freq 2>/dev/null)"
echo "CPU7_ON=$(cat /sys/devices/system/cpu/cpu7/online 2>/dev/null)"
echo "LOADAVG=$(cat /proc/loadavg 2>/dev/null)"
echo "RMNET_RX_B=$(cat /sys/class/net/rmnet0/statistics/rx_bytes 2>/dev/null)"
echo "RMNET_TX_B=$(cat /sys/class/net/rmnet0/statistics/tx_bytes 2>/dev/null)"
echo "RMNET_RX_DROP=$(cat /sys/class/net/rmnet0/statistics/rx_dropped 2>/dev/null)"
echo "RMNET_TX_DROP=$(cat /sys/class/net/rmnet0/statistics/tx_dropped 2>/dev/null)"
echo "SWLAN_RX_B=$(cat /sys/class/net/swlan0/statistics/rx_bytes 2>/dev/null)"
echo "SWLAN_TX_B=$(cat /sys/class/net/swlan0/statistics/tx_bytes 2>/dev/null)"
echo "SWLAN_RX_DROP=$(cat /sys/class/net/swlan0/statistics/rx_dropped 2>/dev/null)"
echo "SWLAN_TX_DROP=$(cat /sys/class/net/swlan0/statistics/tx_dropped 2>/dev/null)"
echo "SWLAN_TX_ERR=$(cat /sys/class/net/swlan0/statistics/tx_errors 2>/dev/null)"
echo "NET_MODE=$(settings get global preferred_network_mode1 2>/dev/null)"
echo "NET_MODE_ALL=$(settings get global preferred_network_mode 2>/dev/null)"
echo "MHS_AUTO_HP=$(settings get global sem_mhs_network_auto_high_performance 2>/dev/null)"
echo "PROTECT=$(settings get system protect_battery 2>/dev/null)"
echo "AP_CLIENTS=$(dumpsys wifi | grep -m1 'mConnectedClients.size():' | awk -F: '{print $2}' | tr -d ' ')"
echo "AP_INFO=$(dumpsys wifi | grep -m1 'mCurrentSoftApInfo' | head -c 120)"
echo "SIG=$(dumpsys telephony.registry | grep -m1 'CellSignalStrengthLte:' | head -c 180)"
if [ -n "${PING_TARGET:-}" ]; then
  WAN_PING=$(ping -c 3 -W 2 -i 0.2 "$PING_TARGET" 2>/dev/null | tail -n 2 | tr '\n' ' ')
  echo "WAN_PING=$WAN_PING"
fi
CLI_IP=$(ip -4 neigh show dev swlan0 2>/dev/null | grep -E "REACHABLE|DELAY|STALE" | head -n 1 | awk '{print $1}')
echo "CLI_IP=$CLI_IP"
if [ -n "$CLI_IP" ]; then
  CLI_PING=$(ping -c 3 -W 1 -i 0.2 "$CLI_IP" 2>/dev/null | tail -n 2 | tr '\n' ' ')
  echo "CLI_PING=$CLI_PING"
fi
'''


def adb_shell(adb_bin: str, target: str, cmd: str, *, timeout: float = 25.0) -> str:
    """ADB 経由で端末シェルコマンドを実行し標準出力を返す。非ゼロ終了時は末尾に ERR マーカーを付与する。"""
    args = [adb_bin]
    if target:
        args.extend(["-s", target])
    args.extend(["shell", cmd])
    try:
        res = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        stdout = res.stdout.strip()
        if res.returncode != 0:
            err = res.stderr.strip() or f"exit_code_{res.returncode}"
            if stdout:
                return f"{stdout}\nERR:{err}"
            return f"ERR:{err}"
        return stdout
    except Exception as exc:
        return f"ERR:{exc}"


def parse_probe_output(out: str, *, now: datetime | None = None) -> dict[str, Any]:
    """端末シェル出力の key=value 行を辞書へパースする。"""
    ts = (now or datetime.now(JST)).isoformat()
    data: dict[str, Any] = {"at": ts}
    if not out:
        data["error"] = "empty_output"
        return data
    errors: list[str] = []
    for line in out.splitlines():
        if line.startswith("ERR:"):
            errors.append(line)
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            key = k.strip().lower()
            if key:
                data[key] = v.strip()
    if errors:
        data["error"] = "; ".join(errors)
    return data


def _verify_heal(raw_out: str, check: dict[str, str]) -> bool:
    """修復後の再読み取り出力がすべて期待値に一致するか確認する。"""
    if not raw_out or any(line.startswith("ERR:") for line in raw_out.splitlines()):
        return False
    parsed = parse_probe_output(raw_out)
    return all(parsed.get(k) == v for k, v in check.items())


def collect_and_heal(
    *,
    adb_bin: str,
    target: str,
    log_path: Path,
    ping_target: str = "1.1.1.1",
    expected_net_mode: str = "11",
    expected_serial: str = "",
    dry_run_heal: bool = False,
    shell_runner: Any = adb_shell,
) -> dict[str, Any]:
    """計測を実行し、必要時は自己修復＋再確認を行い、結果を JSONL に追記して返す。"""
    clean_ping = ping_target.strip()
    prefix = f"PING_TARGET={shlex.quote(clean_ping)}\n" if clean_ping else "PING_TARGET=''\n"
    out = shell_runner(adb_bin, target, prefix + DEVICE_PROBE_SCRIPT)
    data = parse_probe_output(out)
    heal_errors: list[str] = []

    expected_clean = expected_serial.strip()
    if expected_clean and data.get("serial") != expected_clean:
        heal_errors.append(
            f"serial_mismatch:expected={expected_clean},actual={data.get('serial', '')}"
        )
    elif "error" not in data:
        serial_guard = (
            f'[ "$(getprop ro.serialno 2>/dev/null)" = {shlex.quote(expected_clean)} ] '
            '|| { echo "ERR:serial_mismatch"; exit 1; }; '
            if expected_clean
            else ""
        )
        # 監視対象 sysfs 値（store_mode / normal_mode_bypass）が読めない場合は正常と見なさない
        missing_safety = [
            key for key in ("store_mode", "normal_mode_bypass") if data.get(key, "") == ""
        ]
        if missing_safety:
            heal_errors.append(f"safety_read_failed:{','.join(missing_safety)}")

        # 自己修復 1: 4G LTE 固定と付随設定（3項目すべてを検証・修復）
        want_net_all = f"{expected_net_mode},{expected_net_mode}"
        net_drift = (
            (data.get("net_mode") not in (None, "", expected_net_mode))
            or (data.get("net_mode_all") not in (None, "", want_net_all))
            or (data.get("mhs_auto_hp") not in (None, "", "0"))
        )
        if net_drift:
            if dry_run_heal:
                data["would_heal_net_mode"] = True
            else:
                heal_out = shell_runner(
                    adb_bin,
                    target,
                    (
                        f"{serial_guard}"
                        f"settings put global preferred_network_mode1 {expected_net_mode} && "
                        f"settings put global preferred_network_mode {want_net_all} && "
                        "settings put global sem_mhs_network_auto_high_performance 0 && "
                        "echo NET_MODE=$(settings get global preferred_network_mode1 2>/dev/null) && "
                        "echo NET_MODE_ALL=$(settings get global preferred_network_mode 2>/dev/null) && "
                        "echo MHS_AUTO_HP=$(settings get global sem_mhs_network_auto_high_performance 2>/dev/null)"
                    ),
                )
                if _verify_heal(
                    heal_out,
                    {
                        "net_mode": expected_net_mode,
                        "net_mode_all": want_net_all,
                        "mhs_auto_hp": "0",
                    },
                ):
                    data["healed_net_mode"] = True
                else:
                    data["healed_net_mode"] = False
                    heal_errors.append(f"net_mode_heal_failed:{heal_out or 'empty'}")

        # 自己修復 2: UVLO を誘発する store_mode / normal_mode_bypass の両方を監視・解除
        if data.get("store_mode") == "1" or data.get("normal_mode_bypass") == "1":
            if dry_run_heal:
                data["would_heal_store_mode"] = True
            else:
                inner_cmd = (
                    "echo 0 > /sys/class/power_supply/battery/store_mode && "
                    "echo 0 > /sys/class/power_supply/battery/normal_mode_bypass && "
                    "echo STORE_MODE=$(cat /sys/class/power_supply/battery/store_mode 2>/dev/null) && "
                    "echo NORMAL_MODE_BYPASS=$(cat /sys/class/power_supply/battery/normal_mode_bypass 2>/dev/null)"
                )
                heal_out = shell_runner(
                    adb_bin,
                    target,
                    f"{serial_guard}su -c {shlex.quote(inner_cmd)}",
                )
                if _verify_heal(heal_out, {"store_mode": "0", "normal_mode_bypass": "0"}):
                    data["healed_store_mode"] = True
                else:
                    data["healed_store_mode"] = False
                    heal_errors.append(f"store_mode_heal_failed:{heal_out or 'empty'}")

    if heal_errors:
        existing = str(data.get("error") or "").strip()
        data["error"] = "; ".join([x for x in (existing, *heal_errors) if x])

    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(data, ensure_ascii=False) + "\n")
    return data


def build_parser() -> argparse.ArgumentParser:
    """CLI 引数パーサーを構築する。"""
    parser = argparse.ArgumentParser(description="SCR01 遠隔電力・通信監視および自己修復ツール")
    parser.add_argument(
        "--target",
        default=os.environ.get("SCR01_ADB_TARGET", "127.0.0.1:15403"),
        help="ADB 接続先シリアルまたは host:port (環境変数: SCR01_ADB_TARGET)",
    )
    parser.add_argument(
        "--log",
        default=os.environ.get("SCR01_POWER_LOG", "./logs/scr01_power_log.jsonl"),
        help="JSONL ログ出力先 (環境変数: SCR01_POWER_LOG)",
    )
    parser.add_argument(
        "--adb-bin",
        default=os.environ.get("ADB_BIN", "adb"),
        help="adb 実行バイナリのパス (環境変数: ADB_BIN)",
    )
    parser.add_argument(
        "--ping-target",
        default=os.environ.get("SCR01_PING_TARGET", "1.1.1.1"),
        help="WAN 疎通確認先ホスト (環境変数: SCR01_PING_TARGET, 空文字でスキップ)",
    )
    parser.add_argument(
        "--expected-net-mode",
        default=os.environ.get("SCR01_EXPECTED_NET_MODE", "11"),
        help="維持する preferred_network_mode1 値 (既定: 11 = LTE only)",
    )
    parser.add_argument(
        "--expected-serial",
        default=os.environ.get("SCR01_EXPECTED_SERIAL", ""),
        help="誤端末への修復防止用に照合する ro.serialno (環境変数: SCR01_EXPECTED_SERIAL)",
    )
    parser.add_argument(
        "--dry-run-heal",
        action="store_true",
        help="自己修復コマンドを実行せず検知フラグのみ記録する",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """エントリポイント。"""
    args = build_parser().parse_args(argv)
    if not str(args.expected_net_mode).isdigit():
        raise SystemExit("ERROR: --expected-net-mode は数値で指定してください。")
    data = collect_and_heal(
        adb_bin=args.adb_bin,
        target=args.target,
        log_path=Path(args.log).expanduser(),
        ping_target=args.ping_target,
        expected_net_mode=str(args.expected_net_mode),
        expected_serial=str(args.expected_serial),
        dry_run_heal=bool(args.dry_run_heal),
    )
    print(json.dumps(data, ensure_ascii=False))
    return 0 if "error" not in data else 1


if __name__ == "__main__":
    raise SystemExit(main())
