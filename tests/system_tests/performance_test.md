# PEPD 総合テスト:性能試験 実施指示書

## 1. 試験概要・目的

本試験では、AlmaLinux 9.6 (`controlplane` ノード) 上で稼働する `pepd` に対し、性能試験スクリプト(`performance_test.sh`)を用いて以下の性能特性およびリソース使用状況(CPU / メモリ / Disk I/O / ネットワーク I/O)を測定・評価します。

1. **基本性能測定(フェーズ1)**: 毎回環境をクリーンアップ(`-clean-cilium`)した状態で、シナリオ1〜4を個別に実行した際の基本性能測定

2. **負荷パラメータ変動測定(フェーズ2)**: 投入件数(`-count`)および同時並列数(`-concurrency`)を段階的に変化させた際の、API返却・DB反映・Cilium適用完了時間の推移測定

3. **連続実行・ルール蓄積時測定(フェーズ3)**: クリーンアップを最初の1回のみとし、シナリオ2を繰り返し実行してデータベースおよびシステムにルール履歴・負荷が蓄積していった場合の性能推移測定

4. **別マシン(リモート)負荷実行時の測定(オプション)**: サーバー側で `-only-monitor`、クライアント側で `-disable-monitor` を使用した分離測定

## 2. ⚠️ 試験実施前の重要注意事項

### 2.1 トークンの生成

トークンの生成は、「PEPD 導入試験」で実施している。トークンは1日で切れる設定なので、テスト開始時にアンインストールとインストールを実施してください。

### 2.2 `queue_max_size` の上限に関する注意

`performance_test.sh` の `-count` オプションで指定するルール件数(および未処理のままキューに滞留するジョブ数+有効期限切れ待ちの `EXPIRE` ジョブ数)が、設定ファイル `/opt/SVztn/share/pep-config.yaml` の `runtime.queue_max_size` を超えると、キュー満杯エラー(`E9002_QUEUE_FULL` / HTTP 500 `PEPD-1999`)が発生します。

```
# /opt/SVztn/share/pep-config.yaml
runtime:
  rule_db_path: "/opt/SVztn/var/pepd-authz.db"
  worker_threads: 4
  default_action: "deny"
  queue_max_size: 10000   # <-- デフォルトは 10000

```

* **`-count` オプションには、原則として `queue_max_size` を超えない値を指定してください。**
  (※ 1件のルールが `APPLIED` になると、有効期限切れ待ちの `EXPIRE` ジョブが1件キューに保持されます。連続してテストを繰り返す場合や、10,000件以上のテストを行う場合は、累積件数が `queue_max_size` を超えないよう注意してください。)

* **`queue_max_size` を超える件数をテストする場合、または連続実行で上限に達する場合は、必ずテスト開始前に `/opt/SVztn/share/pep-config.yaml` の `queue_max_size` を大きな値(例:`50000`)に修正し、`pepd` を再起動してください。**

```
# queue_max_size を変更する場合の手順例(例: 50000 に変更)
sudo sed -i 's/queue_max_size:.*/queue_max_size: 50000/' /opt/SVztn/share/pep-config.yaml
sudo /opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
sudo systemctl restart pepd

```

### 2.3 各ステップ終了後のログ・エラー確認観点(毎回必須)

各テストステップ(各コマンド実行)が完了するごとに、**必ず以下の確認コマンドを実行し、エラーログが出力されていないこと(エラー該当行が0件であること)を確認してから次のステップへ進んでください。**
(※ デーモン起動時や正常動作時には `pepd.log` に初期化ログや通常イベントログが出力され、`pepd_audit.log` に `result=SUCCESS` の監査ログが出力されるため、ログファイル自体は空にはなりません。確認対象はあくまで「エラー・失敗ログが0件であること」です。)

#### 【確認観点】

1. **スクリプトのコンソール出力に `[ERROR]` が1件も表示されていないこと**

   * API レスポンス異常(HTTP 202/200 以外)、SQLite のステータス不一致、Cilium CCNP (`CiliumClusterwideNetworkPolicy`) の欠損・削除漏れがないこと。

2. **通常ログ (`/var/log/SVztn/pepd.log`) に失敗・エラーログが出力されていないこと**

   * `PEPD-1101`(`RuleApplyFailed`:Cilium適用失敗)や `PEPD-2101`(`RuleDeleteFailed`:Cilium削除失敗)、および `severity=9`(ERROR)が出力されていないこと。

3. **監査ログ (`/var/log/SVztn/pepd_audit.log`) に異常終了・拒否ログが出力されていないこと**

   * `result=FAILURE` や `PEPD-1999` / `PEPD-2999` / `PEPD-3999`(内部エラー)、`PEPD-1001`(バリデーションエラー)、`PEPD-2004`(削除対象未検出)が出力されていないこと。

4. **systemd ジャーナルログに Python 例外(Traceback)や プロセス異常終了(OOM Killer等)がないこと**

#### 【各ステップ終了後の共通確認コマンド】

```
# 1. 通常ログのエラー確認(エラー該当行が何も出力されないこと=0件であること)
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE|ERROR" /var/log/SVztn/pepd.log

# 2. 監査ログの失敗確認(失敗該当行が何も出力されないこと=0件であること)
sudo grep -E "result=FAILURE|PEPD-1999|PEPD-2999|PEPD-3999|PEPD-1101|PEPD-2101" /var/log/SVztn/pepd_audit.log

# 3. systemd サービスの状態および直近の致命的エラー確認
sudo systemctl status pepd --no-pager
sudo journalctl -u pepd -p err --no-pager | tail -n 20

```

*(※ `./performance_test.sh -clean-cilium` を実行すると、Cilium CCNP 全削除・DB初期化とあわせて `pepd.log` および `pepd_audit.log` も自動的にクリアされた上で `pepd` が再起動されます。)*

## 3. 事前準備

```
# 1. スクリプトへの実行権限付与とヘルプ・シナリオ一覧の確認
chmod +x ./performance_test.sh
./performance_test.sh -list

# 2. 試験開始前に過去ログをクリア(または各ステップの -clean-cilium で自動クリア)
sudo truncate -s 0 /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

## 4. フェーズ1:毎回 `-clean-cilium` を実施し、シナリオごとに性能を測定する

各シナリオが互いに影響を与えないよう、**毎回 `-clean-cilium` で Cilium のルール全削除・DB初期化・ログ初期化・PEPD再起動を行ってから**、シナリオ1〜4を順番に実行して結果を記録します。

### Step 1-1:シナリオ1(単一ルールのライフサイクル基本レイテンシ計測)

```
# 1. 環境のクリーンアップと pepd 再起動
./performance_test.sh -clean-cilium

# 2. シナリオ1の実行(10回反復による ①API返却 / ②DB反映 / ③Cilium適用 / GET / validate / PATCH / DELETE の計測)
./performance_test.sh -scenario 1 -count 10

# 3. ステップ終了後のエラーログ確認(出力が0件であること)
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

### Step 1-2:シナリオ2(連続・並行作成時の区間別遅延および一括取消性能計測)

```
# 1. 環境のクリーンアップと pepd 再起動
./performance_test.sh -clean-cilium

# 2. シナリオ2の実行(基本50件、10件ステップ、10並列)
./performance_test.sh -scenario 2 -count 50 -step 10 -concurrency 10

# 3. ステップ終了後のエラーログ確認(出力が0件であること)
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

### Step 1-3:シナリオ3(複数ルール保持状態での一覧取得・単一取得・期限延長性能計測)

```
# 1. 環境のクリーンアップと pepd 再起動
./performance_test.sh -clean-cilium

# 2. シナリオ3の実行(50件保持状態での GET / PATCH 性能計測)
./performance_test.sh -scenario 3 -count 50

# 3. ステップ終了後のエラーログ確認(出力が0件であること)
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

### Step 1-4:シナリオ4(同時有効期限切れ `EXPIRED` 一斉発火時の処理性能計測)

```
# 1. 環境のクリーンアップと pepd 再起動
./performance_test.sh -clean-cilium

# 2. シナリオ4の実行(50件同時期限切れによる自動削除スループット計測)
./performance_test.sh -scenario 4 -count 50

# 3. ステップ終了後のエラーログ確認(出力が0件であること)
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

## 5. フェーズ2:シナリオ2のパラメータを変更しながら性能特性を測定する

各パターンの前に `-clean-cilium` を実行し、**投入件数(`-count`)・表示ステップ(`-step`)・同時並列数(`-concurrency`)** を変更しながら、キュー滞留(DB反映待ち・Cilium適用完了時間)や API 返却時間がどのように変化するかを測定します。

### 推奨測定パターン一覧

| パターン | 目的・検証内容 | `-count` (総件数) | `-step` (区間幅) | `-concurrency` (並列数) | 
| ----- | ----- | ----- | ----- | ----- | 
| **パターンA(小規模・低並列)** | キュー滞留がほぼ起きない緩やかな投入時のベースライン確認 | `50` | `10` | `2` | 
| **パターンB(中規模・標準並列)** | 標準的なバースト投入(100件・10並列)での適用遅延の伸びを確認 | `100` | `20` | `10` | 
| **パターンC(中規模・高並列)** | 同一件数(100件)で同時接続数を30並列に上げた際の **API返却時間(ms)** の変化を確認 | `100` | `20` | `30` | 
| **パターンD(大規模・高負荷)** | 500件連続投入時の区間ごと(100件ごと)の遅延増加と Cilium/K8s の CPU・メモリピークを確認 | `500` | `100` | `20` | 
| **パターンE(超大規模・限界確認)** | 1,000件(または環境に応じ 2,000件)投入時のスループットとリソース上限を確認 | `1000` | `200` | `20` | 

### 実行手順

```
# --- パターンA: 50件 / 10件ステップ / 2並列 ---
./performance_test.sh -clean-cilium
./performance_test.sh -scenario 2 -count 50 -step 10 -concurrency 2
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

# --- パターンB: 100件 / 20件ステップ / 10並列 ---
./performance_test.sh -clean-cilium
./performance_test.sh -scenario 2 -count 100 -step 20 -concurrency 10
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

# --- パターンC: 100件 / 20件ステップ / 30並列(高並列時のAPI応答確認) ---
./performance_test.sh -clean-cilium
./performance_test.sh -scenario 2 -count 100 -step 20 -concurrency 30
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

# --- パターンD: 500件 / 100件ステップ / 20並列 ---
./performance_test.sh -clean-cilium
./performance_test.sh -scenario 2 -count 500 -step 100 -concurrency 20
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

# --- パターンE: 1000件 / 200件ステップ / 20並列 ---
./performance_test.sh -clean-cilium
./performance_test.sh -scenario 2 -count 1000 -step 200 -concurrency 20
sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log

```

## 6. フェーズ3:最初に1回だけ `-clean-cilium` を実施し、シナリオ2を繰り返し実行する(累積負荷テスト)

最初に1回だけ `-clean-cilium` を実行し、その後は **`-clean-cilium` を挟まずにシナリオ2を連続で5回繰り返します**。
SQLite の `rule_resources` テーブルにレコード履歴が蓄積し、かつインメモリキューに有効期限切れ待ち(`EXPIRE`)のエントリが増え続けた状態において、1回目〜5回目で処理速度やメモリ使用量(`pepd-backend` / `cilium-agent` の最大RSS)に劣化やメモリリークがないかを確認します。

```
# 1. 最初の1回のみクリーンアップを実施
./performance_test.sh -clean-cilium

# 2. クリーンアップを行わずにシナリオ2(100件 / 20件ステップ / 10並列)を5回連続実行
for run in 1 2 3 4 5; do
    echo ""
    echo "######################################################################"
    echo " 累積テスト 第 ${run} 回目 (累積レコード数: $((run * 100)) 件)"
    echo "######################################################################"
    ./performance_test.sh -scenario 2 -count 100 -step 20 -concurrency 10

    # 各回終了時の DB 総レコード数と Cilium CCNP 残存数を確認
    sudo /opt/SVztn/.venv/bin/python -c "
import sqlite3
conn = sqlite3.connect('/opt/SVztn/var/pepd-authz.db')
print('  [確認] 現在のSQLite総レコード数:', conn.execute('SELECT COUNT(*) FROM rule_resources;').fetchone()[0])
"
    # エラーログ確認
    sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log || echo "  [確認] エラーログなし (OK)"
done

```

#### 【フェーズ3の評価ポイント】

* 第1回目(1〜100件目)から第5回目(401〜500件目)にかけて、`API返却(ms)`、`DB反映(s)`、`Cilium適用完了(s)` の数値に大幅な悪化がないこと。

* リソース使用状況サマリにおいて、`pepd-backend(uvicorn)` や `pepd-frontend(gunicorn)` の `最大RSS(MB)` が異常に肥大化し続けていないこと。

## 7. (補足)別マシンから負荷を実行する場合の手順

負荷生成クライアントを別マシンに分離して測定する場合は、以下の手順で実施します。

1. **`controlplane`(PEPD稼働サーバー)側**でモニターのみを起動します:

   ```
   ./performance_test.sh -clean-cilium
   ./performance_test.sh -only-monitor
   
   ```

2. **別マシン(負荷生成クライアント)側**で `-disable-monitor` と `-target` を指定してシナリオを実行します:

   ```
   ./performance_test.sh -scenario 2 -count 500 -step 100 -concurrency 20 -disable-monitor -target http://<controlplaneのIPアドレス>:18080
   
   ```

3. 測定完了後、`controlplane` 側で `Ctrl+C` を押してモニターを停止し、出力されたシステム情報・リソースピーク集計表と、エラーログがないことを確認します:

   ```
   sudo grep -E "PEPD-1101|PEPD-2101|FAILURE" /var/log/SVztn/pepd.log /var/log/SVztn/pepd_audit.log
   
   ```

## 8. 試験完了時の提出物(エビデンス)

試験終了後、以下のデータ一式をエビデンスとして回収・提出してください。

1. フェーズ1〜3の各コンソール出力全文(測定結果の固定フォーマット表およびリソース使用状況サマリを含む)

2. 各ステップ実行後に 作成された `./perf_results_YYYYMMDD_HHMMSS/` ディレクトリ一式

   * `system_info.txt`(測定対象システム情報)

   * `process_metrics_1s.csv`(1秒周期のプロセス別 CPU / メモリ / Disk I/O 記録)

   * `network_metrics_1s.csv`(1秒周期のインターフェース別 ネットワーク I/O 記録)

   * `disk_metrics_1s.csv`(1秒周期のブロックデバイス別 Disk I/O 記録)

3. 各ステップ後のエラーログ確認コマンドの実行結果(エラー該当行が0件であることの証跡)

