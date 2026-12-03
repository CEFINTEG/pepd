
# Policy Enforcement Point Daemon

Policy Enforcement Point Daemon(以降`pepd`とする)は、各Super Clusterが動作するOS環境上で動作するデーモンプログラムである。
本ドキュメントでは、OSパッケージ(RPMパッケージを想定)から導入することを想定に、導入手順を記載する。

## 導入手順

### ファイル配置パス

本ドキュメントで定義する`pepd`の主要ファイル配置パスを以下に示す。

|種別|配置先パス|備考|
|---|---|---|
|実行ファイル|`/opt/SVztn/bin/pepd`|デーモンプログラム本体|
|実行ファイル|`/opt/SVztn/bin/pepd-refresh-token`|認証情報更新プログラム本体 |
|設定ファイル|`/opt/SVztn/share/pep-config.yaml`|起動時に `--config` で参照する|
|認可DBファイル|`/opt/SVztn/var/pepd-authz.db`|認可状態と有効期間管理情報を永続化する|
|ログ出力ディレクトリ|`/var/log/SVztn`|動作ログ、監査ログの出力先|
|systemdユニット|`/usr/lib/systemd/system/pepd.service`|サービス管理用定義|
|systemdユニット|`/usr/lib/systemd/system/pepd-token-refresh.service` |認証情報更新用定義|
|systemdタイマー|`/usr/lib/systemd/system/pepd-token-refresh.timer`|認証情報更新用タイマー定義|

### AlmaLinux 9.6へRPMパッケージとして導入する手順

本節では、AlmaLinux 9.6環境へRPMパッケージを用いてpepdを導入する手順を示す。
以下は想定するインストール環境である。

|項目|値|
|---|---|
|対象OS|AlmaLinux 9.6|
|パッケージ名|`pepd`|
|設定ファイル配置先|`/opt/SVztn/share/pep-config.yaml`|
|認可DB配置先|`/opt/SVztn/var/pepd-authz.db`|
|実行ファイル配置先|`/opt/SVztn/bin/pepd`<br>`/opt/SVztn/bin/pepd-refresh-token`|
|systemdユニット配置先|`/usr/lib/systemd/system/pepd.service`<br>`/usr/lib/systemd/system/pepd-token-refresh.service`<br>`/usr/lib/systemd/system/pepd-token-refresh.timer`|
|作業権限|root権限、またはsudo実行権限|

1. 配布されたRPMファイルを対象ノードへ配置する。
2. 以下のコマンドでインストールする。`<version>`はインストールする実バージョンに置き換えること。

```bash
sudo dnf install -y ./pepd-<version>.el9.x86_64.rpm
```

3. 基盤向けの認証情報を発行する。

```bash
sudo /opt/SVztn/bin/pepd-refresh-token
```

4. 設定ファイル検証を実行し、異常がないことを確認する。

```bash
sudo /opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
```

5. サービス登録状態を確認する。

```bash
sudo systemctl status pepd --no-pager
```



## コマンドライン仕様

本節では、`pepd`が受け付けるコマンドライン引数を示す。

|オプション|必須|説明|例|
|---|---|---|---|
|`--config <path>`|必須|設定ファイルの絶対パスを指定する。|`--config /opt/SVztn/share/pep-config.yaml`|
|`--bind-address <ip>`|任意|API待受IPアドレスを指定する。未指定時は設定ファイル値を使用する。|`--bind-address 0.0.0.0`|
|`--port <number>`|任意|API待受ポート番号を指定する。未指定時は設定ファイル値を使用する。|`--port 18080`|
|`--log-level <level>`|任意|ログ出力レベル(`debug`、`info`、`warning`、`error`)を指定する。|`--log-level info`|
|`--log-file <path>`|任意|ログファイルの出力先を指定する。|`--log-file /var/log/SVztn/pepd.log`|
|`--worker-threads <number>`|任意|非同期適用ジョブの処理スレッド数を指定する。1以上を指定する。|`--worker-threads 4`|
|`--check-config`|任意|起動せずに設定ファイル妥当性のみ検証して終了する。|`--check-config`|
|`--version`|任意|版数情報を表示して終了する。|`--version`|
|`--help`|任意|ヘルプを表示して終了する。|`--help`|

起動コマンド例:

```bash
/opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --log-level info
```

設定検証のみ実行する例:

```bash
/opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
```


## 起動手順

### systemdで起動する手順

1. 設定ファイル検証を実行する。

```bash
sudo /opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
```

2. 自動起動を有効化し、 サービスを起動する。

```bash
sudo systemctl enable --now pepd-token-refresh.timer
sudo systemctl enable pepd
sudo systemctl start pepd
```

3. 起動状態を確認する。

```bash
sudo systemctl status pepd --no-pager
sudo systemctl status pepd-token-refresh.timer --no-pager
sudo journalctl -u pepd -n 100 --no-pager
sudo journalctl -u pepd-token-refresh.timer -n 10 --no-pager
```

起動状態の確認例を以下に示す。

```
$ sudo systemctl status pepd --no-pager | head -n 10
● pepd.service - PEPD (Policy Enforcement Point Daemon)
     Loaded: loaded (/usr/lib/systemd/system/pepd.service; enabled; preset: disabled)
     Active: active (running) since Tue 2026-11-24 12:39:30 JST; 5s ago
    Process: 3677213 ExecStartPre=/opt/SVztn/bin/pepd-refresh-token (code=exited, status=0/SUCCESS)
    Process: 3677254 ExecStartPre=/opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config (code=exited, status=0/SUCCESS)
   Main PID: 3677255 (pepd)
      Tasks: 9 (limit: 164839)
     Memory: 125.8M
        CPU: 3.487s
     CGroup: /system.slice/pepd.service
$ sudo systemctl status pepd-token-refresh.timer
● pepd-token-refresh.timer - Periodic Refresh Timer for PEPD Kubernetes Token
     Loaded: loaded (/usr/lib/systemd/system/pepd-token-refresh.timer; enabled; preset: disabled)
     Active: active (waiting) since Tue 2026-11-24 12:39:20 JST; 10min ago
      Until: Tue 2026-11-24 12:39:20 JST; 10min ago
    Trigger: Wed 2026-11-25 00:39:20 JST; 11h left
   Triggers: ● pepd-token-refresh.service

Nov 24 12:39:20 control-plane systemd[1]: Started Periodic Refresh Timer for PEPD Kubernetes Token.
$ sudo journalctl -u pepd -n 100 --no-pager | tail -n 2
Nov 24 12:39:31 control-plane pepd[3677257]: INFO:     Application startup complete.
Nov 24 12:39:31 control-plane pepd[3677257]: INFO:     Uvicorn running on http://127.0.0.1:8080 (Press CTRL+C to quit)
$ sudo journalctl -u pepd-token-refresh.timer -n 10 --no-pager
Nov 24 12:39:20 control-plane systemd[1]: Started Periodic Refresh Timer for PEPD Kubernetes Token.
```

確認すべきポイントは次の通りである。

**pepd**

* Active行の値が`active (running)`であること。
* Loaded行の値が`loaded (/usr/lib/systemd/system/pepd.service; enabled;` と自動起動が有効になっていること。
* journalctlでエラーメッセージがでていないこと。

**pepd-token-refresh-timer**

* Active行の値が`active (waiting)`であること。
* Loaded行の値が `loaded (/usr/lib/systemd/system/pepd-token-refresh.timer; enabled;`と自動起動が有効になっていること。
* Trigger行の値が設定されていること。なお、値が`n/a`の場合、`sudo systemctl start pepd-token-refresh.service`を実行すること。
* journalctlでエラーメッセージがでていないこと。

なお、system定義ファイル(`/usr/lib/systemd/system/pepd.service`)を修正した場合は、systemd定義を再読込すること。

```bash
sudo systemctl daemon-reload
```

### 起動確認

`pepd`の起動確認には次のコマンドを実行する。

```
curl -i http://127.0.0.1:18080/api/v1/rules
```

期待される出力:

```
[]
```

実行結果の例:

```
$ curl -i http://127.0.0.1:18080/api/v1/rules
HTTP/1.1 200 OK
Server: gunicorn
Date: Tue, 17 Nov 2026 10:00:00 GMT
Connection: keep-alive
Content-Type: application/json
Content-Length: 3

[]
```

確認ポイント:

* pepdのエンドポイント`http://127.0.0.1:18080/api/v1/rules`にアクセスできること。
* HTTPステータスコード`200`、および空の配列(`[]`)が返ること。


## 停止手順

### systemdで停止する手順

1. サービスを停止する。

```bash
sudo systemctl stop pepd
```

2. 停止状態を確認する。

```bash
sudo systemctl status pepd --no-pager
```

3. ノード起動時の自動起動を無効化する場合は、以下を実行する。

```bash
sudo systemctl disable pepd
```


## 設定ファイル仕様 (pep-config.yaml)

本節では、`pepd`が起動時に読み込む設定ファイル`pep-config.yaml`の必須パラメタ、指定内容、記載例を定義する。
設定ファイルの配置先は`/opt/SVztn/share/pep-config.yaml`とし、不正な値が含まれる場合は起動を中止する。

### 設定パラメタ一覧

|パラメタ名|必須|指定内容|記載例|関連CLI上書き可否|
|---|---|---|---|---|
|`server.bind_address`|必須|API待受IPアドレスを指定する。IPv4またはIPv6の単一アドレスを指定する。|`"0.0.0.0"`|可(`--bind-address`)|
|`server.port`|必須|API待受ポート番号を指定する。`1`から`65535`の整数を指定する。|`18080`|可(`--port`)|
|`logging.level`|必須|ログレベルを指定する。`debug`、`info`、`warning`、`error` のいずれかを指定する。|`"info"`|可(`--log-level`)|
|`logging.file_path`|必須|ログ出力ファイルの絶対パスを指定する。|`"/var/log/SVztn/pepd.log"`|可(`--log-file`)|
|`runtime.rule_db_path`|必須|認可DBファイルの絶対パスを指定する。認可有効期間延長と失効判定に必要な永続状態を保存する。|`"/opt/SVztn/var/pepd-authz.db"`|不可|
|`runtime.worker_threads`|必須|非同期適用ジョブの処理スレッド数を指定する。`1`以上の整数を指定する。|`4`|可(`--worker-threads`)|
|`runtime.default_action`|必須|起動時に適用するデフォルトポリシーの動作を指定する。`"deny"` または `"allow"` を指定する。|`"deny"`|不可|
|`runtime.queue_max_size`|必須|内部の非同期適用ジョブキューの最大保持件数を指定する。`1`以上の整数を指定する。|`10000`|不可|
|`platforms.enabled_targets`|必須|適用対象基盤を配列で指定する。要素は`cilium`を指定する。|`["cilium"]`|不可|
|`platforms.platform_connections.<platform>.api_base_url`|必須|各基盤を操作するためのAPIサーバの接続先URLを指定する。`<platform>`は`platforms.enabled_targets`の要素を指定する。例えば、`cilium`の場合は、当該`pepd`が配置されたKubernetesコントロールプレインノードによって制御されるKubernetesクラスタのKubernetes/Cilium APIサーバ接続先を指定する。|`"https://127.0.0.1:6443"`|不可|
|`platforms.platform_connections.<platform>.request_timeout_seconds`|必須|各基盤API呼び出しのタイムアウト秒数を指定する。`1`以上の整数を指定する。|`39`|不可|
|`platforms.platform_connections.<platform>.tls_verify`|必須|TLS証明書検証を行うかを指定する。`true` または `false` を指定する。|`true`|不可|
|`platforms.platform_connections.<platform>.auth_type`|必須|認証方式を指定する。`token_file` または `basic_file` を指定する。|`"token_file"`|不可|
|`platforms.platform_connections.<platform>.credential_file`|必須|認証情報を保存したファイルの絶対パスを指定する。設定ファイルへ秘密情報を直接記載しない。|`"/opt/SVztn/share/credentials/cilium-token"`|不可|
|`platforms.platform_connections.cilium.kubeconfig`|任意|Kubernetes設定ファイル(kubeconfig)の絶対パスを指定する。|`"/opt/SVztn/etc/config"`|不可|

### CLI指定と設定ファイル値の優先順位

1. `--bind-address`、`--port`、`--log-level`、`--log-file`、`--worker-threads`はCLI指定がある場合にCLI値を優先する。
2. 上記オプションがCLI未指定の場合は、`pep-config.yaml`に記載された値を使用する。
3. `--check-config`指定時は設定妥当性の検証のみ実施し、デーモンは起動しない。
4. `runtime.rule_db_path`、`runtime.default_action`、`runtime.queue_max_size`と基盤API接続先、タイムアウト、TLS、認証情報参照先は設定ファイルのみで指定し、CLIからは上書きしない。

Cluster Meshで接続された複数Kubernetesクラスタ間通信では、各クラスタに配置された`pepd`がそれぞれ自クラスタ用の `pep-config.yaml` を保持する。
`platforms.platform_connections.cilium.api_base_url`は当該`pepd`が制御するローカルクラスタのKubernetes/Cilium APIサーバ接続先のみを表し、①-B-1が呼び出す複数`pepd`の一覧化は本設定の対象外とする。

### 設定ファイル例

```yaml
server:
  bind_address: "0.0.0.0"
  port: 18080

logging:
  level: "info"
  file_path: "/var/log/SVztn/pepd.log"

runtime:
  rule_db_path: "/opt/SVztn/var/pepd-authz.db"
  worker_threads: 4
  default_action: "deny"
  queue_max_size: 10000

platforms:
  enabled_targets:
    - "cilium"
  platform_connections:
    cilium:
      api_base_url: "https://127.0.0.1:6443"
      request_timeout_seconds: 15
      tls_verify: false
      auth_type: "token_file"
      credential_file: "/opt/SVztn/share/credentials/cilium-token"
      kubeconfig: "/opt/SVztn/etc/config"
```

## ログ仕様

本節では、`pepd`が出力する通常ログと監査ログの仕様を定義する。
ログ形式はCommon Event Format (CEF: セキュリティ製品間でイベント情報を共通形式で表す書式)とし、監査ログは通常ログと分離して出力する。
ログローテーションはアプリケーション本体では実施せず、外部ツール(logrotateなど)へ委譲する。

### ログ出力先

|ログ種別|出力先パス|用途|推奨パーミッション|
|---|---|---|---|
|通常ログ|`/var/log/SVztn/pepd.log`|デーモン内部処理、基盤適用処理、エラー情報の記録|`0640`|
|監査ログ|`/var/log/SVztn/pepd_audit.log`|変更系APIの監査証跡(Create/Delete/UpdateExpiry)の記録|`0640`|
|ローテーション設定(外部)|`/etc/logrotate.d/pepd`|外部ローテーション設定の参照先|`0644`|

### ログ形式 (CEF)

各ログ行はCEFヘッダとExtension部で構成する。

- CEFヘッダ: `CEF:Version|Device Vendor|Device Product|Device Version|Signature ID|Name|Severity`
- Device Vendor: `SVztn`
- Device Product: `pepd`
- Device Version: `1.0`
- 時刻の基準: UTC

Extension部で使用する主要キーは次の通りとする。

|キー|必須|説明|例|
|---|---|---|---|
|`timestamp`|必須|イベント発生時刻 (RFC 3339、 マイクロ秒)|`2026-03-20T12:00:00.146577Z`|
|`request_id`|必須|要求識別子|`req-20260320-0001`|
|`actor`|必須(監査)|要求主体(利用者IDまたは呼出元識別子)|`pdp-service`|
|`action`|必須(監査)|操作種別|`Create`|
|`rule_id`|必須(監査)|対象ルール識別子|`rule-7f9202`|
|`result`|必須(監査)|結果|`success`|
|`status`|任意|適用状態|`APPLIED`|
|`target_platform`|任意|適用先基盤|`cilium`|
|`error_code`|任意|エラーコード体系の識別子|`E2001_PLATFORM_ADAPTER_FAILURE`|
|`duration_ms`|任意|処理時間(ミリ秒)|`124`|
|`component`|任意|出力コンポーネント|`adapter.nsx`|
|`message`|必須|補足メッセージ|`apply completed`|

### ログ項目定義

|項目名|必須|説明|値形式|例|出力先|
|---|---|---|---|---|---|
|`timestamp`|必須|ログ記録時刻|RFC 3339、 マイクロ秒(UTC)|`2026-03-20T12:00:00.146577Z`|通常/監査|
|`request_id`|必須|要求追跡ID|string|`req-20260320-0001`|通常/監査|
|`actor`|必須(監査)|要求主体|string|`pdp-service`|監査|
|`action`|必須(監査)|操作種別|string|`UpdateExpiry`|監査|
|`rule_id`|必須(監査)|対象ルールID|string|`rule-7f9202`|監査|
|`result`|必須(監査)|実行結果|string(`success`、`failure`)|`success`|監査|
|`status`|任意|適用状態|string|`PARTIAL`|通常/監査|
|`target_platform`|任意|対象基盤|string|`cilium`|通常/監査|
|`error_code`|任意|障害識別コード|string|`E1001_INVALID_ARGUMENT`|通常/監査|
|`duration_ms`|任意|処理時間|整数|`87`|通常|
|`component`|任意|出力元コンポーネント|string|`queue.worker`|通常|
|`message`|必須|イベント説明|string|`rule update accepted`|通常/監査|


### 監査ログ定義

監査ログは、変更系API(Create/Delete/UpdateExpiry)について次のイベントで出力する。

- 要求受理
- 適用開始
- 適用完了
- 部分適用
- 適用失敗
- TTL失効による自動取消

ログレベルの使い分けは次の通りとする。

- `info`: 要求受理、適用成功、TTL失効処理完了。
- `warning`: 部分適用、リトライ実行。
- `error`: 基盤適用失敗、永続化失敗、予期しない内部エラー。

### 機密情報の非出力方針

次の情報はログへ出力しない。

- `credential_file` の内容。
- アクセストークン、 パスワード、 Authorizationヘッダ値。
- 認証情報を含む要求本文の生データ。

`request_id` は監査と追跡に必須であるため、 マスクせず出力する。

### ログローテーション方針

`pepd` はログローテーション機能を持たず、 ローテーションは外部ツール(logrotateなど)に委譲する。
運用では `/etc/logrotate.d/pepd` で対象ファイル、世代数、圧縮有無、実行周期を定義することを想定する。

### ログ出力例

通常ログ(CEF):

```text
CEF:0|SVztn|pepd|1.0|PEPD-1001|RuleApplyCompleted|5|timestamp=2026-03-20T12:00:00.146577Z request_id=req-20260320-0001 component=queue.worker action=Create rule_id=rule-7f9202 status=APPLIED target_platform=cilium duration_ms=124 result=success message=apply completed
```

監査ログ(CEF):

```text
CEF:0|SVztn|pepd|1.0|PEPD-2001|AuditCreateAccepted|5|timestamp=2026-03-20T12:00:01.146577Z request_id=req-20260320-0001 actor=pdp-service action=Create rule_id=rule-7f9202 result=success status=ACCEPTED message=request accepted
```

エラーログ(CEF):

```text
CEF:0|SVztn|pepd|1.0|PEPD-9001|PlatformApplyFailed|9|timestamp=2026-03-20T12:00:03.146577Z request_id=req-20260320-0001 component=adapter.nsx action=Create rule_id=rule-7f9202 target_platform=nsx result=failure status=FAILED error_code=E2001_PLATFORM_ADAPTER_FAILURE message=nsx apply timeout
```

## 認証情報更新サービス仕様

本節では、各基盤向けの認証情報を保存したファイル(`platforms.platform_connections.<platform>.credential_file`)を発行するためのプログラム`pepd-refresh-token`について説明する。

`pepd-refresh-token`は次の仕様で認証情報を発行する。

| 項目 | 説明 |
| -- | -- |
| 配置パス | `/opt/SVztn/bin/pepd-refresh-token` |
| 対象基盤 | `"cilium"` |
| 認証情報ファイル | `"/opt/SVztn/share/credentials/cilium-token"` |
| 認証情報の有効期限 | 24時間 |
| Kubernetes Service Account名 | `pepd-sa` |
| Kubernetes Cluster Role | `cluster-admin` |

なお、`pepd-refresh-token`は認証情報の発行に`kubectl`コマンドを使用するため、事前にこれを導入すること。
また、Kubernetesへの接続情報(`kubeconfig`)を次の環境変数、ファイルから順番に参照し最初に見つかったものを使用する。

1. `KUBECONIG`環境変数
2. `/etc/kubernetes/admin.conf`
3. `/opt/SVztn/etc/config`
4. `/root/.kube/config`

さらに、認証情報を定期的に更新するためにSystemdの`pepd-token-refresh.timer`Timer、および`pepd-token-refresh.service`Serviceを定義した。

| 種別 | 配置パス | 役割 |
| -- | -- | -- |
| Systemd Timer | `/usr/lib/systemd/system/pepd-token-refresh.timer` | `pepd-token-refresh.service`の実行タイミングを制御する。 |
| Systemd Service |`/usr/lib/systemd/system/pepd-token-refresh.service` | `pepd-refresh-token`をワンショットタスクとして実行する。|

`pepd-token-refresh.timer`は次の仕様で認証情報を更新する。

| 項目 | 説明 |
| -- | -- |
| システム起動時 | システムブート完了から5分後。 |
| 定期実行 | 前回のサービス完了から12時間ごと。 |
| 対象サービス | `pepd-token-refresh.service` |


## RPMパッケージ作成手順

本節では、`pepd`のRPMパッケージの作成手順について説明する。
なお、作成にあたり次のパッケージをインストールしておくこと。

* `python3`
* `python3-pip`
* `python3-pyyaml`
* `rpm-build`
* `make`
* `git`

1. ソースファイルをダウンロードする。

```
git clone https://github.com/CEFINTEG/pepd.git
```

2. pepdのソースディレクトリへ移動する。

```
cd pepd/src/pepd
```

3. `make rpm`コマンドを実行する。

```
make rpm
```

`make rpm`コマンド実行後、カレントディレクトリ下の`dist`ディレクトリにRPMパッケージが作成される。

### Makefileについて

RPMパッケージ作成や単体テスト実行のために`src/pepd/Makefile`を用意している。
このMakefileでは次のターゲットが定義されている。`src/pepd`移動後、`make <ターゲット名>`を実行することでタスクを実行することができる。

| ターゲット名 | 説明 |
| -- | -- |
| `all` | `rpm`ターゲットを実行する。 |
| `rpm` | RPMパッケージを`dist`ディレクトリ下に作成する。 |
| `whl` | RPMパッケージ用のPython wheelパッケージを`build/rpmbuild/SOURCES/pepd-<version>/wheels`ディレクトリ下に準備する。 |
| `test` | 単体テストを実行する。 |
| `cov` | カバレッジを計測する。 |
| `image` | コンテナイメージを作成する。 |
| `clean` | 生成したファイルを削除する。 |
