#!/bin/bash
# ==============================================================================
# PEPD 導入試験(インストール・アンインストール確認)スクリプト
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
REFRESH_BIN_PATH="/opt/SVztn/bin/pepd-refresh-token"
VENV_PYTHON="/opt/SVztn/.venv/bin/python"
SHARE_DIR="/opt/SVztn/share"
CONFIG_PATH="/opt/SVztn/share/pep-config.yaml"
CRED_DIR="/opt/SVztn/share/credentials"
TOKEN_PATH="/opt/SVztn/share/credentials/cilium-token"
VAR_DIR="/opt/SVztn/var"
DB_PATH="/opt/SVztn/var/pepd-authz.db"
LOG_DIR="/var/log/SVztn"
NORMAL_LOG="/var/log/SVztn/pepd.log"
AUDIT_LOG="/var/log/SVztn/pepd_audit.log"

SERVICE_FILE="/usr/lib/systemd/system/pepd.service"
REFRESH_SERVICE_FILE="/usr/lib/systemd/system/pepd-token-refresh.service"
REFRESH_TIMER_FILE="/usr/lib/systemd/system/pepd-token-refresh.timer"

SERVICE_NAME="pepd"
REFRESH_SERVICE_NAME="pepd-token-refresh.service"
REFRESH_TIMER_NAME="pepd-token-refresh.timer"

# Kubernetes トークン発行用設定(必要に応じて環境変数で上書き可能)
K8S_NAMESPACE="${K8S_NAMESPACE:-kube-system}"
K8S_SA_NAME="${K8S_SA_NAME:-pepd-sa}"

# 判定結果記録用ヘルパー関数
pass() {
    echo -e "  [${GREEN}PASS${NC}] $1"
    PASS_COUNT=$((PASS_COUNT + 1))
}

fail() {
    echo -e "  [${RED}FAIL${NC}] $1"
    FAIL_COUNT=$((FAIL_COUNT + 1))
}

abort_test() {
    echo -e "  [${RED}ABORT${NC}] $1"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    echo ""
    echo -e "${RED}前提条件(Kubernetes環境等)が満たされていないため、テストを中断します。${NC}"
    print_summary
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

print_summary() {
    echo ""
    echo "============================================================"
    echo -e " 試験結果サマリ: PASS=${GREEN}${PASS_COUNT}${NC}, FAIL=${RED}${FAIL_COUNT}${NC}"
    echo "============================================================"
    if [ "${FAIL_COUNT}" -gt 0 ]; then
        exit 1
    fi
    exit 0
}

# ==============================================================================
# 1. RPMインストール処理 (-install-rpm)
# ==============================================================================
do_install_rpm() {
    section "1. RPMインストール処理"

    # 1.1 導入用ファイルの事前確認
    info "1.1 導入用ファイル(RPM)の存在確認"
    RPM_FILE=$(ls ./pepd-*.rpm 2>/dev/null | head -n 1)
    if [ -z "${RPM_FILE}" ]; then
        abort_test "[1.1] カレントディレクトリに pepd-*.rpm が見つかりません"
    else
        pass "[1.1] 対象RPMファイルを確認しました (${RPM_FILE})"
    fi

    # 1.2 RPMパッケージのインストール
    info "1.2 RPMパッケージのインストール実行"
    if sudo dnf install -y "${RPM_FILE}"; then
        pass "[1.2] RPMパッケージのインストール成功 (${RPM_FILE})"
    else
        abort_test "[1.2] RPMパッケージのインストール失敗"
    fi

    # 1.3 Kubernetes 稼働確認および cilium-token の生成・配置
    info "1.3 Kubernetes 稼働確認およびクレデンシャル (${TOKEN_PATH}) の生成"
    if ! command -v kubectl >/dev/null 2>&1; then
        abort_test "[1.3.1] kubectl コマンドが見つかりません"
    fi

    if ! kubectl cluster-info >/dev/null 2>&1 && ! sudo kubectl cluster-info >/dev/null 2>&1; then
        abort_test "[1.3.1] Kubernetes クラスタが動作していないか接続できません"
    fi
    pass "[1.3.1] Kubernetes クラスタの稼働を確認しました"

    # 同梱のトークン更新スクリプト (pepd-refresh-token) を実行してトークンを発行・配置
    if sudo test -x "${REFRESH_BIN_PATH}"; then
        if sudo K8S_NAMESPACE="${K8S_NAMESPACE}" K8S_SA_NAME="${K8S_SA_NAME}" "${REFRESH_BIN_PATH}"; then
            pass "[1.3.2] ${REFRESH_BIN_PATH} によりトークンを発行し ${TOKEN_PATH} (権限: 0600) に出力しました"
        else
            abort_test "[1.3.2] ${REFRESH_BIN_PATH} によるトークン発行に失敗しました"
        fi
    else
        abort_test "[1.3.2] トークン更新スクリプト (${REFRESH_BIN_PATH}) が見つからないか実行権限がありません"
    fi

    # 1.4 設定ファイル検証 (--check-config)
    info "1.4 設定ファイルの妥当性検証 (--check-config) の実行"
    if sudo "${BIN_PATH}" --config "${CONFIG_PATH}" --check-config; then
        pass "[1.4] 設定ファイル検証 (--check-config) 正常終了"
    else
        fail "[1.4] 設定ファイル検証 (--check-config) エラー"
    fi

    # 1.5 systemd ユニット登録のリロードと状態確認
    info "1.5 systemd ユニットの読み込みとタイマー・サービスの開始"
    if sudo systemctl daemon-reload; then
        pass "[1.5.1] systemctl daemon-reload 成功"
    else
        fail "[1.5.1] systemctl daemon-reload 失敗"
    fi

    if sudo systemctl enable --now "${REFRESH_TIMER_NAME}" >/dev/null 2>&1; then
        pass "[1.5.2] トークン自動更新タイマー (${REFRESH_TIMER_NAME}) を有効化・開始しました"
    else
        fail "[1.5.2] トークン自動更新タイマー (${REFRESH_TIMER_NAME}) の開始に失敗しました"
    fi

    if sudo systemctl start "${SERVICE_NAME}"; then
        pass "[1.6] サービス (${SERVICE_NAME}) を開始しました"
    else
        fail "[1.6] サービス (${SERVICE_NAME}) の開始に失敗しました"
    fi

    sudo systemctl status "${SERVICE_NAME}" "${REFRESH_TIMER_NAME}" --no-pager || true
}

# ==============================================================================
# 2. インストール状態チェック処理 (-check-install)
# ==============================================================================
do_check_install() {
    section "2. インストール状態チェック処理"

    # 2.1 実行ファイルの存在・実行権限チェック
    info "2.1 実行ファイルおよびトークン更新スクリプトの配置・実行権限の確認"
    if sudo test -f "${BIN_PATH}" && sudo test -x "${BIN_PATH}"; then
        pass "[2.1.1] 実行ファイルが存在し実行権限があります (${BIN_PATH})"
    else
        fail "[2.1.1] 実行ファイルが存在しないか実行権限がありません (${BIN_PATH})"
    fi

    if sudo test -f "${REFRESH_BIN_PATH}" && sudo test -x "${REFRESH_BIN_PATH}"; then
        pass "[2.1.2] トークン更新スクリプトが存在し実行権限があります (${REFRESH_BIN_PATH})"
    else
        fail "[2.1.2] トークン更新スクリプトが存在しないか実行権限がありません (${REFRESH_BIN_PATH})"
    fi

    # 2.2 ディレクトリ・設定ファイル・トークンの存在とパーミッションチェック
    info "2.2 ディレクトリ・設定ファイル・クレデンシャルの配置およびパーミッションの確認"
    if sudo test -d "${SHARE_DIR}"; then
        PERM=$(sudo stat -c "%a" "${SHARE_DIR}")
        if [ "${PERM}" = "755" ]; then
            pass "[2.2.1] 設定ディレクトリ (${SHARE_DIR}) の権限が 0755 です"
        else
            fail "[2.2.1] 設定ディレクトリ (${SHARE_DIR}) の権限が不正です (期待値: 755, 実際: ${PERM})"
        fi
    else
        fail "[2.2.1] 設定ディレクトリが存在しません (${SHARE_DIR})"
    fi

    if sudo test -d "${VAR_DIR}"; then
        PERM=$(sudo stat -c "%a" "${VAR_DIR}")
        if [ "${PERM}" = "750" ]; then
            pass "[2.2.2] DBディレクトリ (${VAR_DIR}) の権限が 0750 です"
        else
            fail "[2.2.2] DBディレクトリ (${VAR_DIR}) の権限が不正です (期待値: 750, 実際: ${PERM})"
        fi
    else
        fail "[2.2.2] DBディレクトリが存在しません (${VAR_DIR})"
    fi

    if sudo test -f "${CONFIG_PATH}"; then
        PERM=$(sudo stat -c "%a" "${CONFIG_PATH}")
        if [ "${PERM}" = "640" ]; then
            pass "[2.2.3] 設定ファイル (${CONFIG_PATH}) が存在し権限が 0640 です"
        else
            fail "[2.2.3] 設定ファイル (${CONFIG_PATH}) の権限が不正です (期待値: 640, 実際: ${PERM})"
        fi
    else
        fail "[2.2.3] 設定ファイルが存在しません (${CONFIG_PATH})"
    fi

    if sudo test -f "${TOKEN_PATH}" && sudo test -s "${TOKEN_PATH}"; then
        PERM=$(sudo stat -c "%a" "${TOKEN_PATH}")
        if [ "${PERM}" = "600" ] || [ "${PERM}" = "640" ]; then
            pass "[2.2.4] クレデンシャルファイル (${TOKEN_PATH}) が存在し権限が ${PERM} です"
        else
            fail "[2.2.4] クレデンシャルファイル (${TOKEN_PATH}) の権限が不正です (期待値: 600または640, 実際: ${PERM})"
        fi
    else
        fail "[2.2.4] クレデンシャルファイルが存在しないか空です (${TOKEN_PATH})"
    fi

    # 2.3 ログ出力ディレクトリの確認
    info "2.3 ログ出力ディレクトリの配置確認"
    if sudo test -d "${LOG_DIR}"; then
        pass "[2.3] ログ出力ディレクトリが存在します (${LOG_DIR})"
    else
        fail "[2.3] ログ出力ディレクトリが存在しません (${LOG_DIR})"
    fi

    # 2.4 systemd ユニットファイルの配置とサービス・タイマー登録確認
    info "2.4 systemd ユニットファイルの配置とサービス・タイマー登録状態の確認"
    if sudo test -f "${SERVICE_FILE}"; then
        pass "[2.4.1] systemd ユニットファイルが存在します (${SERVICE_FILE})"
    else
        fail "[2.4.1] systemd ユニットファイルが存在しません (${SERVICE_FILE})"
    fi

    if sudo test -f "${REFRESH_SERVICE_FILE}" && sudo test -f "${REFRESH_TIMER_FILE}"; then
        pass "[2.4.2] トークン更新用 systemd ユニットファイルが存在します (${REFRESH_SERVICE_FILE}, ${REFRESH_TIMER_FILE})"
    else
        fail "[2.4.2] トークン更新用 systemd ユニットファイルが存在しません (${REFRESH_SERVICE_FILE}, ${REFRESH_TIMER_FILE})"
    fi

    if systemctl list-unit-files "${SERVICE_NAME}.service" | grep -q "${SERVICE_NAME}.service"; then
        pass "[2.4.3] systemd に ${SERVICE_NAME}.service が登録されています"
    else
        fail "[2.4.3] systemd に ${SERVICE_NAME}.service が登録されていません"
    fi

    if systemctl list-unit-files "${REFRESH_TIMER_NAME}" | grep -q "${REFRESH_TIMER_NAME}"; then
        pass "[2.4.4] systemd に ${REFRESH_TIMER_NAME} が登録されています"
    else
        fail "[2.4.4] systemd に ${REFRESH_TIMER_NAME} が登録されていません"
    fi

    # 2.5 CLIオプション (--version / --check-config) の動作確認
    info "2.5 CLI起動オプション (--version / --check-config) の動作確認"
    if sudo "${BIN_PATH}" --version >/dev/null 2>&1; then
        VER_OUT=$(sudo "${BIN_PATH}" --version 2>&1)
        pass "[2.5.1] バージョン表示確認成功 (${VER_OUT})"
    else
        fail "[2.5.1] バージョン表示 (--version) の実行に失敗しました"
    fi

    if sudo "${BIN_PATH}" --config "${CONFIG_PATH}" --check-config >/dev/null 2>&1; then
        pass "[2.5.2] 設定ファイル妥当性検証 (--check-config) 成功"
    else
        fail "[2.5.2] 設定ファイル妥当性検証 (--check-config) 失敗"
    fi

    # 2.6 サービス起動および自動生成ファイル(DB・ログ)の確認
    info "2.6 サービス・タイマー起動および初期生成ファイル(認可DB・ログファイル)の確認"
    if ! kubectl cluster-info >/dev/null 2>&1 && ! sudo kubectl cluster-info >/dev/null 2>&1; then
        abort_test "[2.6.0] Kubernetes クラスタが停止しているためサービス起動確認を中断します"
    fi
    if sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        if sudo systemctl stop "${SERVICE_NAME}"; then
            pass "[2.6.1] サービス (${SERVICE_NAME}) を一旦停止しました"
        else
            fail "[2.6.1] サービス (${SERVICE_NAME}) の停止に失敗しました"
        fi
    else
        pass "[2.6.1] サービス (${SERVICE_NAME}) は既に停止しています"
    fi

    sudo systemctl enable --now "${REFRESH_TIMER_NAME}" >/dev/null 2>&1 || true

    if sudo systemctl start "${SERVICE_NAME}"; then
        # デーモンのlifespan初期化(DB・ログ生成・起動ログ出力)完了まで最大15秒待機
        for i in $(seq 1 15); do
            if sudo test -f "${DB_PATH}" && sudo test -s "${NORMAL_LOG}" && sudo test -f "${AUDIT_LOG}"; then
                if sudo grep -q "PEPD-0004" "${NORMAL_LOG}" 2>/dev/null; then
                    break
                fi
            fi
            sleep 1
        done
        if sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
            pass "[2.6.1] サービス (${SERVICE_NAME}) が正常に起動 (active/running) しました"
        else
            fail "[2.6.1] サービス (${SERVICE_NAME}) が起動後に停止しました"
            sudo journalctl -u "${SERVICE_NAME}" -n 20 --no-pager || true
            abort_test "[2.6.1] デーモンが正常起動しなかったため以降のテストを中断します"
        fi
    else
        abort_test "[2.6.1] サービス (${SERVICE_NAME}) の起動コマンドが失敗しました"
    fi

    if sudo systemctl is-active --quiet "${REFRESH_TIMER_NAME}"; then
        pass "[2.6.2] トークン自動更新タイマー (${REFRESH_TIMER_NAME}) が稼働中 (active) です"
    else
        fail "[2.6.2] トークン自動更新タイマー (${REFRESH_TIMER_NAME}) が稼働していません"
    fi

    if sudo test -f "${DB_PATH}"; then
        pass "[2.6.3] 認可DBファイルが生成されています (${DB_PATH})"
        if sudo test -x "${VENV_PYTHON}"; then
            JOURNAL_MODE=$(sudo "${VENV_PYTHON}" -c "import sqlite3; conn=sqlite3.connect('${DB_PATH}'); print(conn.execute('PRAGMA journal_mode;').fetchone()[0])" 2>/dev/null || echo "")
            if [ "${JOURNAL_MODE}" = "wal" ]; then
                pass "[2.6.4] 認可DBが WAL モードで初期化されています"
            else
                fail "[2.6.4] 認可DBの journal_mode が wal ではありません (実際: ${JOURNAL_MODE})"
            fi
        fi
    else
        fail "[2.6.3] 認可DBファイルが生成されていません (${DB_PATH})"
    fi

    if sudo test -s "${NORMAL_LOG}"; then
        pass "[2.6.5] 通常ログファイルが生成され、起動ログが記録されています (${NORMAL_LOG})"
    else
        fail "[2.6.5] 通常ログファイルが生成されていないか空です (${NORMAL_LOG})"
    fi

    if sudo test -f "${AUDIT_LOG}"; then
        pass "[2.6.6] 監査ログファイルが生成されています (${AUDIT_LOG})"
    else
        fail "[2.6.6] 監査ログファイルが生成されていません (${AUDIT_LOG})"
    fi
}

# ==============================================================================
# 3. アンインストール実行処理 (-uninstall-rpm)
# ==============================================================================
do_uninstall_rpm() {
    section "3. アンインストール実行処理"

    # 3.1 サービスおよびタイマーの停止および無効化
    info "3.1 稼働中サービスおよびトークン更新タイマーの停止・無効化"
    if sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        if sudo systemctl stop "${SERVICE_NAME}"; then
            pass "[3.1.1] サービス (${SERVICE_NAME}) を停止しました"
        else
            fail "[3.1.1] サービス (${SERVICE_NAME}) の停止に失敗しました"
        fi
    else
        pass "[3.1.1] サービス (${SERVICE_NAME}) は既に停止しています"
    fi

    if sudo systemctl stop "${REFRESH_TIMER_NAME}" "${REFRESH_SERVICE_NAME}" 2>/dev/null; then
        pass "[3.1.2] トークン更新タイマー (${REFRESH_TIMER_NAME}) を停止しました"
    else
        pass "[3.1.2] トークン更新タイマー (${REFRESH_TIMER_NAME}) は既に停止しています"
    fi

    sudo systemctl disable "${SERVICE_NAME}" "${REFRESH_TIMER_NAME}" 2>/dev/null || true

    # 3.2 RPMパッケージの削除
    info "3.2 dnf remove によるRPMパッケージのアンインストール"
    if sudo dnf remove -y "${SERVICE_NAME}"; then
        pass "[3.2] dnf remove によるパッケージ削除成功"
    else
        fail "[3.2] dnf remove によるパッケージ削除失敗"
    fi

    # 3.3 残存ファイル・ディレクトリのクリーンアップおよび systemd リロード
    info "3.3 残存ファイル・ディレクトリのクリーンアップ"
    if sudo rm -rf /opt/SVztn "${LOG_DIR}" "${SERVICE_FILE}" "${REFRESH_SERVICE_FILE}" "${REFRESH_TIMER_FILE}" && sudo systemctl daemon-reload; then
        pass "[3.3] 関連ディレクトリ・ファイルの削除および daemon-reload 完了"
    else
        fail "[3.3] クリーンアップ処理に失敗しました"
    fi
}

# ==============================================================================
# 4. アンインストール状態チェック処理 (-check-uninstall)
# ==============================================================================
do_check_uninstall() {
    section "4. アンインストール状態チェック処理"

    # 4.1 RPMパッケージが削除されていること
    info "4.1 RPMパッケージが削除されていることの確認"
    if rpm -q "${SERVICE_NAME}" >/dev/null 2>&1; then
        fail "[4.1] RPMパッケージ (${SERVICE_NAME}) がまだ残っています"
    else
        pass "[4.1] RPMパッケージ (${SERVICE_NAME}) は削除されています"
    fi

    # 4.2 仕様上の各ファイルが削除されていること
    info "4.2 仕様上の各配置ファイルが削除されていることの確認"
    idx=1
    for target_file in "${BIN_PATH}" "${REFRESH_BIN_PATH}" "${CONFIG_PATH}" "${TOKEN_PATH}" "${DB_PATH}" "${SERVICE_FILE}" "${REFRESH_SERVICE_FILE}" "${REFRESH_TIMER_FILE}"; do
        if sudo test -e "${target_file}"; then
            fail "[4.2.${idx}] ファイルが残存しています: ${target_file}"
        else
            pass "[4.2.${idx}] ファイルが削除されています: ${target_file}"
        fi
        idx=$((idx + 1))
    done

    # 4.3 ログ出力ディレクトリ・インストールディレクトリが削除されていること
    info "4.3 ログ出力ディレクトリおよびインストールディレクトリが削除されていることの確認"
    idx=1
    for target_dir in "${LOG_DIR}" "/opt/SVztn"; do
        if sudo test -d "${target_dir}"; then
            fail "[4.3.${idx}] ディレクトリが残存しています: ${target_dir}"
        else
            pass "[4.3.${idx}] ディレクトリが削除されています: ${target_dir}"
        fi
        idx=$((idx + 1))
    done

    # 4.4 systemd サービス・タイマーが停止・削除されていること
    info "4.4 systemd サービスおよびトークン更新タイマーが停止・削除されていることの確認"
    if sudo systemctl is-active --quiet "${SERVICE_NAME}"; then
        fail "[4.4.1] サービス (${SERVICE_NAME}) がまだ稼働中です"
    else
        pass "[4.4.1] サービス (${SERVICE_NAME}) は停止しています"
    fi

    if sudo systemctl is-active --quiet "${REFRESH_TIMER_NAME}"; then
        fail "[4.4.2] タイマー (${REFRESH_TIMER_NAME}) がまだ稼働中です"
    else
        pass "[4.4.2] タイマー (${REFRESH_TIMER_NAME}) は停止しています"
    fi

    if systemctl list-unit-files "${SERVICE_NAME}.service" 2>/dev/null | grep -q "${SERVICE_NAME}.service"; then
        fail "[4.4.3] systemd に ${SERVICE_NAME}.service の定義が残っています"
    else
        pass "[4.4.3] systemd から ${SERVICE_NAME}.service が削除されています"
    fi

    if systemctl list-unit-files "${REFRESH_TIMER_NAME}" 2>/dev/null | grep -q "${REFRESH_TIMER_NAME}"; then
        fail "[4.4.4] systemd に ${REFRESH_TIMER_NAME} の定義が残っています"
    else
        pass "[4.4.4] systemd から ${REFRESH_TIMER_NAME} が削除されています"
    fi
}

# ==============================================================================
# 5. 全工程一括チェック処理 (-check-all)
# ==============================================================================
do_check_all() {
    info "導入試験の全工程(1.インストール -> 2.導入確認 -> 3.アンインストール -> 4.削除確認)を一括実行します..."
    do_install_rpm
    do_check_install
    do_uninstall_rpm
    do_check_uninstall
}

# ==============================================================================
# 引数解析
# ==============================================================================
usage() {
    echo "使用方法: $0 {-install-rpm | -check-install | -uninstall-rpm | -check-uninstall | -check-all}"
    echo ""
    echo "  -install-rpm     : 1. カレントディレクトリのRPMを用いて導入とK8sトークン生成を実行します"
    echo "  -check-install   : 2. 仕様書のファイル配置パス・権限・サービス/タイマー登録・初期生成ファイルを検証します"
    echo "  -uninstall-rpm   : 3. サービス・タイマーを停止し、RPM削除および関連ファイルの削除を実行します"
    echo "  -check-uninstall : 4. ファイルおよびサービス・タイマーが削除されていることを検証します"
    echo "  -check-all       : 1〜4の全工程を連続で一括実行し、総合判定を出力します"
    exit 1
}

if [ $# -eq 0 ]; then
    usage
fi

case "$1" in
    -install-rpm)
        do_install_rpm
        print_summary
        ;;
    -check-install)
        do_check_install
        print_summary
        ;;
    -uninstall-rpm)
        do_uninstall_rpm
        print_summary
        ;;
    -check-uninstall)
        do_check_uninstall
        print_summary
        ;;
    -check-all|--check-all)
        do_check_all
        print_summary
        ;;
    *)
        usage
        ;;
esac

