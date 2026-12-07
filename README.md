# scr01-powersave

Galaxy 5G Mobile Wi-Fi (**SCR01 / SM-H412J**) を電源常時接続のモバイルルーターとして長期無人運用するための、**KernelSU 起動時省電力スクリプト** と **ADB 遠隔監視・自己修復スクリプト** です。

> **English Summary:** Power-saving boot script (`KernelSU` `/data/adb/service.d`) and remote ADB health-monitoring / self-healing logger for the **Galaxy 5G Mobile Wi-Fi (SCR01 / SM-H412J)**. Uses standard Android OS settings (4G LTE lock, CPU frequency/core limits, `protect_battery=1`) without modifying modem firmware or RF calibration, achieving ~41% power reduction (~303 → ~179 mAh/h) and ~17 °C cooler operation (47.9 °C → 30–31 °C) with zero packet drops.

---

## 主な効果（実機検証ベース）

| 指標 | 適用前 | 適用後 |
|---|---:|---:|
| 消費電流目安 | ~303 mAh/h | **~179 mAh/h（約 41% 削減）** |
| 端末・バッテリー温度 | 47.9 °C | **30〜31 °C** |
| パケットドロップ (`rmnet0` / `swlan0`) | 高負荷時に発生 | **0** |

## ディレクトリ構成

```text
scr01-powersave/
├── device/
│   └── service.d/
│       └── 99-scr01-powersave.sh   # SCR01 実機起動時チューニング (KernelSU)
├── monitor/
│   └── scr01_power_monitor.py      # 遠隔監視ロガー & 4G固定/UVLO対策自己修復
├── docs/
│   ├── power-and-battery-notes.md  # UVLO・store_modeラッチ検証、CPU/電源実測メモ
│   └── domestic-bands.md           # 国内対応周波数帯と 4G LTE 固定の設計メモ
├── tests/
│   └── test_monitor.py             # 監視スクリプトの単体テスト
├── .env.example
└── LICENSE
```

## 導入手順

### 1. SCR01 実機側 (`device/service.d/99-scr01-powersave.sh`)

1. スクリプト内の `WHITELIST_PACKAGES` を必要に応じて編集します（例: VPN/トンネルアプリ、AP 維持アプリ、SMS 受信アプリ等）。
2. ADB 経由で SCR01 の `/data/adb/service.d/` へ配置し、実行権限を付与して再起動します。

```bash
adb push device/service.d/99-scr01-powersave.sh /data/local/tmp/99-scr01-powersave.sh
adb shell 'su -c "mkdir -p /data/adb/service.d && mv /data/local/tmp/99-scr01-powersave.sh /data/adb/service.d/99-scr01-powersave.sh && chmod 0755 /data/adb/service.d/99-scr01-powersave.sh"'
```

### 2. 監視・自己修復側 (`monitor/scr01_power_monitor.py`)

`.env.example` を参考に環境変数を設定（または CLI 引数を指定）して実行します。`hermes-plugin-adb-tunnel` と組み合わせると、遠隔サーバー（VPS 等）から `127.0.0.1:<port>` 経由で 30 分ごとの自動監視・自己修復が可能です。

```bash
export SCR01_ADB_TARGET="127.0.0.1:15403"
export SCR01_POWER_LOG="./logs/scr01_power_log.jsonl"
python3 monitor/scr01_power_monitor.py
```

#### cron 設定例（30 分ごと）

事前にログディレクトリを作成してから `crontab -e` 等へ登録してください:

```bash
mkdir -p "$HOME/.hermes/logs"
```

```cron
*/30 * * * * SCR01_ADB_TARGET=127.0.0.1:15403 SCR01_POWER_LOG=$HOME/.hermes/logs/scr01_power_log.jsonl /usr/bin/python3 /path/to/scr01-powersave/monitor/scr01_power_monitor.py >> $HOME/.hermes/logs/scr01_power_monitor.err 2>&1
```

## テスト

```bash
sh -n device/service.d/99-scr01-powersave.sh
python3 -m unittest discover -s tests -v
```

## 法令・技適・免責事項

- 本リポジトリは **モデムファームウェア、NVRAM、RF 出力、無線校正データ等の技術基準適合証明（技適）に関わる領域を一切変更しません**。Android OS 標準のネットワークモード設定（4G LTE 固定）・CPU 周波数上限・充電保護設定（`protect_battery=1`）のみを利用します。
- Root 化（KernelSU）および実機の連続運用は端末保証の対象外となり、バッテリー劣化・発熱・通信挙動を含め **すべて自己責任** にてご利用ください。

## ライセンス

MIT License ([LICENSE](LICENSE))
