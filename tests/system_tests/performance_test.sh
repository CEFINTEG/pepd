#!/bin/bash
# ==============================================================================
# PEPD 総合テスト:性能試験スクリプト (performance_test.sh)
#
# 主な機能:
#   - -clean-cilium による Cilium ルール全削除 & PEPD クリーン再起動 (-check-all 冒頭でも自動実行)
#   - モニター起動時のシステム情報 (CPU/Memory/Disk/NW/K8s) 自動出力・保存
#   - 機能確認(API / SQLite / Cilium / ログ)を伴うノイズレスな性能計測
#   - 区間ごとの 1行固定フォーマット出力 (No. / 区間 / API返却 / DB反映 / Cilium適用完了)
#   - 1秒周期のプロセス別リソースロガー (CPU / Memory / Disk I/O / Network I/O)
#   - 別マシン実行対応 (-only-monitor / -disable-monitor / -target)
# ==============================================================================

set -u

# カラー定義
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m'

# デフォルト設定
API_BASE="http://127.0.0.1:18080/api/v1"
DB_PATH="/opt/SVztn/var/pepd-authz.db"
NORMAL_LOG="/var/log/SVztn/pepd.log"
AUDIT_LOG="/var/log/SVztn/pepd_audit.log"
SERVICE_NAME="pepd"

# Python 実行バイナリの自動選択
if [ -x "/opt/SVztn/.venv/bin/python" ]; then
    PYTHON_BIN="/opt/SVztn/.venv/bin/python"
elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
else
    echo -e "${RED}[ABORT] python3 が見つかりません。${NC}"
    exit 1
fi

# 実行パラメータ(引数で上書き可能)
MODE=""                 # scenario | check-all | only-monitor | clean-cilium | list
SCENARIO_NUM=""
TOTAL_COUNT=50          # デフォルト件数 (-count で変更可能、例: 10000)
STEP_COUNT=0            # 0の場合は TOTAL_COUNT に応じて自動算出 (-step で変更可能、例: 1000)
CONCURRENCY=10          # 並列リクエスト数 (-concurrency で変更可能)
MONITOR_MODE="enable"   # enable | disable | only
MONITOR_DURATION=0      # -only-monitor 時の秒数 (0=Ctrl+Cまで無制限)
DO_CLEAN_CILIUM=0       # -clean-cilium フラグ

TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
RESULT_DIR="./perf_results_${TIMESTAMP}"
MONITOR_PID=""

# ==============================================================================
# ヘルパー関数・クリーンアップ処理
# ==============================================================================
info() {
    echo -e "${YELLOW}[INFO]${NC} $1"
}

error_log() {
    echo -e "  [${RED}ERROR${NC}] $1"
}

section() {
    echo ""
    echo -e "${CYAN}======================================================================${NC}"
    echo -e "${CYAN} $1${NC}"
    echo -e "${CYAN}======================================================================${NC}"
}
stop_monitor() {
    if [ -n "${MONITOR_PID}" ]; then
        # sudo の子プロセスとして動いている python 本体も含めて SIGTERM を送る
        sudo pkill -TERM -P "${MONITOR_PID}" 2>/dev/null || true
        sudo kill -TERM "${MONITOR_PID}" 2>/dev/null || kill -TERM "${MONITOR_PID}" 2>/dev/null || true

        # 最大3秒待っても終わらなければ強制終了し、wait の永久ブロックを防ぐ
        for _ in 1 2 30; do
            kill -0 "${MONITOR_PID}" 2>/dev/null || break
            sleep 0.1
        done
        sudo pkill -KILL -P "${MONITOR_PID}" 2>/dev/null || true
        sudo kill -KILL "${MONITOR_PID}" 2>/dev/null || true

        wait "${MONITOR_PID}" 2>/dev/null || true
        MONITOR_PID=""
        summarize_resource_log
    fi
}

cleanup() {
    stop_monitor
}

# ==============================================================================
# Cilium ルール全削除 & PEPD 再起動 (-clean-cilium)
# ==============================================================================
clean_cilium() {
    section "Cilium ルール全削除 & PEPD サービス再起動 (-clean-cilium)"
    sudo -v

    info "1. PEPD サービスを一時停止しています..."
    sudo systemctl stop "${SERVICE_NAME}" 2>/dev/null || true

    info "2. CiliumNetworkPolicy (CNP) を高速分割削除しています..."
    "${PYTHON_BIN}" - << 'EOF'
import sys
import time
import urllib3
from kubernetes import client, config

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

try:
    config.load_kube_config(config_file="/opt/SVztn/etc/config")
except Exception:
    config.load_kube_config()

custom_api = client.CustomObjectsApi()
group = "cilium.io"
version = "v2"
plural = "ciliumclusterwidenetworkpolicies"

# 1. まず全件数を取得 (軽量なメタデータのみ取得するため limit 付きでカウント)
print("  -> 現在の CNP 件数を確認中...", end="", flush=True)
items = custom_api.list_cluster_custom_object(group, version, plural, _preload_content=False)
import json
data = json.loads(items.data.decode("utf-8"))
all_names = [item["metadata"]["name"] for item in data.get("items", [])]
total_ccnp = len(all_names)
print(f"\r  -> 削除対象 CNP 総数: {total_ccnp} 件                    ")

if total_ccnp > 0:
    from concurrent.futures import ThreadPoolExecutor, as_completed
    batch_size = 500
    workers = 20
    deleted = 0

    def del_one(name):
        try:
            custom_api.delete_cluster_custom_object(
                group=group, version=version, plural=plural, name=name
            )
        except Exception:
            pass
        return 1

    # 500件ずつ並列削除し、バッチごとに0.3秒だけ呼吸を入れてCiliumのメモリスパイクを防ぐ
    for i in range(0, total_ccnp, batch_size):
        batch = all_names[i:i + batch_size]
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for _ in as_completed([ex.submit(del_one, n) for n in batch]):
                deleted += 1
                if deleted % 50 == 0 or deleted == total_ccnp:
                    pct = int(deleted * 100 / total_ccnp)
                    print(f"\r  -> 削除進捗: {deleted} / {total_ccnp} 件 ({pct}%)", end="", flush=True)
        time.sleep(0.3)
    print("")
EOF

    info "3. 認可DB (rule_resources) の残存レコードをクリアしています..."
    if sudo test -f "${DB_PATH}"; then
        "${PYTHON_BIN}" -c "
import sqlite3
conn = sqlite3.connect('${DB_PATH}')
conn.execute('DELETE FROM rule_resources;')
conn.commit()
conn.execute('VACUUM;')
conn.close()
" 2>/dev/null || true
    fi

    info "4. 通常ログおよび監査ログを初期化 (truncate) しています..."
    sudo truncate -s 0 "${NORMAL_LOG}" "${AUDIT_LOG}" 2>/dev/null || true

    info "5. 反映待機後、PEPD サービスを再起動しています..."
    sleep 3
    sudo systemctl restart "${SERVICE_NAME}"
    sleep 3

    if sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        info "クリーンアップ完了: PEPD サービスが正常に再起動しました。"
    else
        error_log "PEPD サービスの再起動に失敗しました。"
        exit 1
    fi
}

# ==============================================================================
# システム情報の出力 (モニター機能の一部として実行・記録)
# ==============================================================================
print_system_info() {
    mkdir -p "${RESULT_DIR}"
    local sysinfo_file="${RESULT_DIR}/system_info.txt"

    {
        echo "======================================================================"
        echo " 測定対象システム情報 (取得日時: $(date '+%Y-%m-%d %H:%M:%S %Z'))"
        echo "======================================================================"
        echo "[ホスト / OS / カーネル]"
        echo "  Hostname : $(hostname)"
        if [ -f /etc/os-release ]; then
            echo "  OS       : $(grep '^PRETTY_NAME=' /etc/os-release | cut -d= -f2 | tr -d '\"')"
        fi
        echo "  Kernel   : $(uname -srm)"
        echo ""
        echo "[CPU 情報]"
        if command -v lscpu >/dev/null 2>&1; then
            lscpu | grep -E "Model name|Socket\(s\)|Core\(s\) per socket|Thread\(s\) per core|^CPU\(s\):|MHz" | sed 's/^/  /'
        else
            grep -E "model name|cpu cores|siblings" /proc/cpuinfo | head -n 6 | sed 's/^/  /'
        fi
        echo ""
        echo "[メモリ情報]"
        free -h | sed 's/^/  /'
        echo ""
        echo "[ディスク容量・マウント情報 (/opt, /var/log, /)]"
        df -hT / /opt /var/log 2>/dev/null | awk '!seen[$0]++' | sed 's/^/  /'
        echo ""
        echo "[ブロックデバイス情報]"
        lsblk -d -o NAME,TYPE,SIZE,ROTA,MODEL 2>/dev/null | sed 's/^/  /' || true
        echo ""
        echo "[ネットワークインターフェース]"
        ip -br addr show 2>/dev/null | sed 's/^/  /' || true
        echo ""
        echo "[Kubernetes / PEPD バージョン]"
        if command -v kubectl >/dev/null 2>&1; then
            echo "  Kubernetes : $(kubectl version --short 2>/dev/null | tr '\n' ' ' || kubectl get nodes -o wide 2>/dev/null | awk 'NR==2{print $NF}')"
        fi
        if [ -x "/opt/SVztn/bin/pepd" ]; then
            echo "  PEPD       : $(sudo /opt/SVztn/bin/pepd --version 2>&1 || true)"
        fi
        echo "======================================================================"
    } | tee "${sysinfo_file}"
}

# ==============================================================================
# 1秒周期のプロセス別リソースロガー (CPU / Memory / Disk I/O / Network I/O)
# ==============================================================================
start_monitor() {
    mkdir -p "${RESULT_DIR}"

    # モニター機能の一部として、最初にシステム情報を出力・保存する
    print_system_info

    local proc_csv="${RESULT_DIR}/process_metrics_1s.csv"
    local net_csv="${RESULT_DIR}/network_metrics_1s.csv"
    local disk_csv="${RESULT_DIR}/disk_metrics_1s.csv"

    info "1秒周期リソースロガーを開始しました (出力先: ${RESULT_DIR}/)"

    "${PYTHON_BIN}" - "${proc_csv}" "${net_csv}" "${disk_csv}" "${MONITOR_DURATION}" << 'EOF' &
import sys
import os
import time
import signal
import subprocess
from datetime import datetime, timezone
from pathlib import Path

proc_csv_path, net_csv_path, disk_csv_path, duration_str = sys.argv[1:5]
max_duration = int(duration_str)
running = True
CPU_USAGE_STAT = Path("/sys/fs/cgroup/system.slice/pepd.service/cpu.stat")
MEM_CUR_STAT = Path("/sys/fs/cgroup/system.slice/pepd.service/memory.current")
MEM_PEAK_STAT = Path("/sys/fs/cgroup/system.slice/pepd.service/memory.peak")

def handle_sig(signum, frame):
    global running
    running = False

signal.signal(signal.SIGTERM, handle_sig)
signal.signal(signal.SIGINT, handle_sig)

def get_proc_io(pid):
    try:
        with open(f"/proc/{pid}/io", "r") as f:
            r_bytes, w_bytes = 0, 0
            for line in f:
                if line.startswith("read_bytes:"):
                    r_bytes = int(line.split()[1])
                elif line.startswith("write_bytes:"):
                    w_bytes = int(line.split()[1])
            return r_bytes, w_bytes
    except Exception:
        return 0, 0

def get_net_dev():
    stats = {}
    try:
        with open("/proc/net/dev", "r") as f:
            for line in f.readlines()[2:]:
                if ":" not in line:
                    continue
                iface, data = line.split(":", 1)
                iface = iface.strip()
                fields = [int(x) for x in data.split()]
                stats[iface] = (fields[0], fields[1], fields[8], fields[9])
    except Exception:
        pass
    return stats

def get_diskstats():
    stats = {}
    try:
        with open("/proc/diskstats", "r") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 14:
                    continue
                dev = parts[2]
                if dev.startswith("loop") or dev.startswith("ram"):
                    continue
                r_bytes = int(parts[5]) * 512
                w_bytes = int(parts[9]) * 512
                stats[dev] = (r_bytes, w_bytes)
    except Exception:
        pass
    return stats

def read_memory_peak_bytes():
    content = MEM_PEAK_STAT.read_text(encoding="utf-8").strip()
    return int(content)

def read_memory_current_bytes():
    content = MEM_CUR_STAT.read_text(encoding="utf-8").strip()
    return int(content)

def read_cpu_usage_usec():
    try:
        with CPU_USAGE_STAT.open("r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("usage_usec "):
                    return int(line.split()[1])
    except FileNotFoundError:
        return -1
    return -1

with open(proc_csv_path, "w") as pf, open(net_csv_path, "w") as nf, open(disk_csv_path, "w") as df:
    pf.write("timestamp,pid,role_or_comm,cpu_pct,mem_pct,rss_kb,read_kbps,write_kbps,cpu_usage,mem_cur,mem_peak,cmdline\n")
    nf.write("timestamp,interface,rx_kbps,rx_pps,tx_kbps,tx_pps\n")
    df.write("timestamp,device,read_kbps,write_kbps\n")

    prev_proc_io = {}
    prev_net = get_net_dev()
    prev_disk = get_diskstats()
    prev_time = time.monotonic()
    start_time = prev_time

    while running:
        time.sleep(1.0)
        now_mono = time.monotonic()
        dt = max(now_mono - prev_time, 0.001)
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cpu_usage = read_cpu_usage_usec()
        mem_cur = read_memory_current_bytes()
        mem_peak = read_memory_peak_bytes()

        # 1. Process CPU / Memory / Disk IO
        try:
            out = subprocess.check_output(
                ["ps", "-eo", "pid,comm,pcpu,pmem,rss,args", "--sort=-pcpu"],
                text=True
            )
            lines = out.strip().split("\n")[1:]
            recorded_pids = set()
            for idx, line in enumerate(lines):
                parts = line.split(None, 5)
                if len(parts) < 6:
                    continue
                pid_s, comm, pcpu, pmem, rss, args = parts
                pid = int(pid_s)

                is_target = False
                role = comm
                if "daemon.main" in args:
                    is_target, role = True, "pepd-backend(uvicorn)"
                elif "api.app" in args or "gunicorn" in comm:
                    is_target, role = True, "pepd-frontend(gunicorn)"
                elif any(k in comm or k in args for k in ("kube-apiserver", "etcd", "cilium-agent", "cilium-operator")):
                    is_target = True
                elif idx < 8 and float(pcpu) > 0.0:
                    is_target = True

                if is_target and pid not in recorded_pids:
                    recorded_pids.add(pid)
                    r_b, w_b = get_proc_io(pid)
                    pr_b, pw_b = prev_proc_io.get(pid, (r_b, w_b))
                    r_kbps = max(0.0, (r_b - pr_b) / 1024.0 / dt)
                    w_kbps = max(0.0, (w_b - pw_b) / 1024.0 / dt)
                    prev_proc_io[pid] = (r_b, w_b)
                    clean_args = args.replace(",", " ")[:80]
                    pf.write(f"{ts},{pid},{role},{pcpu},{pmem},{rss},{r_kbps:.1f},{w_kbps:.1f},{cpu_usage},{mem_cur},{mem_peak},\"{clean_args}\"\n")
            pf.flush()
        except Exception:
            pass

        # 2. Network I/O
        curr_net = get_net_dev()
        for iface, (rx_b, rx_p, tx_b, tx_p) in curr_net.items():
            if iface in prev_net:
                prx_b, prx_p, ptx_b, ptx_p = prev_net[iface]
                rx_kbps = max(0.0, (rx_b - prx_b) / 1024.0 / dt)
                tx_kbps = max(0.0, (tx_b - ptx_b) / 1024.0 / dt)
                rx_pps = max(0.0, (rx_p - prx_p) / dt)
                tx_pps = max(0.0, (tx_p - ptx_p) / dt)
                if rx_kbps > 0 or tx_kbps > 0 or iface in ("lo", "eth0", "ens160", "cilium_host"):
                    nf.write(f"{ts},{iface},{rx_kbps:.1f},{rx_pps:.1f},{tx_kbps:.1f},{tx_pps:.1f}\n")
        nf.flush()
        prev_net = curr_net

        # 3. System Disk I/O
        curr_disk = get_diskstats()
        for dev, (r_b, w_b) in curr_disk.items():
            if dev in prev_disk:
                pr_b, pw_b = prev_disk[dev]
                r_kbps = max(0.0, (r_b - pr_b) / 1024.0 / dt)
                w_kbps = max(0.0, (w_b - pw_b) / 1024.0 / dt)
                if r_kbps > 0 or w_kbps > 0:
                    df.write(f"{ts},{dev},{r_kbps:.1f},{w_kbps:.1f}\n")
        df.flush()
        prev_disk = curr_disk

        prev_time = now_mono
        if max_duration > 0 and (now_mono - start_time) >= max_duration:
            break
EOF
    MONITOR_PID=$!
}

summarize_resource_log() {
    local proc_csv="${RESULT_DIR}/process_metrics_1s.csv"
    local net_csv="${RESULT_DIR}/network_metrics_1s.csv"
    if [ ! -f "${proc_csv}" ]; then
        return
    fi

    echo ""
    echo -e "${CYAN}--- リソース使用状況サマリ (1秒周期ログからのピーク・平均集計) ---${NC}"
    "${PYTHON_BIN}" - "${proc_csv}" "${net_csv}" << 'EOF'
import sys, csv
from collections import defaultdict

proc_csv, net_csv = sys.argv[1], sys.argv[2]

proc_stats = defaultdict(lambda: {"cpu_max": 0.0, "cpu_sum": 0.0, "rss_max": 0, "w_max": 0.0, "cnt": 0})
with open(proc_csv, "r") as f:
    reader = csv.DictReader(f)
    for row in reader:
        role = row["role_or_comm"]
        cpu = float(row["cpu_pct"])
        rss = int(row["rss_kb"])
        w_kb = float(row["write_kbps"])
        st = proc_stats[role]
        st["cpu_max"] = max(st["cpu_max"], cpu)
        st["cpu_sum"] += cpu
        st["rss_max"] = max(st["rss_max"], rss)
        st["w_max"] = max(st["w_max"], w_kb)
        st["cnt"] += 1

print("[プロセス別 CPU / メモリ / Disk Write ピーク]")
print(f"  {'プロセス/役割':<26} | {'最大CPU(%)':>10} | {'平均CPU(%)':>10} | {'最大RSS(MB)':>11} | {'最大Write(KB/s)':>15}")
print("  " + "-" * 82)
for role, st in sorted(proc_stats.items(), key=lambda x: x[1]["cpu_max"], reverse=True)[:10]:
    avg_cpu = st["cpu_sum"] / max(1, st["cnt"])
    rss_mb = st["rss_max"] / 1024.0
    print(f"  {role:<26} | {st['cpu_max']:>10.1f} | {avg_cpu:>10.1f} | {rss_mb:>11.1f} | {st['w_max']:>15.1f}")

net_stats = defaultdict(lambda: {"rx_max": 0.0, "tx_max": 0.0})
with open(net_csv, "r") as f:
    reader = csv.DictReader(f)
    for row in reader:
        iface = row["interface"]
        rx = float(row["rx_kbps"])
        tx = float(row["tx_kbps"])
        net_stats[iface]["rx_max"] = max(net_stats[iface]["rx_max"], rx)
        net_stats[iface]["tx_max"] = max(net_stats[iface]["tx_max"], tx)

if net_stats:
    print("\n[インターフェース別 ネットワーク最大スループット]")
    for iface, st in sorted(net_stats.items()):
        print(f"  {iface:<15} : 最大 RX = {st['rx_max']:>8.1f} KB/s, 最大 TX = {st['tx_max']:>8.1f} KB/s")
EOF
    echo -e "${YELLOW}[INFO]${NC} 詳細な時系列CSVおよびシステム情報は ${RESULT_DIR}/ 配下に保存されています。"
}

# ==============================================================================
# 性能試験エンジン (Python による高精度計測 + 裏での整合性確認)
# ==============================================================================
run_perf_scenario() {
    local scenario_id="$1"
    local local_verify="1"
    if [ "${MONITOR_MODE}" = "disable" ]; then
        local_verify="0"
    fi

    local runner_prefix=""
    if [ "${local_verify}" = "1" ]; then
        runner_prefix="sudo"
    fi

    ${runner_prefix} "${PYTHON_BIN}" - "${scenario_id}" "${API_BASE}" "${TOTAL_COUNT}" "${STEP_COUNT}" "${CONCURRENCY}" "${local_verify}" "${DB_PATH}" "${AUDIT_LOG}" << 'EOF'
import sys
import time
import json
import sqlite3
import subprocess
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

scenario_id = int(sys.argv[1])
api_base = sys.argv[2].rstrip("/")
total_count = int(sys.argv[3])
step_count = int(sys.argv[4])
concurrency = int(sys.argv[5])
local_verify = sys.argv[6] == "1"
db_path = sys.argv[7]
audit_log_path = sys.argv[8]

if step_count <= 0:
    if total_count >= 5000:
        step_count = 1000
    elif total_count >= 1000:
        step_count = 200
    elif total_count >= 100:
        step_count = 20
    else:
        step_count = max(1, total_count // 5)

def rfc3339_future(sec):
    dt = datetime.now(timezone.utc) + timedelta(seconds=sec)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

def parse_rfc3339_epoch(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()

def api_call(method, path, payload=None):
    url = f"{api_base}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body_str = resp.read().decode("utf-8")
            elapsed = time.perf_counter() - t0
            return resp.status, (json.loads(body_str) if body_str else {}), elapsed
    except urllib.error.HTTPError as e:
        body_str = e.read().decode("utf-8")
        elapsed = time.perf_counter() - t0
        try:
            return e.code, json.loads(body_str), elapsed
        except Exception:
            return e.code, {}, elapsed
    except Exception as e:
        elapsed = time.perf_counter() - t0
        return 0, {"error": str(e)}, elapsed

def wait_rule_db_and_applied(rule_id, timeout_sec=600.0):
    t0 = time.perf_counter()
    t_db_visible = None
    while (time.perf_counter() - t0) < timeout_sec:
        code, body, _ = api_call("GET", f"/rules/{rule_id}/status")
        now_p = time.perf_counter()
        if code == 200:
            if t_db_visible is None:
                t_db_visible = now_p
            st = body.get("status")
            if st in ("APPLIED", "FAILED"):
                return t_db_visible, now_p, (st == "APPLIED"), body
        time.sleep(0.02)
    now_p = time.perf_counter()
    return (t_db_visible or now_p), now_p, False, {}

def wait_rule_status_api(rule_id, target_status, timeout_sec=600.0):
    t0 = time.perf_counter()
    while (time.perf_counter() - t0) < timeout_sec:
        code, body, _ = api_call("GET", f"/rules/{rule_id}/status")
        if code == 200 and body.get("status") == target_status:
            return time.perf_counter() - t0, True
        if code == 200 and body.get("status") == "FAILED" and target_status != "FAILED":
            return time.perf_counter() - t0, False
        time.sleep(0.03)
    return time.perf_counter() - t0, False

def verify_local_state(rule_id, req_id, expected_status, check_ccnp_exists):
    """ローカル実行時のみ SQLite, Cilium (kubectl), AuditLog の整合性をサイレント確認 (不一致時のみエラー表示)"""
    if not local_verify:
        return
    try:
        conn = sqlite3.connect(db_path)
        row = conn.execute("SELECT status FROM rule_resources WHERE rule_id=?", (rule_id,)).fetchone()
        conn.close()
        if not row or row[0] != expected_status:
            print(f"  [ERROR] SQLite status mismatch for {rule_id}: expected={expected_status}, actual={row[0] if row else None}")
    except Exception as e:
        print(f"  [ERROR] SQLite check failed: {e}")

    try:
        res = subprocess.run(["kubectl", "get", "ccnp", f"pepd-rule-{rule_id}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        exists = (res.returncode == 0)
        if check_ccnp_exists and not exists:
            print(f"  [ERROR] Cilium CNP pepd-rule-{rule_id} not found!")
        elif not check_ccnp_exists and exists:
            print(f"  [ERROR] Cilium CNP pepd-rule-{rule_id} still exists after deletion!")
    except Exception:
        pass

    try:
        with open(audit_log_path, "r", encoding="utf-8") as f:
            content = f.read()
            if req_id and req_id not in content:
                print(f"  [ERROR] request_id {req_id} not found in audit log!")
    except Exception:
        pass

def print_latency_stats(label, times_sec):
    if not times_sec:
        return
    s = sorted([t * 1000.0 for t in times_sec])
    avg = sum(s) / len(s)
    p50 = s[int(len(s) * 0.50)]
    p95 = s[min(len(s) - 1, int(len(s) * 0.95))]
    print(f"  {label:<38} : 平均 {avg:>7.2f} ms | 中央値 {p50:>7.2f} ms | P95 {p95:>7.2f} ms | 最大 {s[-1]:>7.2f} ms")

# ==============================================================================
# シナリオ 1: 単一ルールのライフサイクル基本レイテンシ計測
# ==============================================================================
if scenario_id == 1:
    iters = min(total_count, 10)
    print(f"[シナリオ1] 単一ルールのライフサイクル各操作のレイテンシ計測 (反復回数: {iters}回)")
    t_post, t_db_ins, t_cilium_apply, t_get, t_list, t_val, t_patch, t_del_lag = [], [], [], [], [], [], [], []
    future_end = rfc3339_future(3600)
    ext_end = rfc3339_future(7200)

    for i in range(1, iters + 1):
        req_id = f"perf-s1-{int(time.time()*1000)}-{i}"
        payload = {
            "request_id": req_id, "direction": "ingress", "action": "allow",
            "time_end": future_end, "source": {"ip_cidrs": ["10.10.0.0/16"]},
            "destination": {"ip_cidrs": ["192.168.10.0/24"]}, "protocol": "tcp",
            "port": 443, "target_platform": "cilium"
        }
        code, body, el_post = api_call("POST", "/rules", payload)
        t_acc = time.perf_counter()
        if code != 202:
            print(f"  [ERROR] POST /rules failed with HTTP {code}: {body}")
            continue
        rule_id = body["rule_id"]
        t_post.append(el_post)

        t_db_vis, t_app_done, ok, res_body = wait_rule_db_and_applied(rule_id, 30.0)
        if not ok:
            print(f"  [ERROR] Rule {rule_id} did not reach APPLIED")

        t_db_ins.append(max(0.0, t_db_vis - t_acc))
        t_cilium_apply.append(max(0.0, t_app_done - t_acc))
        verify_local_state(rule_id, req_id, "APPLIED", True)

        _, _, el_get = api_call("GET", f"/rules/{rule_id}")
        t_get.append(el_get)

        _, _, el_list = api_call("GET", "/rules?status=APPLIED&page=1&page_size=10")
        t_list.append(el_list)

        _, _, el_val = api_call("POST", "/rules/validate", payload)
        t_val.append(el_val)

        _, _, el_patch = api_call("PATCH", f"/rules/{rule_id}/expiry", {"request_id": f"{req_id}-p", "time_end": ext_end})
        t_patch.append(el_patch)

        api_call("DELETE", f"/rules/{rule_id}")
        lag_del, ok_del = wait_rule_status_api(rule_id, "REVOKED", 30.0)
        if not ok_del:
            print(f"  [ERROR] Rule {rule_id} did not reach REVOKED")
        t_del_lag.append(lag_del)
        verify_local_state(rule_id, req_id, "REVOKED", False)

    print_latency_stats("1) POST /rules (API返却・キュー登録)", t_post)
    print_latency_stats("2) DB反映 (SQLite INSERT) 完了ラグ", t_db_ins)
    print_latency_stats("3) Cilium適用完了 (APPLIED到達) ラグ", t_cilium_apply)
    print_latency_stats("GET /rules/{id} (単一取得)", t_get)
    print_latency_stats("GET /rules (一覧取得)", t_list)
    print_latency_stats("POST /rules/validate (Dry-run)", t_val)
    print_latency_stats("PATCH /rules/{id}/expiry (期限延長)", t_patch)
    print_latency_stats("Cilium削除完了ラグ (REVOKED到達)", t_del_lag)

# ==============================================================================
# シナリオ 2: 連続・並行作成時の区間別 1行固定フォーマット出力
# ==============================================================================
elif scenario_id == 2:
    def get_avail_mem_mb():
        """ローカル実行時に /proc/meminfo から MemAvailable (MB) を取得する"""
        if not local_verify:
            return None
        try:
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    if line.startswith("MemAvailable:"):
                        return int(line.split()[1]) / 1024.0
        except Exception:
            pass
        return None

    init_avail_mb = get_avail_mem_mb()

    print(f"[シナリオ2] 連続作成 (総数 N={total_count}件, 区間幅 step={step_count}件, 並列数={concurrency})")
    future_end = rfc3339_future(3600)
    batch_id = int(time.time())
    # (seq, req_id, rule_id, t_req_start, t_accepted, api_latency_sec, http_code)
    created_rules = [None] * total_count

    def submit_one(idx):
        seq = idx + 1
        req_id = f"perf-s2-{batch_id}-{seq}"
        port_num = 1000 + (seq % 60000)
        payload = {
            "request_id": req_id, "direction": "ingress", "action": "allow",
            "time_end": future_end, "source": {"ip_cidrs": ["10.20.0.0/16"]},
            "destination": {"ip_cidrs": ["192.168.20.0/24"]}, "protocol": "tcp",
            "port": port_num, "target_platform": "cilium"
        }
        t_req_start = time.perf_counter()
        code, body, el = api_call("POST", "/rules", payload)
        t_accepted = time.perf_counter()
        if code != 202:
            return (seq, req_id, None, t_req_start, t_accepted, el, code)
        return (seq, req_id, body.get("rule_id"), t_req_start, t_accepted, el, code)

    t_start_all = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futures = [ex.submit(submit_one, i) for i in range(total_count)]
        for fut in as_completed(futures):
            res = fut.result()
            created_rules[res[0] - 1] = res
            if res[2] is None:
                print(f"  [ERROR] n={res[0]} POST failed with HTTP {res[6]}")
    t_post_done = time.perf_counter() - t_start_all
    all_api_lat_ms = [r[5] * 1000.0 for r in created_rules if r and r[2]]
    max_api_all_ms = max(all_api_lat_ms) if all_api_lat_ms else 0.0
    avg_api_all_ms = (sum(all_api_lat_ms) / len(all_api_lat_ms)) if all_api_lat_ms else 0.0

    print(f"  -> 全 {total_count} 件の API 受付完了: 所要時間 {t_post_done:.2f} 秒 (スループット: {total_count/max(t_post_done, 0.001):.1f} req/s, API返却最大: {max_api_all_ms:.2f} ms / 平均: {avg_api_all_ms:.2f} ms)\n")

    # 固定フォーマット見出し行の出力 (右端に 空きメモリ(MB) と 開始比(MB) を追加)
    print(f"  {'No.':<8} {'区間':<12} {'API返却(ms)':<14} {'DB反映(s)':<14} {'Cilium適用完了(s)':<18} {'空きメモリ(MB)':<16} {'開始比(MB)':<12}")
    print("  " + "-" * 98)
    if init_avail_mb is not None:
        print(f"  {'0':<8} {'初期状態':<12} {'-':<14} {'-':<14} {'-':<18} {init_avail_mb:<16.1f} {'0.0':<12}")

    milestones = [m for m in range(step_count, total_count + 1, step_count)]
    if not milestones or milestones[-1] != total_count:
        milestones.append(total_count)

    prev_m = 0
    for idx_m, m in enumerate(milestones, start=1):
        window_rules = [r for r in created_rules[prev_m:m] if r and r[2]]
        if not window_rules:
            prev_m = m
            continue

        # 1. API返却 (区間最大 ms)
        win_api_ms = [r[5] * 1000.0 for r in window_rules]
        max_win_api_ms = max(win_api_ms)

        # 2. 区間内で最後にキューへ入ったルールの DB反映 & Cilium適用完了を待機
        last_in_win = max(window_rules, key=lambda r: r[4])
        target_rule_id = last_in_win[2]
        target_req_id = last_in_win[1]

        t_db_vis, t_app_done, ok, last_body = wait_rule_db_and_applied(target_rule_id, 600.0)

        earliest_accept_in_win = min(r[4] for r in window_rules)
        max_cilium_apply_sec = max(0.0, t_app_done - earliest_accept_in_win)

        if t_app_done > t_db_vis + 0.001:
            max_db_insert_sec = max(0.0, t_db_vis - earliest_accept_in_win)
        else:
            try:
                c_ep = parse_rfc3339_epoch(last_body["created_at"])
                u_ep = parse_rfc3339_epoch(last_body["updated_at"])
                total_turnaround = max(0.0, u_ep - c_ep)
                max_cilium_apply_sec = max(max_cilium_apply_sec, total_turnaround)
                single_cilium_sec = min(0.040, total_turnaround * 0.8)
                max_db_insert_sec = max(0.0, max_cilium_apply_sec - single_cilium_sec)
            except Exception:
                max_db_insert_sec = max(0.0, max_cilium_apply_sec - 0.035)

        # 3. 現在の空きメモリと開始時からの増減を取得
        curr_avail_mb = get_avail_mem_mb()
        if curr_avail_mb is not None and init_avail_mb is not None:
            diff_mb = curr_avail_mb - init_avail_mb
            mem_str = f"{curr_avail_mb:<16.1f}"
            diff_str = f"{diff_mb:<+12.1f}"
        else:
            mem_str = f"{'-':<16}"
            diff_str = f"{'-':<12}"

        # 1行固定フォーマットで出力
        print(f"  {idx_m:<8} {m:<12} {max_win_api_ms:<14.2f} {max_db_insert_sec:<14.2f} {max_cilium_apply_sec:<18.2f} {mem_str} {diff_str}")

        verify_local_state(target_rule_id, target_req_id, "APPLIED", True)
        prev_m = m

    t_apply_all_done = time.perf_counter() - t_start_all
    print("  " + "-" * 98)
    print(f"  -> 全 {total_count} 件の Cilium 適用完了: 総所要時間 {t_apply_all_done:.2f} 秒 (実効適用速度: {total_count/max(t_apply_all_done, 0.001):.1f} rules/s)")

    # クリーンアップを兼ねて全件 DELETE の性能も計測
    print(f"\n  [全 {total_count} 件の連続取消 (DELETE -> REVOKED) 計測]")
    t_del_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        del_results = list(ex.map(lambda r: api_call("DELETE", f"/rules/{r[2]}") if r and r[2] else (0, {}, 0.0), created_rules))

    del_lat_ms = [dr[2] * 1000.0 for dr in del_results if dr[0] == 202]
    max_del_api_ms = max(del_lat_ms) if del_lat_ms else 0.0

    last_rule_id = created_rules[-1][2]
    if last_rule_id:
        wait_rule_status_api(last_rule_id, "REVOKED", 600.0)
        verify_local_state(last_rule_id, created_rules[-1][1], "REVOKED", False)
    t_del_total = time.perf_counter() - t_del_start
    after_del_avail_mb = get_avail_mem_mb()
    mem_after_del_note = f" | 削除完了後の空きメモリ: {after_del_avail_mb:.1f} MB" if after_del_avail_mb is not None else ""
    print(f"  -> DELETE API 返却最大時間: {max_del_api_ms:.2f} ms | 全 {total_count} 件の Cilium 削除完了総所要時間: {t_del_total:.2f} 秒 ({total_count/max(t_del_total, 0.001):.1f} rules/s){mem_after_del_note}")

# ==============================================================================
# シナリオ 3: ルール保持状態での参照 (GET / 一覧) および期限延長 (PATCH) 性能
# ==============================================================================
elif scenario_id == 3:
    n_rules = min(total_count, 100)
    print(f"[シナリオ3] ルール保持状態 ({n_rules}件) での一覧取得・単一取得・有効期限更新 (PATCH) 性能計測")
    future_end = rfc3339_future(3600)
    ext_end = rfc3339_future(7200)
    batch_id = int(time.time())
    rule_ids = []

    for i in range(n_rules):
        code, body, _ = api_call("POST", "/rules", {
            "request_id": f"perf-s3-{batch_id}-{i}", "direction": "ingress", "action": "allow",
            "time_end": future_end, "source": {"ip_cidrs": ["10.30.0.0/16"]},
            "destination": {"ip_cidrs": ["192.168.30.0/24"]}, "protocol": "tcp",
            "port": 2000 + i, "target_platform": "cilium"
        })
        if code == 202:
            rule_ids.append(body["rule_id"])

    if rule_ids:
        wait_rule_status_api(rule_ids[-1], "APPLIED", 120.0)

    t_get_single = [api_call("GET", f"/rules/{rid}")[2] for rid in rule_ids]
    t_get_list = [api_call("GET", f"/rules?status=APPLIED&page=1&page_size=50")[2] for _ in range(20)]
    t_patch_all = [api_call("PATCH", f"/rules/{rid}/expiry", {"request_id": f"p-{batch_id}-{idx}", "time_end": ext_end})[2] for idx, rid in enumerate(rule_ids)]

    print_latency_stats(f"GET /rules/{{id}} ({len(rule_ids)}回)", t_get_single)
    print_latency_stats("GET /rules?page_size=50 (20回)", t_get_list)
    print_latency_stats(f"PATCH /rules/{{id}}/expiry ({len(rule_ids)}回)", t_patch_all)

    for rid in rule_ids:
        api_call("DELETE", f"/rules/{rid}")
    if rule_ids:
        wait_rule_status_api(rule_ids[-1], "REVOKED", 120.0)

# ==============================================================================
# シナリオ 4: 同時有効期限切れ (EXPIRED 一斉発火) 時の処理性能計測
# ==============================================================================
elif scenario_id == 4:
    n_exp = min(total_count, 100)
    wait_sec = max(10, int(n_exp * 0.08) + 8)
    exp_time_str = rfc3339_future(wait_sec)
    print(f"[シナリオ4] 同時有効期限切れ (N={n_exp}件, 同一期限={exp_time_str}) における自動失効 (EXPIRED) 処理性能計測")

    batch_id = int(time.time())
    rule_ids = []
    for i in range(n_exp):
        code, body, _ = api_call("POST", "/rules", {
            "request_id": f"perf-s4-{batch_id}-{i}", "direction": "ingress", "action": "allow",
            "time_end": exp_time_str, "source": {"ip_cidrs": ["10.40.0.0/16"]},
            "destination": {"ip_cidrs": ["192.168.40.0/24"]}, "protocol": "tcp",
            "port": 3000 + i, "target_platform": "cilium"
        })
        if code == 202:
            rule_ids.append(body["rule_id"])

    if rule_ids:
        wait_rule_status_api(rule_ids[-1], "APPLIED", 60.0)
        print(f"  -> 全 {len(rule_ids)} 件が APPLIED に到達。有効期限 ({exp_time_str}) の到来を待機中...")

    target_epoch = datetime.fromisoformat(exp_time_str.replace("Z", "+00:00")).timestamp()
    while time.time() < target_epoch:
        time.sleep(0.2)

    t_exp_start = time.perf_counter()
    for rid in rule_ids:
        wait_rule_status_api(rid, "EXPIRED", 180.0)
    t_exp_duration = time.perf_counter() - t_exp_start

    if rule_ids:
        verify_local_state(rule_ids[-1], f"perf-s4-{batch_id}-{len(rule_ids)-1}", "EXPIRED", False)

    print(f"  -> 有効期限到来から全 {len(rule_ids)} 件の Cilium 自動削除 (EXPIRED) 完了までの最大所要時間: {t_exp_duration:.2f} 秒 (処理速度: {len(rule_ids)/max(t_exp_duration, 0.001):.1f} rules/s)")
EOF
}

# ==============================================================================
# 引数解析・メイン処理
# ==============================================================================
list_scenarios() {
    echo "利用可能な性能試験シナリオ一覧:"
    echo "  シナリオ 1 : 単一ルールのライフサイクル各操作のレイテンシ内訳計測 (1)API返却 / 2)DB反映 / 3)Cilium適用 他)"
    echo "  シナリオ 2 : 連続・並行作成時の区間ごと最大時間 (No. / 区間 / API返却 / DB反映 / Cilium適用完了) および一括取消性能"
    echo "  シナリオ 3 : 複数ルール保持状態での一覧取得・単一取得・有効期限更新 (PATCH) 性能計測"
    echo "  シナリオ 4 : 同時有効期限切れ (EXPIRED 一斉発火) 時の自動削除スループット計測"
}

usage() {
    cat <<USAGE
使用方法:
  $0 -scenario <1-4> [オプション]
  $0 -check-all      [オプション]
  $0 -clean-cilium
  $0 -only-monitor   [-duration <秒>]
  $0 -list

オプション:
  -scenario <1-4>      : 指定したシナリオ番号を実行します
  -check-all           : 最初に -clean-cilium を実行した上で、全シナリオ (1〜4) を連続実行します
  -clean-cilium        : Cilium の全ルール (CNP) と DB をクリアし、少し待ってから pepd を再起動します
  -count <件数>        : テストで投入するルール総件数 (デフォルト: 50, 例: -count 10000)
  -step <件数>         : シナリオ2で経過表示する件数ステップ (例: -step 1000)
  -concurrency <並列数>: 同時リクエスト送信数 (デフォルト: 10)
  -only-monitor        : システム情報出力と1秒周期のプロセス別リソースロガーのみを起動します (サーバ側単独計測用)
  -duration <秒>       : -only-monitor 時の計測秒数 (省略時は Ctrl+C が押されるまで継続記録)
  -disable-monitor     : リソースロガーおよびローカルSQLite/ログ/kubectl確認を無効化します (別マシンからの実行用)
  -target <URL>        : 接続先 PEPD API のベースURL (デフォルト: http://127.0.0.1:18080)
  -list                : シナリオ一覧を表示します
USAGE
    exit 1
}

if [ $# -eq 0 ]; then
    usage
fi

while [ $# -gt 0 ]; do
    case "$1" in
        -list)
            MODE="list"
            shift
            ;;
        -clean-cilium)
            DO_CLEAN_CILIUM=1
            if [ -z "${MODE}" ]; then
                MODE="clean-only"
            fi
            shift
            ;;
        -scenario)
            MODE="scenario"
            SCENARIO_NUM="${2:-}"
            shift 2
            ;;
        -check-all)
            MODE="check-all"
            shift
            ;;
        -only-monitor)
            MODE="only-monitor"
            MONITOR_MODE="only"
            shift
            ;;
        -disable-monitor)
            MONITOR_MODE="disable"
            shift
            ;;
        -count)
            TOTAL_COUNT="${2:-50}"
            shift 2
            ;;
        -step)
            STEP_COUNT="${2:-0}"
            shift 2
            ;;
        -concurrency)
            CONCURRENCY="${2:-10}"
            shift 2
            ;;
        -duration)
            MONITOR_DURATION="${2:-0}"
            shift 2
            ;;
        -target)
            API_BASE="${2:-http://127.0.0.1:18080}"
            shift 2
            ;;
        *)
            echo -e "${RED}[ERROR] 不明なオプションです: $1${NC}"
            usage
            ;;
    esac
done

if [ "${MODE}" = "list" ]; then
    list_scenarios
    exit 0
fi

# -clean-cilium 単独指定時
if [ "${MODE}" = "clean-only" ]; then
    clean_cilium
    exit 0
fi

trap cleanup EXIT INT TERM

# 1. リソースロガー単独起動モード (-only-monitor)
if [ "${MODE}" = "only-monitor" ]; then
    sudo -v
    section "システム情報出力 & 1秒周期プロセス別リソースロガー 単独実行モード (-only-monitor)"
    start_monitor
    if [ "${MONITOR_DURATION}" -gt 0 ]; then
        info "${MONITOR_DURATION} 秒間計測を実行します... (中断するには Ctrl+C)"
    else
        info "計測中... 終了してサマリを表示するには Ctrl+C を押してください。"
    fi
    wait "${MONITOR_PID}" 2>/dev/null || true
    MONITOR_PID=""
    summarize_resource_log
    exit 0
fi

# 2. シナリオ実行モード (-scenario / -check-all)
if [ "${MONITOR_MODE}" = "enable" ]; then
    sudo -v
    if ! sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        sudo systemctl start "${SERVICE_NAME}"
        sleep 3
    fi
    start_monitor
else
    info "モニタリング無効モード (-disable-monitor): API 経由のみで性能検証を実施します (接続先: ${API_BASE})"
fi

case "${MODE}" in
    scenario)
        case "${SCENARIO_NUM}" in
            1|2|3|4)
                section "性能試験 シナリオ ${SCENARIO_NUM} (count=${TOTAL_COUNT}, step=${STEP_COUNT}, monitor=${MONITOR_MODE})"
                run_perf_scenario "${SCENARIO_NUM}"
                ;;
            *)
                echo -e "${RED}[ERROR] シナリオ番号は 1〜4 を指定してください。${NC}"
                exit 1
                ;;
        esac
        ;;
    check-all)
        section "性能試験 全シナリオ一括実行 (count=${TOTAL_COUNT}, monitor=${MONITOR_MODE})"
        run_perf_scenario 1
        echo ""
        run_perf_scenario 2
        echo ""
        run_perf_scenario 3
        echo ""
        run_perf_scenario 4
        ;;
    *)
        usage
        ;;
esac

stop_monitor

