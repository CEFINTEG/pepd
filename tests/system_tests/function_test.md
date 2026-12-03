# PEPD 総合テスト:機能試験 実施指示書

## 1. 試験概要・ルール
本試験では、AlmaLinux 9.6 (`controlplane` ノード) 上で稼働する `pepd` に対し、設定ファイル・起動オプションの反映、認可ルールのライフサイクル(作成・取得・一覧・適用前検証・有効期限延長・手動取消・自動失効)、異常系要求の拒否、および状態遷移とログ出力(通常ログ・監査ログ)の妥当性を検証します。

### ⚠️ 試験実施上のルール
各ステップにおいて、以下の **4つの観点** をターミナルの出力結果全文をエビデンスとして保存してください。
 * **API レスポンス確認**: `curl` コマンドによる HTTP ステータスコードおよび JSON 応答(単一取得 `GET /api/v1/rules/{id}`、一覧取得 `GET /api/v1/rules`、状態取得 `GET /api/v1/rules/{id}/status` を含む)
 * **認可DB (SQLite) 直接確認**: Python (`sqlite3`) コマンドによる `/opt/SVztn/var/pepd-authz.db` (`rule_resources` テーブル) のレコード確認
 * **Kubernetes (Cilium) 直接確認**: `kubectl get ccnp` コマンドによる `CiliumClusterwideNetworkPolicy` リソースの存在・定義内容確認
 * **ログ直接確認**: `grep` / `wc -l` コマンドによる通常ログ (`/var/log/SVztn/pepd.log`) および監査ログ (`/var/log/SVztn/pepd_audit.log`) の CEF ログ出力確認

---

## 2. 事前準備・前提条件の確認

試験を開始する前に、`controlplane` ノード上で Kubernetes クラスタおよび `pepd` サービスが正常に稼働していることを確認します。

```bash
# 1. Kubernetes クラスタの稼働確認
kubectl cluster-info
kubectl get nodes

# 2. pepd サービスの稼働確認(active (running) であること)
sudo systemctl status pepd --no-pager

# ⚠️トークンの生成は、「PEPD 導入試験」で実施している。トークンは1日で切れる設定なので、テスト開始時にアンインストールとインストールを実施してください。

# 3. 試験用の一時作業ディレクトリの作成
mkdir -p /tmp/pepd_manual_test
```

---

## 3. シナリオ1:設定ファイルおよび起動オプションの反映確認

設定ファイル(`pep-config.yaml`)および CLI 起動オプション(`--version`, `--help`, `--check-config`, `--config`, `--port`, `--log-file`, `--log-level`)が正しく動作・反映されることを確認します。

### 3.1 `--version` および `--help` オプションの確認
```bash
# バージョン番号 (0.8.0) が表示されることを確認
sudo /opt/SVztn/bin/pepd --version

# ヘルプメッセージ(起動オプション一覧)が表示されることを確認
sudo /opt/SVztn/bin/pepd --help
```

### 3.2 正常な設定ファイルに対する `--check-config` の確認
```bash
# "Configuration check passed successfully." と表示され、終了コードが 0 であることを確認
sudo /opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
echo "Exit Code: $?"
```

### 3.3 不正な設定ファイルに対する `--check-config` の拒否確認
```bash
# 1. 存在しないファイルを指定した場合(エラーメッセージが表示され、Exit Code が 1 となること)
sudo /opt/SVztn/bin/pepd --config /tmp/pepd_manual_test/non_existent.yaml --check-config
echo "Exit Code: $?"

# 2. default_action に不正値 ("invalid_action") を設定した場合(Exit Code が 1 となること)
sudo cp /opt/SVztn/share/pep-config.yaml /tmp/pepd_manual_test/invalid_action.yaml
sudo sed -i 's/default_action:.*/default_action: "invalid_action"/' /tmp/pepd_manual_test/invalid_action.yaml
sudo /opt/SVztn/bin/pepd --config /tmp/pepd_manual_test/invalid_action.yaml --check-config
echo "Exit Code: $?"

# 3. queue_max_size に不正値 (0) を設定した場合(Exit Code が 1 となること)
sudo cp /opt/SVztn/share/pep-config.yaml /tmp/pepd_manual_test/invalid_queue.yaml
sudo sed -i 's/queue_max_size:.*/queue_max_size: 0/' /tmp/pepd_manual_test/invalid_queue.yaml
sudo /opt/SVztn/bin/pepd --config /tmp/pepd_manual_test/invalid_queue.yaml --check-config
echo "Exit Code: $?"
```

### 3.4 カスタム設定ファイル(`--config`)による別ポート・別DB・別ログパスの反映確認
標準サービスを一時停止し、カスタム設定ファイル(ポート `18081`、一時DBパス、一時ログパス)で起動して反映を確認します。

```bash
# 1. 標準サービスの停止
sudo systemctl stop pepd

# 2. カスタム設定ファイルの作成(Port: 18081、DB・ログを /tmp/pepd_manual_test 配下に変更)
sudo cp /opt/SVztn/share/pep-config.yaml /tmp/pepd_manual_test/custom-config.yaml
sudo sed -i 's|port: 18080|port: 18081|g' /tmp/pepd_manual_test/custom-config.yaml
sudo sed -i 's|rule_db_path:.*|rule_db_path: "/tmp/pepd_manual_test/custom-authz.db"|g' /tmp/pepd_manual_test/custom-config.yaml
sudo sed -i 's|file_path:.*|file_path: "/tmp/pepd_manual_test/custom-pepd.log"|g' /tmp/pepd_manual_test/custom-config.yaml

# 変更した設定ファイルの内容を目視確認
sudo cat /tmp/pepd_manual_test/custom-config.yaml

# 3. カスタム設定ファイルを指定してバックグラウンド起動
sudo /opt/SVztn/bin/pepd --config /tmp/pepd_manual_test/custom-config.yaml &
CUSTOM_PID=$!
sleep 4

# 4. 指定したポート (18081) で API が応答することを確認(HTTP 200 および JSON 配列 [] が返ること)
curl -i http://127.0.0.1:18081/api/v1/rules

# 5. 指定したパスに DBファイル、通常ログ、監査ログ(_audit.log) が生成されていることを確認
ls -la /tmp/pepd_manual_test/custom-authz.db \
       /tmp/pepd_manual_test/custom-pepd.log \
       /tmp/pepd_manual_test/custom-pepd_audit.log

# 6. カスタム起動プロセスの停止
sudo kill -TERM ${CUSTOM_PID}
wait ${CUSTOM_PID} 2>/dev/null
```

### 3.5 CLI起動オプション(`--port`, `--log-file`, `--log-level`)による上書き反映確認
カスタム設定ファイル(ポート `18081`)に対し、CLI引数で `--port 18082` 等を指定して設定ファイルが上書きされることを確認します。

```bash
# 1. CLIオプションでポート(18082)とログ出力先を上書きして起動
sudo /opt/SVztn/bin/pepd \
  --config /tmp/pepd_manual_test/custom-config.yaml \
  --port 18082 \
  --log-file /tmp/pepd_manual_test/cli-override.log \
  --log-level debug &
CLI_PID=$!
sleep 4

# 2. 上書きしたポート (18082) で API が応答することを確認(HTTP 200)
curl -i http://127.0.0.1:18082/api/v1/rules

# 3. --log-file で指定したログファイル(および _audit.log)が生成されていることを確認
ls -la /tmp/pepd_manual_test/cli-override.log \
       /tmp/pepd_manual_test/cli-override_audit.log

# 4. プロセスを停止し、一時ファイルを削除して標準サービスを再開
sudo kill -TERM ${CLI_PID}
wait ${CLI_PID} 2>/dev/null
sudo rm -rf /tmp/pepd_manual_test
sudo systemctl start pepd
sleep 3
sudo systemctl status pepd --no-pager
```

---

## 4. シナリオ2:正常系ライフサイクルA(作成 ➔ 取得・一覧・検証 ➔ 手動取消 `REVOKED`)

認可ルールの作成から適用、単一取得・一覧取得、適用前検証(Dry-run)、手動取消(`REVOKED`)までの一連のライフサイクルとログ出力を確認します。

### 4.1 初期状態(Cilium デフォルトポリシー)の確認
```bash
# Kubernetes 上に pepd-default-policy (CCNP) が存在し、VALID が True であること、および managed-by: pepd ラベルと spec が設定されていることを確認
kubectl get ccnp pepd-default-policy
kubectl get ccnp pepd-default-policy -o yaml
```

### 4.2 基本ルール作成(Ingress / IPv4 / TCP / Port 443)と4点突合確認
```bash
# 1. 有効期限(1時間後)の生成と POST /api/v1/rules の実行
TIME_END_1=$(date -u -d "+1 hour" +"%Y-%m-%dT%H:%M:%SZ")
echo "Target time_end: ${TIME_END_1}"

curl -i -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s2-001\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${TIME_END_1}\",
    \"source\": {\"ip_cidrs\": [\"10.10.0.0/16\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.10.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 443,
    \"target_platform\": \"cilium\",
    \"platform_extensions\": {}
  }"
```
> **確認**: `HTTP/1.1 202 Accepted` が返却され、`status: "ACCEPTED"` と `rule_id` が含まれること。

続けて、作成されたルールの `rule_id` を環境変数 `RULE_ID_1` にセットし、**(1)API、(2)SQLite、(3)Cilium、(4)ログ** を確認します。

```bash
# 作成した rule_id を DB から取得して変数に格納(または上のレスポンスの rule_id を直接代入)
RULE_ID_1=$(sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id FROM rule_resources WHERE request_id='req-manual-s2-001'\").fetchone()[0])")
echo "RULE_ID_1=${RULE_ID_1}"

# (1) API経由の確認(状態取得・単一取得・一覧取得)
# 状態取得: HTTP 200 OK で status が "APPLIED" であること
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1}/status ; echo ""

# 単一取得: HTTP 200 OK で登録したパラメータ (10.10.0.0/16, port: 443 等) が一致すること
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1} ; echo ""

# 一覧取得: HTTP 200 OK で配列内に RULE_ID_1 が含まれること
curl -i "http://127.0.0.1:18080/api/v1/rules?status=APPLIED&target_platform=cilium" ; echo ""

# (2) SQLite コマンド直接確認(status が APPLIED であること)
sudo /opt/SVztn/.venv/bin/python -c "
import sqlite3
conn = sqlite3.connect('/opt/SVztn/var/pepd-authz.db')
for row in conn.execute(\"SELECT request_id, rule_id, direction, protocol, port, status, time_end FROM rule_resources WHERE rule_id='${RULE_ID_1}'\"):
    print(row)
"

# (3) Cilium (kubectl) 直接確認(pepd-rule-<RULE_ID_1> が存在し、fromCIDR: 10.10.0.0/16, port: "443" があること)
kubectl get ccnp pepd-rule-${RULE_ID_1} -o yaml

# (4) ログ (grep) 直接確認
# 監査ログに PEPD-1000 (RuleCreateAccepted) と PEPD-1100 (RuleApplyCompleted) が出力されていること
sudo grep "req-manual-s2-001" /var/log/SVztn/pepd_audit.log

# 通常ログに PEPD-1100 (RuleApplyCompleted) が出力されていること
sudo grep "req-manual-s2-001" /var/log/SVztn/pepd.log
```

### 4.3 バリエーションルール作成(Egress / IPv6 / 複数CIDR / UDP)と取得・一覧確認
```bash
# 1. Egress / IPv6 / 複数CIDR ルールの作成
curl -i -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s2-002\",
    \"direction\": \"egress\",
    \"action\": \"allow\",
    \"time_end\": \"${TIME_END_1}\",
    \"source\": {\"ip_cidrs\": [\"10.0.0.0/8\", \"192.168.1.1/32\"]},
    \"destination\": {\"ip_cidrs\": [\"2001:db8::/32\"]},
    \"protocol\": \"udp\",
    \"port\": 53,
    \"target_platform\": \"cilium\"
  }" ; echo ""

sleep 2
RULE_ID_2=$(sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id FROM rule_resources WHERE request_id='req-manual-s2-002'\").fetchone()[0])")
echo "RULE_ID_2=${RULE_ID_2}"

# 2. 単一取得および一覧取得での確認
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_2} ; echo ""
curl -i "http://127.0.0.1:18080/api/v1/rules?page=1&page_size=10" ; echo ""

# 3. Cilium 上の Egress / IPv6 マニフェスト確認(toCIDR に 2001:db8::/32 が設定されていること)
kubectl get ccnp pepd-rule-${RULE_ID_2} -o yaml

# 4. ログ確認
sudo grep "req-manual-s2-002" /var/log/SVztn/pepd_audit.log
```

### 4.4 適用前検証(`POST /api/v1/rules/validate`)と監査ログ非出力の確認
```bash
# 1. 実行前の監査ログ行数を確認
sudo wc -l /var/log/SVztn/pepd_audit.log

# 2. POST /api/v1/rules/validate (Dry-run) の実行(HTTP 200 OK で "valid": true, "errors": [] が返ること)
curl -i -X POST http://127.0.0.1:18080/api/v1/rules/validate \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-validate-001\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${TIME_END_1}\",
    \"source\": {\"ip_cidrs\": [\"10.20.0.0/16\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.20.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 8080,
    \"target_platform\": \"cilium\"
  }" ; echo ""

# 3. DB に保存されていないこと(0件)、Cilium に作成されていないこと、監査ログの行数が増えていないことを確認
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print('DB Count:', conn.execute(\"SELECT COUNT(*) FROM rule_resources WHERE request_id='req-manual-validate-001'\").fetchone()[0])"
kubectl get ccnp
sudo wc -l /var/log/SVztn/pepd_audit.log
```

### 4.5 認可ルールの手動取消(`DELETE /api/v1/rules/{rule_id}`)と `REVOKED` 遷移確認
```bash
# 1. RULE_ID_1 の取消要求(HTTP 202 Accepted が返ること)
curl -i -X DELETE http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1} ; echo ""
sleep 2

# 2. (1) API経由確認(状態取得・単一取得・一覧取得すべてで status が "REVOKED" であること)
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1}/status ; echo ""
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1} ; echo ""
curl -i "http://127.0.0.1:18080/api/v1/rules?status=REVOKED" ; echo ""

# 3. (2) SQLite 直接確認(status が REVOKED に更新されていること)
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id, status, updated_at FROM rule_resources WHERE rule_id='${RULE_ID_1}'\").fetchall())"

# 4. (3) Cilium 直接確認(pepd-rule-<RULE_ID_1> が削除され NotFound となること)
kubectl get ccnp pepd-rule-${RULE_ID_1}

# 5. (4) ログ直接確認(監査ログに PEPD-2000 と PEPD-2100 [action=DELETE status=REVOKED actor=api_client] が出力されていること)
sudo grep "${RULE_ID_1}" /var/log/SVztn/pepd_audit.log
sudo grep "${RULE_ID_1}" /var/log/SVztn/pepd.log
```

### 4.6 取消済み(`REVOKED`)ルールに対する再取消時のスキップ確認
```bash
# 1. 既に REVOKED の RULE_ID_1 に対して再度 DELETE を実行(API受付は 202 Accepted となること)
curl -i -X DELETE http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1} ; echo ""
sleep 2

# 2. ステータスが REVOKED のまま維持され、監査ログで PEPD-2000 は記録されるが 2回目の PEPD-2100(重複削除)は出力されないことを確認
curl -s http://127.0.0.1:18080/api/v1/rules/${RULE_ID_1}/status ; echo ""
sudo grep "${RULE_ID_1}" /var/log/SVztn/pepd_audit.log

# (後片付け)RULE_ID_2 も削除しておく
curl -s -X DELETE http://127.0.0.1:18080/api/v1/rules/${RULE_ID_2} > /dev/null
```

---

## 5. シナリオ3:正常系ライフサイクルB(作成 ➔ 有効期限延長 `PATCH` ➔ 自動期限切れ `EXPIRED`)

短期ルールの作成後、`PATCH /api/v1/rules/{rule_id}/expiry` で有効期限を延長し、旧期限では失効せず、延長後の新期限到来時に自動的に `EXPIRED` へ遷移して Cilium からルールが削除されることを確認します。

### 5.1 短期ルールの作成と有効期限延長(`PATCH`)の実行
※ 以下のブロックは時間経過(15秒後→35秒後)を伴うため、**1ブロックまとめてコピー&ペーストして実行**してください。

```bash
# 1. 初期有効期限を「15秒後」、延長後の有効期限を「35秒後」としてルール作成
INIT_END=$(date -u -d "+15 seconds" +"%Y-%m-%dT%H:%M:%SZ")
EXT_END=$(date -u -d "+35 seconds" +"%Y-%m-%dT%H:%M:%SZ")
echo "初期期限(15秒後): ${INIT_END} / 延長期限(35秒後): ${EXT_END}"

curl -s -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s3-expiry\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${INIT_END}\",
    \"source\": {\"ip_cidrs\": [\"172.16.0.0/12\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.30.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 8443,
    \"target_platform\": \"cilium\"
  }" ; echo ""

sleep 2
RULE_ID_EXP=$(sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id FROM rule_resources WHERE request_id='req-manual-s3-expiry'\").fetchone()[0])")
echo "RULE_ID_EXP=${RULE_ID_EXP}"

# 2. 直ちに PATCH /api/v1/rules/{id}/expiry で有効期限を「35秒後」に延長(HTTP 202 Accepted)
curl -i -X PATCH http://127.0.0.1:18080/api/v1/rules/${RULE_ID_EXP}/expiry \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s3-patch\",
    \"time_end\": \"${EXT_END}\"
  }" ; echo ""

# 3. 単一取得・一覧取得・SQLite で time_end が延長後の日時 (${EXT_END}) に更新されていることを確認
curl -s http://127.0.0.1:18080/api/v1/rules/${RULE_ID_EXP} ; echo ""
curl -s "http://127.0.0.1:18080/api/v1/rules?status=APPLIED" ; echo ""
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id, status, time_end FROM rule_resources WHERE rule_id='${RULE_ID_EXP}'\").fetchall())"

# 4. 旧期限(15秒後)を過ぎた時点(作成から18秒後)で、まだ APPLIED であり Cilium CCNP が残っていることを確認
sleep 16
echo "=== 旧期限通過時点 (約18秒経過) の状態確認 ==="
curl -s http://127.0.0.1:18080/api/v1/rules/${RULE_ID_EXP}/status ; echo ""
kubectl get ccnp pepd-rule-${RULE_ID_EXP}
```

### 5.2 新有効期限到来後(35秒経過後)の自動失効(`EXPIRED`)確認
上の実行からさらに約20秒待機し、新有効期限(`EXT_END`)を過ぎた後の状態を確認します。

```bash
sleep 20
echo "=== 新期限到来後 (約38秒経過) の状態確認 ==="

# 1. (1) API経由確認(状態取得・単一取得・一覧取得 ?status=EXPIRED のすべてで status が "EXPIRED" であること)
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_EXP}/status ; echo ""
curl -i http://127.0.0.1:18080/api/v1/rules/${RULE_ID_EXP} ; echo ""
curl -i "http://127.0.0.1:18080/api/v1/rules?status=EXPIRED" ; echo ""

# 2. (2) SQLite 直接確認(status が EXPIRED に自動更新されていること)
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id, status, time_end, updated_at FROM rule_resources WHERE rule_id='${RULE_ID_EXP}'\").fetchall())"

# 3. (3) Cilium 直接確認(pepd-rule-<RULE_ID_EXP> が自動削除され NotFound となること)
kubectl get ccnp pepd-rule-${RULE_ID_EXP}

# 4. (4) ログ直接確認
# ・PATCH 時の PEPD-3000 (RuleUpdateExpiryAccepted, request_id=req-manual-s3-patch) が出力されていること
# ・自動失効時の PEPD-2100 (RuleDeleteCompleted, action=EXPIRE status=EXPIRED actor=system_timer) が出力されていること
sudo grep "${RULE_ID_EXP}" /var/log/SVztn/pepd_audit.log
sudo grep "${RULE_ID_EXP}" /var/log/SVztn/pepd.log
```

---

## 6. シナリオ4:異常系(要求拒否・エラーログ網羅・DB/Cilium非汚染確認)

不正なパラメータや存在しないリソースIDを指定した際に、適切な HTTP エラーコード(`400` / `404`)で拒否され、DB・Cilium に不正なデータが混入せず、仕様通りの監査ログが出力されることを確認します。

### 6.1 テスト用ベースルールの作成
```bash
FUTURE_END=$(date -u -d "+1 hour" +"%Y-%m-%dT%H:%M:%SZ")
curl -s -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s4-base\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${FUTURE_END}\",
    \"source\": {\"ip_cidrs\": [\"10.40.0.0/16\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.40.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 443,
    \"target_platform\": \"cilium\"
  }" ; echo ""
sleep 2
BASE_RULE_ID=$(sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id FROM rule_resources WHERE request_id='req-manual-s4-base'\").fetchone()[0])")
echo "BASE_RULE_ID=${BASE_RULE_ID}"
```

### 6.2 ルール作成の異常系(`POST /api/v1/rules` ➔ `PEPD-1001` & DB一意制約確認)
```bash
# 1. 過去の日時を指定した場合(HTTP 400 E1001_INVALID_ARGUMENT が返ること)
curl -i -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d '{
    "request_id": "req-manual-s4-bad-time",
    "direction": "ingress",
    "action": "allow",
    "time_end": "2020-01-01T00:00:00Z",
    "source": {"ip_cidrs": ["10.0.0.0/8"]},
    "destination": {"ip_cidrs": ["192.168.1.0/24"]},
    "protocol": "tcp",
    "port": 443,
    "target_platform": "cilium"
  }' ; echo ""

# 2. 不正な direction ("invalid_dir") を指定した場合(HTTP 400 E1001_INVALID_ARGUMENT が返ること)
curl -i -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s4-bad-dir\",
    \"direction\": \"invalid_dir\",
    \"action\": \"allow\",
    \"time_end\": \"${FUTURE_END}\",
    \"source\": {\"ip_cidrs\": [\"10.0.0.0/8\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.1.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 443,
    \"target_platform\": \"cilium\"
  }" ; echo ""

# 3. 監査ログに PEPD-1001 (RuleCreateRejected, result=FAILURE) が出力され、DB には保存されていないことを確認
sudo grep "req-manual-s4-bad-" /var/log/SVztn/pepd_audit.log
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print('Bad Records Count:', conn.execute(\"SELECT COUNT(*) FROM rule_resources WHERE request_id LIKE 'req-manual-s4-bad-%'\").fetchone()[0])"

# 4. 登録済み request_id ("req-manual-s4-base") を重複送信した場合、DB の PRIMARY KEY 制約により既存ルールが上書き・破壊されないことを確認
curl -s -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s4-base\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${FUTURE_END}\",
    \"source\": {\"ip_cidrs\": [\"10.99.0.0/16\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.99.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 9999,
    \"target_platform\": \"cilium\"
  }" ; echo ""
sleep 2
# 元の port=443 のレコード1件のみが維持されていることを確認
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT request_id, rule_id, port, status FROM rule_resources WHERE request_id='req-manual-s4-base'\").fetchall())"
```

### 6.3 ルール取消の異常系(`DELETE /api/v1/rules/{id}` ➔ `PEPD-2001` / `PEPD-2004`)
```bash
# 1. UUID形式ではない不正な rule_id を指定(HTTP 400 E1001_INVALID_ARGUMENT)
curl -i -X DELETE http://127.0.0.1:18080/api/v1/rules/invalid-rule-id-999 ; echo ""

# 2. 存在しない未登録の UUID を指定(HTTP 404 E1004_RULE_NOT_FOUND)
curl -i -X DELETE http://127.0.0.1:18080/api/v1/rules/00000000-0000-0000-0000-000000000404 ; echo ""

# 3. 監査ログに PEPD-2001 (RuleDeleteRejected) および PEPD-2004 (RuleDeleteNotFound) が出力されていることを確認
sudo grep -E "PEPD-2001|PEPD-2004" /var/log/SVztn/pepd_audit.log
```

### 6.4 有効期限更新の異常系(`PATCH /api/v1/rules/{id}/expiry` ➔ `PEPD-3001` / `PEPD-3004`)
```bash
# 1. 現在の time_end と同じ日時(延長なし)を指定(HTTP 400 E1001_INVALID_ARGUMENT: "time_end must be extended")
curl -i -X PATCH http://127.0.0.1:18080/api/v1/rules/${BASE_RULE_ID}/expiry \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s4-patch-3001\",
    \"time_end\": \"${FUTURE_END}\"
  }" ; echo ""

# 2. 存在しない未登録の UUID を指定(HTTP 404 E1004_RULE_NOT_FOUND)
EXT_FUTURE=$(date -u -d "+2 hours" +"%Y-%m-%dT%H:%M:%SZ")
curl -i -X PATCH http://127.0.0.1:18080/api/v1/rules/00000000-0000-0000-0000-000000000404/expiry \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s4-patch-3004\",
    \"time_end\": \"${EXT_FUTURE}\"
  }" ; echo ""

# 3. 監査ログに PEPD-3001 (RuleUpdateExpiryRejected) および PEPD-3004 (RuleUpdateExpiryNotFound) が出力されていることを確認
sudo grep -E "PEPD-3001|PEPD-3004" /var/log/SVztn/pepd_audit.log
```

### 6.5 参照系API(`GET`)の異常系と監査ログ非出力確認
```bash
# 1. 実行前の監査ログ行数を確認
sudo wc -l /var/log/SVztn/pepd_audit.log

# 2. 単一取得・状態取得・一覧取得の異常系リクエストを実行(400 / 404 が返ること)
curl -i http://127.0.0.1:18080/api/v1/rules/invalid-uuid ; echo ""
curl -i http://127.0.0.1:18080/api/v1/rules/00000000-0000-0000-0000-000000000404 ; echo ""
curl -i http://127.0.0.1:18080/api/v1/rules/00000000-0000-0000-0000-000000000404/status ; echo ""
curl -i "http://127.0.0.1:18080/api/v1/rules?page=0" ; echo ""

# 3. 実行後の監査ログ行数が増えていない(参照系では監査ログが出力されない)ことを確認
sudo wc -l /var/log/SVztn/pepd_audit.log

# (後片付け)ベースルールを削除
curl -s -X DELETE http://127.0.0.1:18080/api/v1/rules/${BASE_RULE_ID} > /dev/null
```

---

## 7. シナリオ5:基盤適用失敗時の異常遷移(`FAILED` 状態とエラーログ `PEPD-1101` 確認)

クレデンシャル(トークンファイル)を一時的に無効化した状態でルール作成を行い、Kubernetes API への適用が失敗した際にステータスが `FAILED` に遷移し、通常ログおよび監査ログに `PEPD-1101`(`RuleApplyFailed`)が出力されることを確認します。

```bash
# 1. クレデンシャルファイルをバックアップし、一時的に不正なトークンを書き込む
sudo cp -p /opt/SVztn/share/credentials/cilium-token /opt/SVztn/share/credentials/cilium-token.bak
echo "invalid-token-for-failure-test" | sudo tee /opt/SVztn/share/credentials/cilium-token > /dev/null

# 2. ルール作成を実行(API受付自体は 202 Accepted となること)
FUTURE_END=$(date -u -d "+1 hour" +"%Y-%m-%dT%H:%M:%SZ")
curl -i -X POST http://127.0.0.1:18080/api/v1/rules \
  -H "Content-Type: application/json" \
  -d "{
    \"request_id\": \"req-manual-s5-failed\",
    \"direction\": \"ingress\",
    \"action\": \"allow\",
    \"time_end\": \"${FUTURE_END}\",
    \"source\": {\"ip_cidrs\": [\"10.50.0.0/16\"]},
    \"destination\": {\"ip_cidrs\": [\"192.168.50.0/24\"]},
    \"protocol\": \"tcp\",
    \"port\": 443,
    \"target_platform\": \"cilium\"
  }" ; echo ""

sleep 3

# 3. ただちにクレデンシャルファイルを正常な状態に復元する【重要】
sudo mv -f /opt/SVztn/share/credentials/cilium-token.bak /opt/SVztn/share/credentials/cilium-token
sudo chmod 0600 /opt/SVztn/share/credentials/cilium-token

# 4. 作成したルールの rule_id を取得
FAIL_RULE_ID=$(sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT rule_id FROM rule_resources WHERE request_id='req-manual-s5-failed'\").fetchone()[0])")
echo "FAIL_RULE_ID=${FAIL_RULE_ID}"

# 5. (1) API経由確認(状態取得・単一取得・一覧取得 ?status=FAILED のすべてで status が "FAILED" であること)
curl -i http://127.0.0.1:18080/api/v1/rules/${FAIL_RULE_ID}/status ; echo ""
curl -i http://127.0.0.1:18080/api/v1/rules/${FAIL_RULE_ID} ; echo ""
curl -i "http://127.0.0.1:18080/api/v1/rules?status=FAILED" ; echo ""

# 6. (2) SQLite 直接確認(status が FAILED になっていること)
sudo /opt/SVztn/.venv/bin/python -c "import sqlite3; conn=sqlite3.connect('/opt/SVztn/var/pepd-authz.db'); print(conn.execute(\"SELECT request_id, rule_id, status FROM rule_resources WHERE rule_id='${FAIL_RULE_ID}'\").fetchall())"

# 7. (3) Cilium 直接確認(適用失敗のため pepd-rule-<FAIL_RULE_ID> が存在しないこと)
kubectl get ccnp pepd-rule-${FAIL_RULE_ID}

# 8. (4) ログ直接確認(監査ログ・通常ログの双方に PEPD-1101 [RuleApplyFailed, status=FAILED] が出力されていること)
sudo grep "req-manual-s5-failed" /var/log/SVztn/pepd_audit.log
sudo grep "req-manual-s5-failed" /var/log/SVztn/pepd.log
```

---

## 8. 試験完了時の提出物(エビデンス)
試験実施者は、以下のコンソール出力ログをすべてテキストファイル等に保存して提出してください。
1. 手順2(事前準備確認)の実行ログ
2. 手順3(シナリオ1:設定ファイルおよび起動オプション確認 `3.1`～`3.5`)の実行ログ
3. 手順4(シナリオ2:正常系ライフサイクルA `4.1`～`4.6` の API・SQLite・`kubectl`・`grep` 出力すべて)
4. 手順5(シナリオ3:正常系ライフサイクルB `5.1`～`5.2` の API・SQLite・`kubectl`・`grep` 出力すべて)
5. 手順6(シナリオ4:異常系確認 `6.1`～`6.5` の API・SQLite・`grep` 出力すべて)
6. 手順7(シナリオ5:基盤適用失敗時の異常遷移確認の API・SQLite・`kubectl`・`grep` 出力すべて)

