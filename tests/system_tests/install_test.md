# PEPD 導入試験(RPMパッケージ版)実施指示書

## 1. 試験概要・ルール
本試験では、AlmaLinux 9.6 環境に対する `pepd` RPMパッケージの導入手順（Kubernetes 認証トークン自動更新タイマー機構を含む）およびアンインストール手順の妥当性を検証します。

### ⚠️ 試験実施上のルール
1. **インストール作業およびアンインストール作業は、本指示書のコマンドに従い手動で実施してください。**
2. 検証用スクリプト(`install_test.sh`)で**使用を許可するオプションは以下の2つのみ**です。
   * `./install_test.sh -check-install` (導入状態の確認用)
   * `./install_test.sh -check-uninstall` (削除状態の確認用)
3. スクリプトによる自動存在チェックに加え、**手順4に記載されたすべての配置ファイル・生成ファイルの中身を必ず試験実施者自身の目で確認**し、コンソール出力をエビデンスとして記録してください。

---

## 2. 事前準備・前提条件の確認

作業を開始する前に、`controlplane` ノード上で以下の前提条件を満たしていることを確認してください。

### 2.1 作業ディレクトリと配布ファイルの確認
作業ディレクトリに、以下のファイルが配置されていることを確認します。

~~~bash
ls -la ./pepd-*.el9.x86_64.rpm ./install_test.sh
chmod +x ./install_test.sh
~~~

### 2.2 Kubernetes クラスタの稼働確認
Kubernetes クラスタおよび Cilium が正常に稼働していることを確認します。

~~~bash
kubectl cluster-info
kubectl get nodes
~~~
※ クラスタが稼働していない場合は、クラスタを起動してから試験を開始してください。

---

## 3. RPMパッケージの導入手順(手動実施)

仕様書の導入手順に従い、パッケージのインストールおよび初期設定を手動で実施します。

### 3.1 RPMパッケージのインストール
以下のコマンドを実行し、RPMパッケージをインストールします。

~~~bash
sudo dnf install -y ./pepd-*.el9.x86_64.rpm
~~~

### 3.2 Kubernetes 認証トークン(クレデンシャル)の初期生成
同梱のトークン更新スクリプト (`/opt/SVztn/bin/pepd-refresh-token`) を実行し、`pepd` 用の ServiceAccount (`pepd-sa`) 作成および認証トークン (`/opt/SVztn/share/credentials/cilium-token`) の初期発行を行います。
（※ `pepd` サービス起動時の `ExecStartPre` および 12時間周期の `pepd-token-refresh.timer` によっても自動実行されますが、導入確認のためここで手動実行して正常終了することを確認します。）

~~~bash
sudo /opt/SVztn/bin/pepd-refresh-token
sudo ls -la /opt/SVztn/share/credentials/cilium-token
~~~

### 3.3 設定ファイルの妥当性検証
以下のコマンドを実行し、`Configuration check passed successfully.` と出力されることを確認します。

~~~bash
sudo /opt/SVztn/bin/pepd --config /opt/SVztn/share/pep-config.yaml --check-config
~~~

### 3.4 systemd サービス・タイマー登録の反映と状態確認
ユニット定義を再読み込みし、トークン自動更新タイマー (`pepd-token-refresh.timer`) を有効化・起動した上で、ユニットが認識されていることを確認します。

~~~bash
sudo systemctl daemon-reload
sudo systemctl enable --now pepd-token-refresh.timer
sudo systemctl status pepd pepd-token-refresh.timer --no-pager
~~~

---

## 4. 導入状態の検証およびファイル内容の目視確認

### 4.1 スクリプトによる導入状態チェック(`-check-install`)
以下のコマンドを実行し、すべてのチェック項目が `[PASS]`(`FAIL=0`)となることを確認してください。
(※このスクリプト内で `pepd` サービスの起動も行われ、認可DBおよびログファイル、Cilium デフォルトポリシーが自動生成されます)

~~~bash
./install_test.sh -check-install
~~~

### 4.2 配置ファイル・生成ファイルの中身の目視確認
スクリプトがチェックした以下の **7つの項目** について、**試験実施者自身がコマンドを実行して中身を表示し、内容が正しく記載・出力されていることを目視で確認**してください。確認時の出力結果をエビデンスとして保存してください。

#### 4.2.1 実行ファイルおよびトークン更新スクリプト (`/opt/SVztn/bin/pepd`, `/opt/SVztn/bin/pepd-refresh-token`)
起動スクリプトにバックエンド(`daemon.main`)およびフロントエンド(`api.app`)の起動定義が含まれていること、またトークン更新スクリプトにトークン発行・アトミック更新処理が含まれていることを確認します。

~~~bash
sudo cat /opt/SVztn/bin/pepd
sudo cat /opt/SVztn/bin/pepd-refresh-token
~~~

#### 4.2.2 設定ファイル (`/opt/SVztn/share/pep-config.yaml`)
ポート番号、DBパス(`/opt/SVztn/var/pepd-authz.db`)、ログ出力先(`/var/log/SVztn/pepd.log`)、対象プラットフォーム(`cilium`)等の設定値が正しく記述されていることを確認します。

~~~bash
sudo cat /opt/SVztn/share/pep-config.yaml
~~~

#### 4.2.3 クレデンシャルファイル (`/opt/SVztn/share/credentials/cilium-token`)
空ファイルではなく、JWT形式のトークン文字列(`eyJ...`)が書き込まれていることを確認します。

~~~bash
sudo cat /opt/SVztn/share/credentials/cilium-token ; echo ""
~~~

#### 4.2.4 systemd ユニット定義ファイル (`pepd.service`, `pepd-token-refresh.service`, `pepd-token-refresh.timer`)
`pepd.service` の `ExecStartPre` や `Wants=pepd-token-refresh.timer` の定義、およびトークン定期更新用の `.service` / `.timer` の設定が正しく記述されていることを確認します。

~~~bash
sudo cat /usr/lib/systemd/system/pepd.service
sudo cat /usr/lib/systemd/system/pepd-token-refresh.service
sudo cat /usr/lib/systemd/system/pepd-token-refresh.timer
sudo systemctl list-timers pepd-token-refresh.timer --no-pager
~~~

#### 4.2.5 認可DBファイル (`/opt/SVztn/var/pepd-authz.db`)
バイナリファイル(SQLite DB)であるため、SQLite のスキーマ定義(`rule_resources` テーブル)およびジャーナルモード(`wal`)を直接参照して中身を確認します。

~~~bash
sudo /opt/SVztn/.venv/bin/python -c "
import sqlite3
conn = sqlite3.connect('/opt/SVztn/var/pepd-authz.db')
print('--- Journal Mode ---')
print(conn.execute('PRAGMA journal_mode;').fetchone()[0])
print('--- Table Schema ---')
for row in conn.execute('SELECT sql FROM sqlite_master WHERE type=\"table\";'):
    print(row[0])
"
~~~

#### 4.2.6 通常ログファイル (`/var/log/SVztn/pepd.log`)
デーモン起動時の初期化ログ(`PEPD-0001`〜`PEPD-0004`)や、デフォルトポリシーの適用完了ログ(`PEPD-0101`)が CEF フォーマットで出力されていることを確認します。

~~~bash
sudo cat /var/log/SVztn/pepd.log
~~~

#### 4.2.7 監査ログファイル (`/var/log/SVztn/pepd_audit.log`)
監査ログファイルが生成されていることを確認します(※起動直後でAPI要求を1件も受信していない段階では空ファイルであり、API要求処理後にCEFフォーマットで出力されます)。

~~~bash
sudo ls -la /var/log/SVztn/pepd_audit.log
sudo cat /var/log/SVztn/pepd_audit.log
~~~

---

## 5. アンインストール手順(手動実施)

導入確認およびファイル内容の目視確認が完了したら、以下の手順でアンインストールを手動実施します。

### 5.1 サービスおよびタイマーの停止・無効化
稼働中の `pepd` サービスおよびトークン更新タイマーを停止・無効化します。

~~~bash
sudo systemctl stop pepd pepd-token-refresh.timer pepd-token-refresh.service 2>/dev/null || true
sudo systemctl disable pepd pepd-token-refresh.timer 2>/dev/null || true
~~~

### 5.2 RPMパッケージのアンインストール
`dnf remove` コマンドでパッケージを削除します。

~~~bash
sudo dnf remove -y pepd
~~~

### 5.3 実行時生成ファイル・ディレクトリの削除と systemd 再読み込み
稼働時に生成されたDB・ログ・クレデンシャル等の残存ディレクトリおよびユニット定義ファイルを削除し、`systemd` の状態を更新します。

~~~bash
sudo rm -rf /opt/SVztn /var/log/SVztn \
  /usr/lib/systemd/system/pepd.service \
  /usr/lib/systemd/system/pepd-token-refresh.service \
  /usr/lib/systemd/system/pepd-token-refresh.timer
sudo systemctl daemon-reload
~~~

---

## 6. アンインストール状態の検証

### 6.1 スクリプトによる削除状態チェック(`-check-uninstall`)
以下のコマンドを実行し、すべてのチェック項目が `[PASS]`(`FAIL=0`)となることを確認してください。

~~~bash
./install_test.sh -check-uninstall
~~~

### 6.2 ディレクトリ・ファイル消去の目視確認
スクリプトの結果に加え、以下のコマンドを手動実行し、`No such file or directory`(ファイルやディレクトリが存在しないこと)となることを自身の目で確認してください。

~~~bash
ls -la /opt/SVztn /var/log/SVztn \
  /usr/lib/systemd/system/pepd.service \
  /usr/lib/systemd/system/pepd-token-refresh.service \
  /usr/lib/systemd/system/pepd-token-refresh.timer
~~~

---

## 7. 試験完了時の提出物(エビデンス)
試験実施者は、以下のコンソール出力ログをテキストファイル等に保存して提出してください。
1. 手順3(手動インストール作業 `3.1`〜`3.4`)の実行ログ
2. 手順4.1(`./install_test.sh -check-install`)の実行結果出力
3. 手順4.2(`4.2.1`〜`4.2.7` の各ファイルの中身を表示した出力結果すべて)
4. 手順5(手動アンインストール作業 `5.1`〜`5.3`)の実行ログ
5. 手順6.1(`./install_test.sh -check-uninstall`)および 手順6.2 の実行結果出力
