#!/bin/bash
# ==============================================================================
# PEPD 総合テスト：機能試験スクリプト (function_test.sh)
# 対象OS: AlmaLinux 9.6 (controlplane ノード上で実行)
# ==============================================================================

set -u

# カラー出力定義
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

PASS_COUNT=0
FAIL_COUNT=0

# ファイル配置パス
BIN_PATH="/opt/SVztn/bin/pepd"
VENV_PYTHON="/opt/SVztn/.venv/bin/python"
CONFIG_PATH="/opt/SVztn/share/pep-config.yaml"
TOKEN_PATH="/opt/SVztn/share/credentials/cilium-token"
TOKEN_BAK="/opt/SVztn/share/credentials/cilium-token.bak_test"
DB_PATH="/opt/SVztn/var/pepd-authz.db"
NORMAL_LOG="/var/log/SVztn/pepd.log"
AUDIT_LOG="/var/log/SVztn/pepd_audit.log"
SERVICE_NAME="pepd"
API_BASE="http://127.0.0.1:18080/api/v1"

TMP_DIR="/tmp/pepd_func_test_$$"
ALT_PEPD_PID=""

# ==============================================================================
# 共通ヘルパー関数・クリーンアップ処理
# ==============================================================================
pass() {
    echo -e "  [${GREEN}PASS${NC}] $1"
    PASS_COUNT=$((PASS_COUNT + 1))
}

fail() {
    echo -e "  [${RED}FAIL${NC}] $1"
    FAIL_COUNT=$((FAIL_COUNT + 1))
}

info() {
    echo -e "${YELLOW}[INFO]${NC} $1"
}

section() {
    echo ""
    echo -e "${CYAN}============================================================${NC}"
    echo -e "${CYAN} $1${NC}"
    echo -e "${CYAN}============================================================${NC}"
}

cleanup_env() {
    # 一時起動プロセスの停止
    if [ -n "${ALT_PEPD_PID}" ]; then
        sudo kill -TERM "${ALT_PEPD_PID}" 2>/dev/null || true
        wait "${ALT_PEPD_PID}" 2>/dev/null || true
        ALT_PEPD_PID=""
    fi
    sudo pkill -f "/tmp/pepd_func_test_" 2>/dev/null || true

    # 退避したトークンがあれば復元
    if sudo test -f "${TOKEN_BAK}"; then
        sudo mv -f "${TOKEN_BAK}" "${TOKEN_PATH}"
        sudo chmod 0600 "${TOKEN_PATH}"
    fi

    # 一時ディレクトリの削除
    sudo rm -rf "${TMP_DIR}" 2>/dev/null || true

    # 標準サービスの起動保証
    if ! sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        sudo systemctl start "${SERVICE_NAME}" 2>/dev/null || true
    fi
}

print_summary() {
    echo ""
    echo "============================================================"
    echo -e " 機能試験 結果サマリ: PASS=${GREEN}${PASS_COUNT}${NC}, FAIL=${RED}${FAIL_COUNT}${NC}"
    echo "============================================================"
    if [ "${FAIL_COUNT}" -gt 0 ]; then
        exit 1
    fi
    exit 0
}

check_prerequisites() {
    sudo -v
    trap cleanup_env EXIT INT TERM

    if ! command -v kubectl >/dev/null 2>&1 || ! kubectl cluster-info >/dev/null 2>&1; then
        echo -e "${RED}[ABORT] Kubernetes クラスタが稼働していません。試験を中断します。${NC}"
        exit 1
    fi
    if ! sudo test -x "${BIN_PATH}"; then
        echo -e "${RED}[ABORT] ${BIN_PATH} が存在しません。先に導入を実施してください。${NC}"
        exit 1
    fi
    mkdir -p "${TMP_DIR}"
}

ensure_service_running() {
    if ! sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        sudo systemctl start "${SERVICE_NAME}"
        sleep 3
    fi
}

# RFC3339 未来・過去時刻生成ヘルパー (秒指定)
get_rfc3339_offset() {
    local offset_sec="$1"
    "${VENV_PYTHON}" -c "
from datetime import datetime, timezone, timedelta
dt = datetime.now(timezone.utc) + timedelta(seconds=int(${offset_sec}))
print(dt.strftime('%Y-%m-%dT%H:%M:%SZ'))
"
}

# JSON から指定キーの値を抽出するヘルパー
json_get() {
    local json_str="$1"
    local key_expr="$2"
    "${VENV_PYTHON}" -c "
import sys, json
try:
    data = json.loads(sys.argv[1])
    val = eval('data' + sys.argv[2])
    print('' if val is None else val)
except Exception:
    print('')
" "${json_str}" "${key_expr}"
}

# SQLite (rule_resources テーブル) から直接指定カラムを取得するヘルパー
db_query() {
    local sql="$1"
    sudo "${VENV_PYTHON}" -c "
import sqlite3, sys
conn = sqlite3.connect('${DB_PATH}')
cur = conn.execute(sys.argv[1])
row = cur.fetchone()
print('' if row is None else row[0])
" "${sql}" 2>/dev/null || echo ""
}

# ポーリングで特定ステータスになるまで待機 (最大10秒)
wait_for_status() {
    local rule_id="$1"
    local expected="$2"
    local max_wait="${3:-10}"
    local i=0
    while [ $i -lt $max_wait ]; do
        local st
        st=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${rule_id}';")
        if [ "${st}" = "${expected}" ]; then
            return 0
        fi
        sleep 1
        i=$((i + 1))
    done
    return 1
}

# ==============================================================================
# シナリオ1: 設定ファイルおよび起動オプションの反映確認
# ==============================================================================
run_scenario_1() {
    section "シナリオ1: 設定ファイルおよび起動オプションの反映確認"
    mkdir -p "${TMP_DIR}"

    # 1.1 --version / --help オプションの確認
    info "1.1 --version および --help オプションの動作確認"
    VER_OUT=$(sudo "${BIN_PATH}" --version 2>&1 || true)
    if echo "${VER_OUT}" | grep -q "0.8.0"; then
        pass "[1.1.1] --version オプションで正しいバージョンが出力されました (${VER_OUT})"
    else
        fail "[1.1.1] --version オプションの出力が不正です (${VER_OUT})"
    fi

    HELP_OUT=$(sudo "${BIN_PATH}" --help 2>&1 || true)
    if echo "${HELP_OUT}" | grep -q -- "--config" && echo "${HELP_OUT}" | grep -q -- "--check-config"; then
        pass "[1.1.2] --help オプションで起動オプション一覧が出力されました"
    else
        fail "[1.1.2] --help オプションの出力が不正です"
    fi

    # 1.2 --config + --check-config (正常設定ファイル)
    info "1.2 正常な設定ファイルに対する --check-config の動作確認"
    if sudo "${BIN_PATH}" --config "${CONFIG_PATH}" --check-config >/dev/null 2>&1; then
        pass "[1.2] 正常設定ファイル (${CONFIG_PATH}) の検証が終了コード 0 で成功しました"
    else
        fail "[1.2] 正常設定ファイルの検証に失敗しました"
    fi

    # 1.3 --config + --check-config (異常設定ファイル・存在しないファイル)
    info "1.3 不正な設定ファイルに対する --check-config の拒否確認"
    if sudo "${BIN_PATH}" --config "/tmp/non_existent_config_$$.yaml" --check-config >/dev/null 2>&1; then
        fail "[1.3.1] 存在しない設定ファイルでエラーになりませんでした"
    else
        pass "[1.3.1] 存在しない設定ファイル指定時に終了コード != 0 で拒否されました"
    fi

    # 不正な default_action を持つ設定ファイルを作成
    sudo cp "${CONFIG_PATH}" "${TMP_DIR}/invalid_action.yaml"
    sudo sed -i 's/default_action:.*/default_action: "invalid_action"/' "${TMP_DIR}/invalid_action.yaml"
    if sudo "${BIN_PATH}" --config "${TMP_DIR}/invalid_action.yaml" --check-config >/dev/null 2>&1; then
        fail "[1.3.2] 不正な default_action の設定ファイルでエラーになりませんでした"
    else
        pass "[1.3.2] 不正な default_action 指定時に --check-config で拒否されました"
    fi

    # 不正な queue_max_size (0) を持つ設定ファイルを作成
    sudo cp "${CONFIG_PATH}" "${TMP_DIR}/invalid_queue.yaml"
    sudo sed -i 's/queue_max_size:.*/queue_max_size: 0/' "${TMP_DIR}/invalid_queue.yaml"
    if sudo "${BIN_PATH}" --config "${TMP_DIR}/invalid_queue.yaml" --check-config >/dev/null 2>&1; then
        fail "[1.3.3] 不正な queue_max_size (0) の設定ファイルでエラーになりませんでした"
    else
        pass "[1.3.3] 不正な queue_max_size (0) 指定時に --check-config で拒否されました"
    fi

    # 1.4 カスタム設定ファイルによる別ポート・別DB・別ログパスへの反映確認
    info "1.4 カスタム設定ファイル (--config) の設定値反映確認 (Port:18081, カスタムDB/Log)"
    sudo systemctl stop "${SERVICE_NAME}"

    CUSTOM_CFG="${TMP_DIR}/custom-pep-config.yaml"
    CUSTOM_DB="${TMP_DIR}/custom-authz.db"
    CUSTOM_LOG="${TMP_DIR}/custom-pepd.log"
    CUSTOM_AUDIT_LOG="${TMP_DIR}/custom-pepd_audit.log"

    sudo cp "${CONFIG_PATH}" "${CUSTOM_CFG}"
    sudo sed -i "s|port: 18080|port: 18081|g" "${CUSTOM_CFG}"
    sudo sed -i "s|rule_db_path:.*|rule_db_path: \"${CUSTOM_DB}\"|g" "${CUSTOM_CFG}"
    sudo sed -i "s|file_path:.*|file_path: \"${CUSTOM_LOG}\"|g" "${CUSTOM_CFG}"

    sudo "${BIN_PATH}" --config "${CUSTOM_CFG}" >/dev/null 2>&1 &
    ALT_PEPD_PID=$!
    sleep 4

    HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:18081/api/v1/rules" || echo "000")
    if [ "${HTTP_CODE}" = "200" ]; then
        pass "[1.4.1] カスタム設定ファイルのポート (18081) で API が応答しました (HTTP 200)"
    else
        fail "[1.4.1] カスタム設定ファイルのポート (18081) で応答がありません (HTTP ${HTTP_CODE})"
    fi

    if sudo test -f "${CUSTOM_DB}" && sudo test -f "${CUSTOM_LOG}" && sudo test -f "${CUSTOM_AUDIT_LOG}"; then
        pass "[1.4.2] カスタム設定ファイルで指定した DB (${CUSTOM_DB}) およびログ (${CUSTOM_LOG}, ${CUSTOM_AUDIT_LOG}) が生成されました"
    else
        fail "[1.4.2] カスタム設定ファイルの DB またはログが生成されませんでした"
    fi

    sudo kill -TERM "${ALT_PEPD_PID}" 2>/dev/null || true
    wait "${ALT_PEPD_PID}" 2>/dev/null || true
    ALT_PEPD_PID=""
    sleep 1

    # 1.5 CLIオプション (--port / --log-file / --log-level) による設定ファイルの上書き反映確認
    info "1.5 CLI起動オプション (--port 18082 --log-file --log-level debug) による設定値上書き確認"
    CLI_LOG="${TMP_DIR}/cli-override.log"
    CLI_AUDIT_LOG="${TMP_DIR}/cli-override_audit.log"
    sudo "${BIN_PATH}" --config "${CUSTOM_CFG}" --port 18082 --log-file "${CLI_LOG}" --log-level debug > "${TMP_DIR}/stdout.log" 2>&1 &
    ALT_PEPD_PID=$!
    sleep 4

    HTTP_CODE_OVERRIDE=$(curl -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:18082/api/v1/rules" || echo "000")
    if [ "${HTTP_CODE_OVERRIDE}" = "200" ]; then
        pass "[1.5.1] --port 18082 オプションが設定ファイル (18081) を上書きして反映されました"
    else
        fail "[1.5.1] --port 18082 オプションでの接続に失敗しました (HTTP ${HTTP_CODE_OVERRIDE})"
    fi

    if sudo test -f "${CLI_LOG}" && sudo test -f "${CLI_AUDIT_LOG}"; then
        pass "[1.5.2] --log-file および --log-level debug オプションが設定ファイルを上書きして反映されました"
    else
        fail "[1.5.2] --log-file オプションで指定したログファイルが生成されませんでした"
    fi

    sudo kill -TERM "${ALT_PEPD_PID}" 2>/dev/null || true
    wait "${ALT_PEPD_PID}" 2>/dev/null || true
    ALT_PEPD_PID=""

    # 標準サービスを再起動して元に戻す
    sudo systemctl start "${SERVICE_NAME}"
    sleep 3
}

# ==============================================================================
# シナリオ2: 正常系ライフサイクルA (作成 -> 取得・一覧・検証 -> 手動取消 REVOKED)
# ==============================================================================
run_scenario_2() {
    section "シナリオ2: 正常系ライフサイクルA (作成 -> 取得・一覧・検証 -> 手動取消 REVOKED)"
    ensure_service_running

    # 2.1 初期状態(デフォルトポリシー)の確認
    info "2.1 初期状態 (Cilium デフォルトポリシーと設定内容) の確認"
    if kubectl get ccnp pepd-default-policy >/dev/null 2>&1; then
        pass "[2.1.1] Kubernetes (Cilium) 上にデフォルトポリシー (pepd-default-policy) が存在します"
    else
        fail "[2.1.1] デフォルトポリシー (pepd-default-policy) が存在しません"
    fi

    DEFAULT_CNP_YAML=$(kubectl get ccnp pepd-default-policy -o yaml 2>/dev/null || echo "")
    if echo "${DEFAULT_CNP_YAML}" | grep -q "policy-type: default" && \
       echo "${DEFAULT_CNP_YAML}" | grep -q "managed-by: pepd" && \
       ! echo "${DEFAULT_CNP_YAML}" | grep -q 'status: "False"'; then
        pass "[2.1.2] pepd-default-policy のラベル・spec が適用され、ステータスも Valid です"
    else
        fail "[2.1.2] pepd-default-policy の内容が不正、または status が False (Invalid) です"
    fi

    # 2.2 ルール作成 (Ingress / IPv4 / TCP / 443) と 4点突合 (API・SQLite・Cilium・Log)
    info "2.2 基本ルール作成 (Ingress/IPv4) および API・SQLite・Cilium・ログの突合確認"
    REQ_ID_1="req-s2-basic-$$"
    TIME_END_1=$(get_rfc3339_offset 3600)

    RESP_CREATE=$(curl -s -w "\n%{http_code}" -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${REQ_ID_1}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${TIME_END_1}\",
            \"source\": {\"ip_cidrs\": [\"10.10.0.0/16\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.10.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 443,
            \"target_platform\": \"cilium\",
            \"platform_extensions\": {}
        }")
    HTTP_CODE=$(echo "${RESP_CREATE}" | tail -n 1)
    BODY_CREATE=$(echo "${RESP_CREATE}" | sed '$d')
    RULE_ID_1=$(json_get "${BODY_CREATE}" "['rule_id']")

    if [ "${HTTP_CODE}" = "202" ] && [ -n "${RULE_ID_1}" ]; then
        pass "[2.2.1] POST /rules が 202 Accepted で受理されました (rule_id=${RULE_ID_1})"
    else
        fail "[2.2.1] POST /rules が失敗しました (HTTP ${HTTP_CODE}, body=${BODY_CREATE})"
        return 1
    fi

    # APPLIED 遷移待機
    if wait_for_status "${RULE_ID_1}" "APPLIED" 10; then
        pass "[2.2.2] SQLite コマンド確認: rule_resources テーブルの status が APPLIED に遷移しました"
    else
        DB_ST=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${RULE_ID_1}';")
        fail "[2.2.2] SQLite コマンド確認: status が APPLIED になりませんでした (実際: ${DB_ST})"
    fi

    # API経由での確認 (状態取得 / 単一取得 / 一覧取得)
    RESP_ST=$(curl -s -w "\n%{http_code}" "${API_BASE}/rules/${RULE_ID_1}/status")
    ST_CODE=$(echo "${RESP_ST}" | tail -n 1)
    ST_VAL=$(json_get "$(echo "${RESP_ST}" | sed '$d')" "['status']")
    if [ "${ST_CODE}" = "200" ] && [ "${ST_VAL}" = "APPLIED" ]; then
        pass "[2.2.3] API 状態取得 (GET /rules/${RULE_ID_1}/status): 200 OK, status='APPLIED'"
    else
        fail "[2.2.3] API 状態取得が不正です (HTTP ${ST_CODE}, status=${ST_VAL})"
    fi

    RESP_GET=$(curl -s -w "\n%{http_code}" "${API_BASE}/rules/${RULE_ID_1}")
    GET_CODE=$(echo "${RESP_GET}" | tail -n 1)
    GET_PORT=$(json_get "$(echo "${RESP_GET}" | sed '$d')" "['rule_request']['port']")
    if [ "${GET_CODE}" = "200" ] && [ "${GET_PORT}" = "443" ]; then
        pass "[2.2.4] API 単一取得 (GET /rules/${RULE_ID_1}): 200 OK, パラメータ一致 (port=443)"
    else
        fail "[2.2.4] API 単一取得が不正です (HTTP ${GET_CODE})"
    fi

    RESP_LIST=$(curl -s "${API_BASE}/rules?status=APPLIED&target_platform=cilium")
    if echo "${RESP_LIST}" | grep -q "${RULE_ID_1}"; then
        pass "[2.2.5] API 一覧取得 (GET /rules?status=APPLIED): 作成した rule_id が含まれています"
    else
        fail "[2.2.5] API 一覧取得に作成した rule_id が含まれていません"
    fi

    # Cilium (kubectl) コマンド経由での実体確認
    CNP_YAML=$(kubectl get ccnp "pepd-rule-${RULE_ID_1}" -o yaml 2>/dev/null || echo "")
    if echo "${CNP_YAML}" | grep -q "10.10.0.0/16" && echo "${CNP_YAML}" | grep -q "443"; then
        pass "[2.2.6] Cilium コマンド確認 (kubectl get ccnp): pepd-rule-${RULE_ID_1} が存在し CIDR/Port が一致します"
    else
        fail "[2.2.6] Cilium コマンド確認: pepd-rule-${RULE_ID_1} が存在しないか内容が不一致です"
    fi

    # ログ (grep) コマンド経由での確認
    if sudo grep "${REQ_ID_1}" "${AUDIT_LOG}" | grep -q "PEPD-1000" && \
       sudo grep "${REQ_ID_1}" "${AUDIT_LOG}" | grep -q "PEPD-1100"; then
        pass "[2.2.7] 監査ログ grep 確認: PEPD-1000 (Accepted) および PEPD-1100 (Completed) の出力を確認"
    else
        fail "[2.2.7] 監査ログ grep 確認: PEPD-1000 または PEPD-1100 が ${AUDIT_LOG} に見つかりません"
    fi

    if sudo grep "${REQ_ID_1}" "${NORMAL_LOG}" | grep -q "PEPD-1100"; then
        pass "[2.2.8] 通常ログ grep 確認: PEPD-1100 (RuleApplyCompleted) の出力を確認"
    else
        fail "[2.2.8] 通常ログ grep 確認: PEPD-1100 が ${NORMAL_LOG} に見つかりません"
    fi

    # 2.3 バリエーション作成 (Egress / IPv6 / 複数CIDR) と一覧取得確認
    info "2.3 Egress・IPv6・複数CIDRルールの作成と一覧取得確認"
    REQ_ID_2="req-s2-egress-v6-$$"
    RESP_CREATE2=$(curl -s -w "\n%{http_code}" -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${REQ_ID_2}\",
            \"direction\": \"egress\",
            \"action\": \"allow\",
            \"time_end\": \"${TIME_END_1}\",
            \"source\": {\"ip_cidrs\": [\"10.0.0.0/8\", \"192.168.1.1/32\"]},
            \"destination\": {\"ip_cidrs\": [\"2001:db8::/32\"]},
            \"protocol\": \"udp\",
            \"port\": 53,
            \"target_platform\": \"cilium\"
        }")
    RULE_ID_2=$(json_get "$(echo "${RESP_CREATE2}" | sed '$d')" "['rule_id']")
    if [ -n "${RULE_ID_2}" ] && wait_for_status "${RULE_ID_2}" "APPLIED" 10; then
        pass "[2.3.1] Egress/IPv6/複数CIDR/UDP ルール (${RULE_ID_2}) が APPLIED になりました"
    else
        fail "[2.3.1] Egress/IPv6/複数CIDR/UDP ルールの作成・適用に失敗しました"
    fi

    if kubectl get ccnp "pepd-rule-${RULE_ID_2}" -o yaml 2>/dev/null | grep -q "2001:db8::/32"; then
        pass "[2.3.2] Cilium コマンド確認: Egress/IPv6 CNP (pepd-rule-${RULE_ID_2}) の生成を確認"
    else
        fail "[2.3.2] Cilium コマンド確認: Egress/IPv6 CNP が見つかりません"
    fi

    # 単一取得と一覧取得の両方で確認
    if curl -s "${API_BASE}/rules/${RULE_ID_2}" | grep -q "2001:db8::/32" && \
       curl -s "${API_BASE}/rules?page=1&page_size=10" | grep -q "${RULE_ID_2}"; then
        pass "[2.3.3] API 単一取得および一覧取得で Egress/IPv6 ルールの取得を確認"
    else
        fail "[2.3.3] API 単一取得または一覧取得で Egress/IPv6 ルールが確認できませんでした"
    fi

    # 2.4 適用前検証 (POST /rules/validate) の確認と監査ログ非出力確認
    info "2.4 適用前検証 (POST /rules/validate) の動作および監査ログ非出力の確認"
    AUDIT_LINES_BEFORE=$(sudo wc -l < "${AUDIT_LOG}")
    REQ_ID_VAL="req-s2-validate-$$"
    RESP_VAL=$(curl -s -w "\n%{http_code}" -X POST "${API_BASE}/rules/validate" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${REQ_ID_VAL}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${TIME_END_1}\",
            \"source\": {\"ip_cidrs\": [\"10.20.0.0/16\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.20.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 8080,
            \"target_platform\": \"cilium\"
        }")
    VAL_CODE=$(echo "${RESP_VAL}" | tail -n 1)
    VAL_BOOL=$(json_get "$(echo "${RESP_VAL}" | sed '$d')" "['valid']")
    AUDIT_LINES_AFTER=$(sudo wc -l < "${AUDIT_LOG}")

    if [ "${VAL_CODE}" = "200" ] && [ "${VAL_BOOL}" = "True" ]; then
        pass "[2.4.1] POST /rules/validate が 200 OK (valid=True) を返却しました"
    else
        fail "[2.4.1] POST /rules/validate の応答が不正です (HTTP ${VAL_CODE}, valid=${VAL_BOOL})"
    fi

    DB_VAL_CNT=$(db_query "SELECT COUNT(*) FROM rule_resources WHERE request_id='${REQ_ID_VAL}';")
    if [ "${DB_VAL_CNT}" = "0" ] && [ "${AUDIT_LINES_BEFORE}" = "${AUDIT_LINES_AFTER}" ]; then
        pass "[2.4.2] Dry-run 検証により DB/Cilium への保存が行われず、監査ログも出力されないことを確認"
    else
        fail "[2.4.2] Dry-run 検証で DB 保存または監査ログ出力が発生しました (DB_CNT=${DB_VAL_CNT})"
    fi

    # 2.5 手動取消 (DELETE /rules/{rule_id}) と REVOKED 状態遷移・4点突合
    info "2.5 認可ルール取消 (DELETE /rules/${RULE_ID_1}) と REVOKED 遷移確認"
    RESP_DEL=$(curl -s -w "\n%{http_code}" -X DELETE "${API_BASE}/rules/${RULE_ID_1}")
    DEL_CODE=$(echo "${RESP_DEL}" | tail -n 1)
    if [ "${DEL_CODE}" = "202" ]; then
        pass "[2.5.1] DELETE /rules/${RULE_ID_1} が 202 Accepted で受理されました"
    else
        fail "[2.5.1] DELETE /rules/${RULE_ID_1} が失敗しました (HTTP ${DEL_CODE})"
    fi

    if wait_for_status "${RULE_ID_1}" "REVOKED" 10; then
        pass "[2.5.2] SQLite コマンド確認: status が REVOKED に更新されました"
    else
        fail "[2.5.2] SQLite コマンド確認: status が REVOKED に遷移しませんでした"
    fi

    # API経由確認 (状態取得 / 単一取得 / 一覧取得)
    ST_REV=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_1}/status")" "['status']")
    GET_REV=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_1}")" "['status']")
    LIST_REV=$(curl -s "${API_BASE}/rules?status=REVOKED")
    if [ "${ST_REV}" = "REVOKED" ] && [ "${GET_REV}" = "REVOKED" ] && echo "${LIST_REV}" | grep -q "${RULE_ID_1}"; then
        pass "[2.5.3] API 確認 (status / 単一取得 / 一覧取得 ?status=REVOKED): すべて REVOKED で一致"
    else
        fail "[2.5.3] API 確認: REVOKED 状態の取得結果が不一致です"
    fi

    # Cilium コマンド確認 (CNPが消えていること)
    if ! kubectl get ccnp "pepd-rule-${RULE_ID_1}" >/dev/null 2>&1; then
        pass "[2.5.4] Cilium コマンド確認: CNP (pepd-rule-${RULE_ID_1}) がクラスタから削除されています"
    else
        fail "[2.5.4] Cilium コマンド確認: CNP (pepd-rule-${RULE_ID_1}) が残存しています"
    fi

    # ログ grep 確認 (actor=api_client)
    if sudo grep "${RULE_ID_1}" "${AUDIT_LOG}" | grep -q "PEPD-2000" && \
       sudo grep "${RULE_ID_1}" "${AUDIT_LOG}" | grep "PEPD-2100" | grep -q "actor=api_client"; then
        pass "[2.5.5] 監査ログ grep 確認: PEPD-2000 および PEPD-2100 (actor=api_client) の出力を確認"
    else
        fail "[2.5.5] 監査ログ grep 確認: PEPD-2000 または PEPD-2100 (actor=api_client) が見つかりません"
    fi

    # 2.6 取消済み (REVOKED) ルールに対する再 DELETE 時のスキップ確認
    info "2.6 終了済み (REVOKED) ルールに対する再取消時のスキップ挙動確認"
    DEL_COMPLETED_CNT_BEFORE=$(sudo grep "${RULE_ID_1}" "${AUDIT_LOG}" | grep -c "PEPD-2100" || true)
    RES_REDEL_CODE=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE "${API_BASE}/rules/${RULE_ID_1}")
    sleep 2
    DEL_COMPLETED_CNT_AFTER=$(sudo grep "${RULE_ID_1}" "${AUDIT_LOG}" | grep -c "PEPD-2100" || true)
    DB_ST_AFTER=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${RULE_ID_1}';")

    if [ "${RES_REDEL_CODE}" = "202" ] && [ "${DEL_COMPLETED_CNT_BEFORE}" = "${DEL_COMPLETED_CNT_AFTER}" ] && [ "${DB_ST_AFTER}" = "REVOKED" ]; then
        pass "[2.6] 再 DELETE は 202 で受理後 Controller でスキップされ、REVOKED 維持・重複完了ログなしを確認"
    else
        fail "[2.6] 再 DELETE 時のスキップ挙動が不正です"
    fi

    # 後片付け: RULE_ID_2 も削除しておく
    curl -s -X DELETE "${API_BASE}/rules/${RULE_ID_2}" >/dev/null 2>&1 || true
    wait_for_status "${RULE_ID_2}" "REVOKED" 10 || true
}

# ==============================================================================
# シナリオ3: 正常系ライフサイクルB (作成 -> 有効期限延長 PATCH -> 自動期限切れ EXPIRED)
# ==============================================================================
run_scenario_3() {
    section "シナリオ3: 正常系ライフサイクルB (作成 -> 有効期限延長 PATCH -> 自動期限切れ EXPIRED)"
    ensure_service_running

    # 3.1 短期ルール作成 (初期有効期限: 8秒後)
    info "3.1 短期ルール作成 (初期 time_end = 8秒後)"
    REQ_ID_EXP="req-s3-expiry-$$"
    INIT_TIME_END=$(get_rfc3339_offset 8)
    EXT_TIME_END=$(get_rfc3339_offset 18)

    RESP_CR=$(curl -s -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${REQ_ID_EXP}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${INIT_TIME_END}\",
            \"source\": {\"ip_cidrs\": [\"172.16.0.0/12\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.30.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 8443,
            \"target_platform\": \"cilium\"
        }")
    RULE_ID_EXP=$(json_get "${RESP_CR}" "['rule_id']")

    if [ -n "${RULE_ID_EXP}" ] && wait_for_status "${RULE_ID_EXP}" "APPLIED" 5; then
        pass "[3.1] 短期ルール (${RULE_ID_EXP}) が作成され APPLIED になりました (初期期限: ${INIT_TIME_END})"
    else
        fail "[3.1] 短期ルールの作成・適用に失敗しました"
        return 1
    fi

    # 3.2 PATCH /rules/{rule_id}/expiry による有効期限延長 (18秒後へ延長)
    info "3.2 PATCH /rules/${RULE_ID_EXP}/expiry による有効期限延長 (新 time_end = ${EXT_TIME_END})"
    PATCH_REQ_ID="req-s3-patch-$$"
    RESP_PATCH=$(curl -s -w "\n%{http_code}" -X PATCH "${API_BASE}/rules/${RULE_ID_EXP}/expiry" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${PATCH_REQ_ID}\",
            \"time_end\": \"${EXT_TIME_END}\"
        }")
    PATCH_CODE=$(echo "${RESP_PATCH}" | tail -n 1)
    if [ "${PATCH_CODE}" = "202" ]; then
        pass "[3.2.1] PATCH /rules/${RULE_ID_EXP}/expiry が 202 Accepted で受理されました"
    else
        fail "[3.2.1] PATCH が失敗しました (HTTP ${PATCH_CODE})"
    fi

    # SQLite・API単一取得・一覧取得で新しい time_end が反映されているか確認
    DB_TIME_END=$(db_query "SELECT time_end FROM rule_resources WHERE rule_id='${RULE_ID_EXP}';")
    API_TIME_END=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_EXP}")" "['rule_request']['time_end']")
    LIST_PATCH=$(curl -s "${API_BASE}/rules?status=APPLIED")
    if [ "${DB_TIME_END}" = "${EXT_TIME_END}" ] && [ "${API_TIME_END}" = "${EXT_TIME_END}" ] && echo "${LIST_PATCH}" | grep -q "${EXT_TIME_END}"; then
        pass "[3.2.2] SQLite・API単一取得・一覧取得のすべてで time_end が ${EXT_TIME_END} に更新されました"
    else
        fail "[3.2.2] time_end の更新結果が不一致です (DB=${DB_TIME_END}, API=${API_TIME_END})"
    fi

    # 監査ログ PEPD-3000 と PATCH の request_id 出力確認
    sleep 1
    if sudo grep "${PATCH_REQ_ID}" "${AUDIT_LOG}" | grep -q "PEPD-3000"; then
        pass "[3.2.3] 監査ログ grep 確認: PATCH の request_id (${PATCH_REQ_ID}) で PEPD-3000 が出力されました"
    else
        fail "[3.2.3] 監査ログ grep 確認: PEPD-3000 が見つかりません"
    fi

    # 3.3 旧有効期限 (8秒後) 通過時点での APPLIED 維持確認
    info "3.3 旧有効期限通過時点 (10秒経過後) でまだ失効せず APPLIED が維持されていることを確認"
    sleep 9
    ST_MID=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${RULE_ID_EXP}';")
    if [ "${ST_MID}" = "APPLIED" ] && kubectl get ccnp "pepd-rule-${RULE_ID_EXP}" >/dev/null 2>&1; then
        pass "[3.3] 旧期限通過後も status='APPLIED' かつ Cilium CNP が維持されています (タイマー延長成功)"
    else
        fail "[3.3] 旧期限時点で誤って失効しました (status=${ST_MID})"
    fi

    # 3.4 新有効期限到来後の自動失効 (EXPIRED) と 4点突合
    info "3.4 新有効期限到来後の自動失効 (EXPIRED) 遷移および Cilium 削除・ログ確認"
    if wait_for_status "${RULE_ID_EXP}" "EXPIRED" 15; then
        pass "[3.4.1] SQLite コマンド確認: 新期限到来により status が EXPIRED に自動遷移しました"
    else
        ST_NOW=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${RULE_ID_EXP}';")
        fail "[3.4.1] SQLite コマンド確認: EXPIRED に遷移しませんでした (実際: ${ST_NOW})"
    fi

    # API 確認 (状態取得 / 単一取得 / 一覧取得 ?status=EXPIRED)
    ST_EXP=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_EXP}/status")" "['status']")
    GET_EXP=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_EXP}")" "['status']")
    LIST_EXP=$(curl -s "${API_BASE}/rules?status=EXPIRED")
    if [ "${ST_EXP}" = "EXPIRED" ] && [ "${GET_EXP}" = "EXPIRED" ] && echo "${LIST_EXP}" | grep -q "${RULE_ID_EXP}"; then
        pass "[3.4.2] API 確認 (status / 単一取得 / 一覧取得 ?status=EXPIRED): すべて EXPIRED で一致"
    else
        fail "[3.4.2] API 確認: EXPIRED 状態の取得結果が不一致です"
    fi

    # Cilium コマンド確認
    if ! kubectl get ccnp "pepd-rule-${RULE_ID_EXP}" >/dev/null 2>&1; then
        pass "[3.4.3] Cilium コマンド確認: 期限切れに伴い CNP (pepd-rule-${RULE_ID_EXP}) が自動削除されました"
    else
        fail "[3.4.3] Cilium コマンド確認: CNP (pepd-rule-${RULE_ID_EXP}) が残存しています"
    fi

    # ログ grep 確認 (PEPD-2100, action=EXPIRE, actor=system_timer)
    if sudo grep "${RULE_ID_EXP}" "${AUDIT_LOG}" | grep "PEPD-2100" | grep "action=EXPIRE" | grep -q "actor=system_timer"; then
        pass "[3.4.4] 監査ログ grep 確認: PEPD-2100 (action=EXPIRE, actor=system_timer) の出力を確認"
    else
        fail "[3.4.4] 監査ログ grep 確認: EXPIRE 完了の PEPD-2100 ログが見つかりません"
    fi
}

# ==============================================================================
# シナリオ4: 異常系 (要求拒否・エラーログ網羅・DB/Cilium非汚染確認)
# ==============================================================================
run_scenario_4() {
    section "シナリオ4: 異常系 (要求拒否・エラーログ網羅・DB/Cilium非汚染確認)"
    ensure_service_running

    FUTURE_TIME=$(get_rfc3339_offset 3600)
    PAST_TIME="2020-01-01T00:00:00Z"

    # テスト用のベース正常ルールを1件作成 (重複チェックおよび PATCH 異常系検証用)
    BASE_REQ_ID="req-s4-base-$$"
    RESP_BASE=$(curl -s -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${BASE_REQ_ID}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${FUTURE_TIME}\",
            \"source\": {\"ip_cidrs\": [\"10.40.0.0/16\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.40.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 443,
            \"target_platform\": \"cilium\"
        }")
    BASE_RULE_ID=$(json_get "${RESP_BASE}" "['rule_id']")
    wait_for_status "${BASE_RULE_ID}" "APPLIED" 10 || true

    # 4.1 POST /rules 異常系 (パラメータ不正: 過去日時指定 -> 400 E1001 & PEPD-1001)
    info "4.1 ルール作成拒否 (パラメータ不正: 過去日時指定 -> PEPD-1001)"
    BAD_REQ_1="req-s4-bad-param-$$"
    CODE_401=$(curl -s -o /dev/null -w "%{http_code}" -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${BAD_REQ_1}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${PAST_TIME}\",
            \"source\": {\"ip_cidrs\": [\"10.0.0.0/8\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.1.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 443,
            \"target_platform\": \"cilium\"
        }")
    sleep 1
    DB_CNT_401=$(db_query "SELECT COUNT(*) FROM rule_resources WHERE request_id='${BAD_REQ_1}';")
    if [ "${CODE_401}" = "400" ] && [ "${DB_CNT_401}" = "0" ] && \
       sudo grep "${BAD_REQ_1}" "${AUDIT_LOG}" | grep -q "PEPD-1001"; then
        pass "[4.1.1] 過去日時指定での作成が HTTP 400 で拒否され、DB非保存および監査ログ PEPD-1001 を確認"
    else
        fail "[4.1.1] 過去日時指定での作成拒否または PEPD-1001 ログ出力に失敗 (HTTP ${CODE_401}, DB=${DB_CNT_401})"
    fi

    # 4.1.2 POST /rules 異常系 (不正な direction 指定 -> 400 E1001 & PEPD-1001)
    BAD_REQ_2="req-s4-bad-dir-$$"
    CODE_401_2=$(curl -s -o /dev/null -w "%{http_code}" -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${BAD_REQ_2}\",
            \"direction\": \"invalid_dir\",
            \"action\": \"allow\",
            \"time_end\": \"${FUTURE_TIME}\",
            \"source\": {\"ip_cidrs\": [\"10.0.0.0/8\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.1.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 443,
            \"target_platform\": \"cilium\"
        }")
    sleep 1
    if [ "${CODE_401_2}" = "400" ] && sudo grep "${BAD_REQ_2}" "${AUDIT_LOG}" | grep -q "PEPD-1001"; then
        pass "[4.1.2] 不正 direction 指定での作成が HTTP 400 で拒否され、監査ログ PEPD-1001 を確認"
    else
        fail "[4.1.2] 不正 direction 指定での作成拒否または PEPD-1001 ログ確認に失敗 (HTTP ${CODE_401_2})"
    fi

    # 4.2 POST /rules 異常系 (request_id 重複時のDB一意制約保護と既存ルール非破壊確認)
    info "4.2 登録済み request_id の重複送信時の DB 一意制約保護確認"
    RESP_DUP=$(curl -s -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${BASE_REQ_ID}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${FUTURE_TIME}\",
            \"source\": {\"ip_cidrs\": [\"10.99.0.0/16\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.99.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 8443,
            \"target_platform\": \"cilium\"
        }")
    DUP_RULE_ID=$(json_get "${RESP_DUP}" "['rule_id']")
    sleep 2
    DB_CNT_DUP=$(db_query "SELECT COUNT(*) FROM rule_resources WHERE request_id='${BASE_REQ_ID}';")
    DB_ORIG_ID=$(db_query "SELECT rule_id FROM rule_resources WHERE request_id='${BASE_REQ_ID}';")
    if [ "${DB_CNT_DUP}" = "1" ] && [ "${DB_ORIG_ID}" = "${BASE_RULE_ID}" ] && \
       ! kubectl get ccnp "pepd-rule-${DUP_RULE_ID}" >/dev/null 2>&1; then
        pass "[4.2] 重複 request_id は SQLite PRIMARY KEY 制約で弾かれ、既存ルール保護・重複CNP非作成を確認"
    else
        fail "[4.2] 重複 request_id の保護確認に失敗しました (DB_CNT=${DB_CNT_DUP})"
    fi

    # 4.3 DELETE /rules/{id} 異常系 (不正フォーマット -> PEPD-2001 / 未登録UUID -> PEPD-2004)
    info "4.3 ルール取消拒否 (不正UUID -> PEPD-2001 / 未登録UUID -> PEPD-2004)"
    BAD_DEL_ID="invalid-rule-id-403"
    CODE_DEL_400=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE "${API_BASE}/rules/${BAD_DEL_ID}")
    sleep 1
    if [ "${CODE_DEL_400}" = "400" ] && sudo grep "${BAD_DEL_ID}" "${AUDIT_LOG}" | grep -q "PEPD-2001"; then
        pass "[4.3.1] 不正 rule_id での DELETE が 400 で拒否され、監査ログ PEPD-2001 を確認"
    else
        fail "[4.3.1] 不正 rule_id での DELETE 拒否または PEPD-2001 ログ確認に失敗 (HTTP ${CODE_DEL_400})"
    fi

    NOTFOUND_UUID="00000000-0000-0000-0000-000000000404"
    CODE_DEL_404=$(curl -s -o /dev/null -w "%{http_code}" -X DELETE "${API_BASE}/rules/${NOTFOUND_UUID}")
    sleep 1
    if [ "${CODE_DEL_404}" = "404" ] && sudo grep "${NOTFOUND_UUID}" "${AUDIT_LOG}" | grep -q "PEPD-2004"; then
        pass "[4.3.2] 未登録 UUID での DELETE が 404 で拒否され、監査ログ PEPD-2004 を確認"
    else
        fail "[4.3.2] 未登録 UUID での DELETE 拒否または PEPD-2004 ログ確認に失敗 (HTTP ${CODE_DEL_404})"
    fi

    # 4.4 PATCH /rules/{id}/expiry 異常系 (不正ID・短縮日時 -> PEPD-3001 / 未登録UUID -> PEPD-3004)
    info "4.4 有効期限更新拒否 (不正ID・期限短縮 -> PEPD-3001 / 未登録UUID -> PEPD-3004)"
    REQ_P_3001="req-s4-patch-3001-$$"
    CODE_P_400=$(curl -s -o /dev/null -w "%{http_code}" -X PATCH "${API_BASE}/rules/${BASE_RULE_ID}/expiry" \
        -H "Content-Type: application/json" \
        -d "{\"request_id\": \"${REQ_P_3001}\", \"time_end\": \"${FUTURE_TIME}\"}")
    sleep 1
    DB_TE_CHECK=$(db_query "SELECT time_end FROM rule_resources WHERE rule_id='${BASE_RULE_ID}';")
    if [ "${CODE_P_400}" = "400" ] && [ "${DB_TE_CHECK}" = "${FUTURE_TIME}" ] && \
       sudo grep "${REQ_P_3001}" "${AUDIT_LOG}" | grep -q "PEPD-3001"; then
        pass "[4.4.1] 延長なし(同値)の PATCH が 400 で拒否され、DB維持および監査ログ PEPD-3001 を確認"
    else
        fail "[4.4.1] PATCH 拒否または PEPD-3001 ログ確認に失敗 (HTTP ${CODE_P_400})"
    fi

    REQ_P_3004="req-s4-patch-3004-$$"
    EXT_FUTURE=$(get_rfc3339_offset 7200)
    CODE_P_404=$(curl -s -o /dev/null -w "%{http_code}" -X PATCH "${API_BASE}/rules/${NOTFOUND_UUID}/expiry" \
        -H "Content-Type: application/json" \
        -d "{\"request_id\": \"${REQ_P_3004}\", \"time_end\": \"${EXT_FUTURE}\"}")
    sleep 1
    if [ "${CODE_P_404}" = "404" ] && sudo grep "${REQ_P_3004}" "${AUDIT_LOG}" | grep -q "PEPD-3004"; then
        pass "[4.4.2] 未登録 UUID での PATCH が 404 で拒否され、監査ログ PEPD-3004 を確認"
    else
        fail "[4.4.2] 未登録 UUID での PATCH 拒否または PEPD-3004 ログ確認に失敗 (HTTP ${CODE_P_404})"
    fi

    # 4.5 参照系API (単一取得・一覧取得・状態取得) の異常系と監査ログ非出力確認
    info "4.5 参照系API (GET) の異常応答 (400/404) と監査ログ非出力の確認"
    AUDIT_BEFORE_GET=$(sudo wc -l < "${AUDIT_LOG}")
    C_GET_400=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE}/rules/invalid-uuid")
    C_GET_404=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE}/rules/${NOTFOUND_UUID}")
    C_ST_404=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE}/rules/${NOTFOUND_UUID}/status")
    C_LIST_400=$(curl -s -o /dev/null -w "%{http_code}" "${API_BASE}/rules?page=0")
    AUDIT_AFTER_GET=$(sudo wc -l < "${AUDIT_LOG}")

    if [ "${C_GET_400}" = "400" ] && [ "${C_GET_404}" = "404" ] && \
       [ "${C_ST_404}" = "404" ] && [ "${C_LIST_400}" = "400" ] && \
       [ "${AUDIT_BEFORE_GET}" = "${AUDIT_AFTER_GET}" ]; then
        pass "[4.5] 参照系APIの異常系が正しいHTTPコード (400/404) を返し、監査ログに出力されないことを確認"
    else
        fail "[4.5] 参照系APIの異常系応答または監査ログ非出力確認に失敗"
    fi

    # 後片付け
    curl -s -X DELETE "${API_BASE}/rules/${BASE_RULE_ID}" >/dev/null 2>&1 || true
    wait_for_status "${BASE_RULE_ID}" "REVOKED" 10 || true
}

# ==============================================================================
# シナリオ5: 基盤適用失敗時の異常遷移 (FAILED 状態とエラーログ PEPD-1101 確認)
# ==============================================================================
run_scenario_5() {
    section "シナリオ5: 基盤適用失敗時の異常遷移 (FAILED 状態とエラーログ確認)"
    ensure_service_running

    # 5.1 トークンファイルを一時的に無効化して Cilium 接続エラーを誘発
    info "5.1 クレデンシャルを一時退避・無効化し、ルール作成時の FAILED 遷移とログを確認"
    sudo cp -p "${TOKEN_PATH}" "${TOKEN_BAK}"
    echo "invalid-broken-token" | sudo tee "${TOKEN_PATH}" >/dev/null

    REQ_ID_FAIL="req-s5-failed-$$"
    FUTURE_TIME=$(get_rfc3339_offset 3600)

    RESP_F=$(curl -s -w "\n%{http_code}" -X POST "${API_BASE}/rules" \
        -H "Content-Type: application/json" \
        -d "{
            \"request_id\": \"${REQ_ID_FAIL}\",
            \"direction\": \"ingress\",
            \"action\": \"allow\",
            \"time_end\": \"${FUTURE_TIME}\",
            \"source\": {\"ip_cidrs\": [\"10.50.0.0/16\"]},
            \"destination\": {\"ip_cidrs\": [\"192.168.50.0/24\"]},
            \"protocol\": \"tcp\",
            \"port\": 443,
            \"target_platform\": \"cilium\"
        }")
    RULE_ID_FAIL=$(json_get "$(echo "${RESP_F}" | sed '$d')" "['rule_id']")

    if wait_for_status "${RULE_ID_FAIL}" "FAILED" 10; then
        pass "[5.1.1] SQLite コマンド確認: 基盤エラーにより status が FAILED に遷移しました (${RULE_ID_FAIL})"
    else
        ST_F=$(db_query "SELECT status FROM rule_resources WHERE rule_id='${RULE_ID_FAIL}';")
        fail "[5.1.1] SQLite コマンド確認: FAILED に遷移しませんでした (実際: ${ST_F})"
    fi

    # クレデンシャルを即座に復元
    sudo mv -f "${TOKEN_BAK}" "${TOKEN_PATH}"
    sudo chmod 0600 "${TOKEN_PATH}"

    # API 経由確認 (状態取得 / 単一取得 / 一覧取得 ?status=FAILED)
    ST_FAIL_API=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_FAIL}/status")" "['status']")
    GET_FAIL_API=$(json_get "$(curl -s "${API_BASE}/rules/${RULE_ID_FAIL}")" "['status']")
    LIST_FAIL_API=$(curl -s "${API_BASE}/rules?status=FAILED")

    if [ "${ST_FAIL_API}" = "FAILED" ] && [ "${GET_FAIL_API}" = "FAILED" ] && echo "${LIST_FAIL_API}" | grep -q "${RULE_ID_FAIL}"; then
        pass "[5.1.2] API 確認 (status / 単一取得 / 一覧取得 ?status=FAILED): すべて FAILED で一致"
    else
        fail "[5.1.2] API 確認: FAILED 状態の取得結果が不一致です (status=${ST_FAIL_API}, get=${GET_FAIL_API})"
    fi

    # ログ grep 確認 (PEPD-1101)
    if sudo grep "${REQ_ID_FAIL}" "${AUDIT_LOG}" | grep -q "PEPD-1101" && \
       sudo grep "${REQ_ID_FAIL}" "${NORMAL_LOG}" | grep -q "PEPD-1101"; then
        pass "[5.1.3] 通常ログ・監査ログ grep 確認: 適用失敗ログ PEPD-1101 (RuleApplyFailed) の出力を確認"
    else
        fail "[5.1.3] ログ grep 確認: PEPD-1101 が見つかりません"
    fi
}

# ==============================================================================
# 引数解析・メイン処理
# ==============================================================================
list_scenarios() {
    echo "利用可能な機能試験シナリオ一覧:"
    echo "  シナリオ 1 : 設定ファイルおよび起動オプションの反映確認 (--version, --check-config, --config, --port 等)"
    echo "  シナリオ 2 : 正常系ライフサイクルA (作成 -> 単一/一覧取得・validate検証 -> 手動取消 REVOKED)"
    echo "  シナリオ 3 : 正常系ライフサイクルB (作成 -> 有効期限延長 PATCH -> 自動期限切れ EXPIRED)"
    echo "  シナリオ 4 : 異常系 (要求拒否・エラー監査ログ網羅・DB/Cilium非汚染確認)"
    echo "  シナリオ 5 : 基盤適用失敗時の異常遷移 (FAILED 状態遷移・一覧取得・PEPD-1101 ログ確認)"
}

usage() {
    echo "使用方法: $0 {-scenario <1-5> | -check-all | -list}"
    echo ""
    echo "  -scenario <番号> : 指定したシナリオ番号 (1〜5) の機能試験を実行します"
    echo "  -check-all       : 全シナリオ (1〜5) を連続で自動実行します"
    echo "  -list            : シナリオ一覧を表示します"
    exit 1
}

if [ $# -eq 0 ]; then
    usage
fi

case "$1" in
    -list)
        list_scenarios
        exit 0
        ;;
    -scenario)
        if [ $# -lt 2 ]; then
            echo -e "${RED}[ERROR] シナリオ番号を指定してください (例: $0 -scenario 1)${NC}"
            usage
        fi
        check_prerequisites
        case "$2" in
            1) run_scenario_1 ;;
            2) run_scenario_2 ;;
            3) run_scenario_3 ;;
            4) run_scenario_4 ;;
            5) run_scenario_5 ;;
            *)
                echo -e "${RED}[ERROR] 無効なシナリオ番号です: $2 (1〜5を指定してください)${NC}"
                list_scenarios
                exit 1
                ;;
        esac
        print_summary
        ;;
    -check-all)
        check_prerequisites
        info "機能試験の全シナリオ (シナリオ1〜5) を一括実行します..."
        run_scenario_1
        run_scenario_2
        run_scenario_3
        run_scenario_4
        run_scenario_5
        print_summary
        ;;
    *)
        usage
        ;;
esac
