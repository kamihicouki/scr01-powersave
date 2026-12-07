# SCR01 電源・バッテリー・省電力検証メモ

対象機種: Galaxy 5G Mobile Wi-Fi (SCR01 / SM-H412J, MediaTek MT6853 / Dimensity 700, Android 11)

## 1. 実測ベンチマーク（2026年実機運用結果）

| 項目 | チューニング前 | チューニング後 | 変化 |
|---|---:|---:|---|
| 消費電流目安 | ~303 mAh/h | ~179 mAh/h | **約 41% 削減** |
| バッテリー・筐体温度 | 47.9 °C | 30〜31 °C | **約 17 °C 低下** |
| パケットドロップ (`rmnet0`/`swlan0`) | 負荷時発生あり | **0** | 安定維持 |

## 2. UVLO 電源断と `store_mode` ラッチの罠

常時給電運用でバッテリー膨張を防ぐために sysfs 経由の充電バイパス（`/sys/class/power_supply/battery/store_mode` や `normal_mode_bypass`）を有効化する手法が知られていますが、SCR01 実機では以下のリスクが確認されました。

1. **`store_mode=1` のラッチ現象**: 一度 `1` にすると環境やタイミングによって解除されず充電が停止したままになり、バッテリー残量が低下して **UVLO（低電圧保護）による突然の電源断・再起動ループ** を引き起こします。
2. **USB 給電瞬断時の即時電源断**: バイパス有効時は USB ケーブルの抜去や給電瞬断がそのままシャットダウンにつながります。

### 到達した安全な構成

- `store_mode` および `normal_mode_bypass` はブート時および定期監視で **常に `0` を強制** する。
- 代わりに Samsung Android 標準のバッテリー保護機能と通常充電制御を使う:
  - `settings put system protect_battery 1`（最大充電量を制限し劣化・膨張を抑制）
  - `settings put system adaptive_fast_charging 0`（急速充電を無効化し発熱を抑制）

## 3. CPU 周波数・コア制御の根拠

実機は MediaTek `mt6853`（A55×6 + A76×2）を搭載しています。ルーター用途（24〜30Mbps 程度のテザリング）の負荷計測では CPU busy 率は 8〜9% 程度であり、ピーククロックを解放しても待機発熱が増えるだけでした。

- `policy0` (A55×6): 上限 `1.287 GHz`
- `policy6` (A76×1): 上限 `1.129 GHz`
- `cpu7` (A76 残り1コア): `offline`（`0`）

これにより通常テザリングのパケットドロップ `0` を維持したまま発熱を大幅に抑制できています。

## 4. 消費電力計測時の注意点（`power_supply` と Android 統計）

- SCR01 の `power_supply` では `current_now` / `voltage_now` と `batt_current_ua_now` の単位・符号解釈が異なるケースがあるため、積算・電力換算には `batt_current_ua_now` と `voltage_now` を併用して確認してください。
- Android の `BatteryStats` が表示するモデム／Wi-Fi 消費 mAh は定数モデル（`PowerProfile` × 活動時間）であり、Wi-Fi AP (`swlan0`) の実消費電力を直接分離計測するレール値は取得できません（AP 通信中でも Wi-Fi 側消費が `0` と計上される場合があります）。評価は端末全体の燃料計変化と温度・ドロップ率で行います。
