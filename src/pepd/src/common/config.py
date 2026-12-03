import argparse
import sys
import yaml
from typing import Any, Dict, Optional

__version__ = "0.8.0"

class PepdConfig:
    """アプリケーション全体の設定を保持するクラス"""
    def __init__(self):
        # デフォルト値
        self.config_path = "/opt/SVztn/share/pep-config.yaml"
        self.bind_address = "0.0.0.0"
        self.port = 18080
        self.log_level = "info"
        self.log_file = "/var/log/SVztn/pepd.log"
        self.rule_db_path = "/opt/SVztn/var/pepd-authz.db"
        self.worker_threads = 1
        self.platforms: Dict[str, Any] = {}

        self.default_action: Optional[str] = None
        self.queue_max_size: Optional[int] = None

        self.uvicorn_bind_address = "127.0.0.1"
        self.uvicorn_port = 8080

# 単一のグローバル設定インスタンス
_config_instance = PepdConfig()

def get_config() -> PepdConfig:
    return _config_instance

def load_yaml_config(config_path: str) -> PepdConfig:
    """
    YAMLファイルを読み込んで PepdConfig に反映する

    Args:
        config_path (str) : 設定ファイルのパス

    Returns:
	    PepdConfig: 設定
    """
    conf = _config_instance
    conf.config_path = config_path

    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            yaml_data = yaml.safe_load(f) or {}
    except Exception as e:
        sys.stderr.write(f"[FATAL] Failed to load config file {config_path}: {e}\n")
        sys.exit(1)

    server_cfg = yaml_data.get("server", {})
    logging_cfg = yaml_data.get("logging", {})
    runtime_cfg = yaml_data.get("runtime", {})

    conf.bind_address = server_cfg.get("bind_address", conf.bind_address)
    conf.port = server_cfg.get("port", conf.port)
    conf.log_level = logging_cfg.get("level", conf.log_level)
    conf.log_file = logging_cfg.get("file_path", conf.log_file)
    conf.rule_db_path = runtime_cfg.get("rule_db_path", conf.rule_db_path)
    conf.worker_threads = runtime_cfg.get("worker_threads", conf.worker_threads)

    conf.default_action = runtime_cfg.get("default_action")
    conf.queue_max_size = runtime_cfg.get("queue_max_size")

    # validation
    if conf.default_action not in ("allow", "deny"):
        sys.stderr.write(f"[FATAL] 'runtime.default_action' must be 'allow' or 'deny' in {config_path}\n")
        sys.exit(1)

    if not isinstance(conf.queue_max_size, int) or conf.queue_max_size <= 0:
        sys.stderr.write(f"[FATAL] 'runtime.queue_max_size' must be a positive integer in {config_path}\n")
        sys.exit(1)

    if not isinstance(conf.port, int) or not (1 <= conf.port <= 65535):
        sys.stderr.write(f"[FATAL] 'server.port' must be between 1 and 65535 in {config_path}\n")
        sys.exit(1)

    if conf.log_level not in ("debug", "info", "warning", "error"):
        sys.stderr.write(f"[FATAL] 'logging.level' must be debug, info, warning, or error in {config_path}\n")
        sys.exit(1)

    if not isinstance(conf.worker_threads, int) or conf.worker_threads < 1:
        sys.stderr.write(f"[FATAL] 'runtime.worker_threads' must be >= 1 in {config_path}\n")
        sys.exit(1)

    platforms_data = yaml_data.get("platforms", {})
    if "platform_connections" in yaml_data and "platform_connections" not in platforms_data:
        platforms_data["platform_connections"] = yaml_data["platform_connections"]
    conf.platforms = platforms_data

    return conf

def parse_args_and_load_config() -> PepdConfig:
    """
    コマンドライン引数をパースし、YAMLとマージして設定を初期化する

    Returns:
	    PepdConfig: 設定
    """
    parser = argparse.ArgumentParser(description="Pepd Control Daemon")

    # オプション定義
    parser.add_argument("--version", action="version", version=f"Pepd Control Daemon version {__version__}", help="版数情報を表示して終了する")
    parser.add_argument("--config", required=True, help="設定ファイルの絶対パスを指定する")
    parser.add_argument("--bind-address", help="API待受IPアドレスを指定する")
    parser.add_argument("--port", type=int, help="API待受ポート番号を指定する")
    parser.add_argument("--log-level", choices=["debug", "info", "warning", "error"], help="ログ出力レベル")
    parser.add_argument("--log-file", help="ログファイルの出力先を指定する")
    parser.add_argument("--worker-threads", type=int, help="非同期適用ジョブの処理スレッド数")
    parser.add_argument("--check-config", action="store_true", help="起動せずに設定ファイル妥当性のみ検証して終了する")

    # 存在しない引数を許可
    args, _ = parser.parse_known_args()

    # YAMLファイル
    conf = load_yaml_config(args.config)

    # コマンドライン引数
    if args.bind_address is not None:
        conf.bind_address = args.bind_address
    if args.port is not None:
        if not (1 <= args.port <= 65535):
            sys.stderr.write("[FATAL] --port must be between 1 and 65535.\n")
            sys.exit(1)
        conf.port = args.port
    if args.log_level is not None:
        conf.log_level = args.log_level
    if args.log_file is not None:
        conf.log_file = args.log_file
    if args.worker_threads is not None:
        conf.worker_threads = args.worker_threads

    if conf.worker_threads < 1:
        sys.stderr.write("[FATAL] --worker-threads must be 1 or greater.\n")
        sys.exit(1)

    # --check-config
    if args.check_config:
        print("Configuration check passed successfully.")
        sys.exit(0)

    return conf

class DeviceConfig:
    """
    機器固有モジュール（Adapter）に渡す構成情報クラス。
    YAMLから読み込んだ辞書データをオブジェクト属性として動的に保持する。
    """
    def __init__(self, config_dict: dict[str, Any]):
        for key, value in config_dict.items():
            setattr(self, key, value)

    def __getattr__(self, name: str):
        return None

if __name__ == "__main__":
    parse_args_and_load_config()
