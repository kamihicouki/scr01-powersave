#!/system/bin/sh
# Galaxy 5G Mobile Wi-Fi (SCR01 / SM-H412J) KernelSU service.d 省電力スクリプト
# 配置先: /data/adb/service.d/99-scr01-powersave.sh (chmod 0755)
#
# 特徴:
# - 無線モデム/RFファームウェアには手を加えず、OS標準設定・CPU周波数・充電制御のみを使用
# - store_mode / normal_mode_bypass は意図せずラッチして電源断 (UVLO) を招くため必ず無効化
# - バッテリー寿命保護のため protect_battery=1 と急速充電オフを強制

# Android ブート完了を待機（最大120秒）
i=0
while [ "$(getprop sys.boot_completed)" != "1" ] && [ "$i" -lt 60 ]; do
  sleep 2
  i=$((i + 1))
done
sleep 15

# 1. 電源・バッテリー安全対策:
# store_mode や normal_mode_bypass を有効にすると給電ケーブル抜去時の UVLO 再起動/電源断リスクがあるため必ず 0 に戻す
echo 0 > /sys/class/power_supply/battery/normal_mode_bypass 2>/dev/null
echo 0 > /sys/class/power_supply/battery/store_mode 2>/dev/null
settings put system protect_battery 1 2>/dev/null
settings put system adaptive_fast_charging 0 2>/dev/null

# 2. 高スループット × 省電力 CPU チューニング
# MediaTek Dimensity 700 (MT6853): A55x6 <= 1.287GHz, A76x1 <= 1.129GHz, cpu7 オフライン
# 24〜30Mbps 程度のテザリング負荷でパケットドロップ 0 を維持しつつ発熱・消費電力を抑制
echo 8 1 > /proc/ppm/policy_status 2>/dev/null
echo 0 1287000 > /proc/ppm/policy/userlimit_max_cpu_freq 2>/dev/null
echo 1 1129000 > /proc/ppm/policy/userlimit_max_cpu_freq 2>/dev/null
echo 1287000 > /sys/devices/system/cpu/cpufreq/policy0/scaling_max_freq 2>/dev/null
echo 1129000 > /sys/devices/system/cpu/cpufreq/policy6/scaling_max_freq 2>/dev/null
echo 0 > /sys/devices/system/cpu/cpu7/online 2>/dev/null

# 3. 4G LTE 固定 (preferred_network_mode = 11: LTE only) & エコ動作設定
settings put global sem_mhs_network_auto_high_performance 0 2>/dev/null
settings put global preferred_network_mode1 11 2>/dev/null
settings put global preferred_network_mode 11,11 2>/dev/null

# 4. Doze 有効化と常駐必須アプリ（トンネル・AP維持・SMS等）のホワイトリスト登録
# 環境に合わせて WHITELIST_PACKAGES を変更してください
WHITELIST_PACKAGES="main.hermes.adbtunnel jp.scr01.apkeeper org.fossify.messages"
for pkg in $WHITELIST_PACKAGES; do
  if pm path "$pkg" >/dev/null 2>&1; then
    dumpsys deviceidle whitelist +"$pkg" >/dev/null 2>&1
  fi
done
dumpsys deviceidle enable all >/dev/null 2>&1
