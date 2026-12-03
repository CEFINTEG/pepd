# PGR:D3-4 python3.9系想定のため(FIXED)
from __future__ import annotations
# PGR:DB-5 シングルトンを実現(FIXED)
from typing import Optional

import logging
# PGR: P2-3 sysモジュールをimportしていない(FIXED)
import sys
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor

from common.models import NormalLogEvent, AuditLogEvent, CefLogEvent

class CEFFormatter(logging.Formatter):
    """
    CEF(Common Event Format)形式のログフォーマッタ。

    標準のLogRecordを受け取り、セキュリティ製品間で共通利用される
    CEFヘッダとExtension部を持つ文字列に変換する。
    """
    def __init__(self, vendor:str="SVztn", product:str="pepd", version:str="1.0"):
        """
        CEFヘッダに必要な固定情報を初期化する。
        
        Args:
            vendor (str): デバイスベンダー名('SVztn')
            product (str): デバイスプロダクト名('pepd')
            version (str): デバイスバージョン('1.0')
        """
        super().__init__()
        self.vendor = vendor
        self.product = product
        self.version = version
        
        # Python の logging レベル => CEF の Severity(1-10)
        self.severity_map = {
            logging.DEBUG: 3,
            logging.INFO: 5,
            logging.WARNING: 7,
            logging.ERROR: 9,
            logging.CRITICAL: 10
        }

    def format(self, record: logging.LogRecord) -> str:
        """
        LogRecordをCEF形式の文字列にフォーマットする。
        
        Args:
            record (logging.LogRecord): loggingモジュールから渡されるログレコード
            
        Returns:
            str: フォーマット済みのCEF文字列
        """
        severity = self.severity_map.get(record.levelno, 5)
        # PGR:DY-1 ログはマイクロセカンドにする(FIXED)
        timestamp = datetime.now(timezone.utc).isoformat(timespec='microseconds').replace("+00:00", "Z")

        event_data = record.msg
        if isinstance(event_data, CefLogEvent):
            event_dict = event_data.to_dict()
        else:   #ログなので例外は発生させない
            event_dict = {
                "message": str(event_data),
                "signature_id": "PEPD-0000",
                "name": "UnknownEvent",
                "request_id": "unknown"
            }

        sig_id = event_dict.pop('signature_id', 'PEPD-0000')
        name = event_dict.pop('name', 'UnknownEvent')

        # Extension部
        ext_parts = [f"timestamp={timestamp}"]
        for key, value in event_dict.items():
            ext_parts.append(f"{key}={value}")

        extension = " ".join(ext_parts)

        return f"CEF:0|{self.vendor}|{self.product}|{self.version}|{sig_id}|{name}|{severity}|{extension}"

class AsyncPoolLogger:
    """
    非同期直列化ロガー。
    
    Observerパターンとして機能し、Pool (max_workers=1) を利用して
    メインスレッドをブロックせずにファイルへのログ書き込みを直列化する。
    """
    
    def __init__(self, normal_log_path: str, audit_log_path: str, log_level: int = logging.INFO):
        """
        通常ログおよび監査ログのロガーを初期化する。
        
        Args:
            normal_log_path (str): 通常ログの出力先ファイルパス
            audit_log_path (str): 監査ログの出力先ファイルパス
            log_level (int): 出力する最小のログレベル
        """
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="LogWorker")
        
        self.normal_logger = self._setup_logger("pepd.normal", normal_log_path, log_level)
        self.audit_logger = self._setup_logger("pepd.audit", audit_log_path, log_level)

    def _setup_logger(self, name: str, path: str, level: int) -> logging.Logger:
        """
        指定された設定で標準のLoggerインスタンスを構築する。
        
        Args:
            name (str): ロガーの名前
            path (str): ファイル出力先のパス
            level (int): ログレベル
            
        Returns:
            logging.Logger: 構築済みのロガーインスタンス
        """
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = False

        # PGR:D4-4 ハンドラ有無のチェックは削除(FIXED)
        # setup_async_logging 側で多重呼出チェックを行う
        # PGR:DA-1 ファイル生成失敗時の例外処理抜け(FIXED)
        # setup_async_logging 内で例外をキャッチ
        handler = logging.FileHandler(path, encoding='utf-8')
        handler.setFormatter(CEFFormatter())
        logger.addHandler(handler)
            
        return logger

    def emit_normal(self, level: int, event: NormalLogEvent):
        """
        通常ログの出力要求をキュー(Pool)に登録し、非同期で出力する。
        
        Args:
            level (int): 出力するログレベル
            event (NormalLogEvent): 通常ログのイベントデータ
        """
        self._pool.submit(self.normal_logger.log, level, event)

    def emit_audit(self, level: int, event: AuditLogEvent):
        """
        監査ログの出力要求をキュー(Pool)に登録し、非同期で出力する。
        
        Args:
            level (int): 出力するログレベル (例: logging.INFO)
            event (AuditLogEvent): 監査ログのイベントデータ
        """
        self._pool.submit(self.audit_logger.log, level, event)

    def shutdown(self):
        """
        ロガーの非同期処理スレッドを安全に終了する。
        
        アプリケーション終了時に呼び出すことで、
        キューに溜まっている未処理のログをすべて書き出してから終了する。
        """
        # PGR:D4-4 スレッドプールのシャットダウン(FIXED)
        # すべてのハンドラをクローズする
        self._pool.shutdown(wait=True)
        for logger in [self.normal_logger, self.audit_logger]:
            for handler in logger.handlers[:]:
                handler.close()
                logger.removeHandler(handler)


# シングルトン
# PGR:DB-5 シングルトンを実現する上でOptional[AsyncPoolLogger]が必要(FIXED)
_async_logger: Optional[AsyncPoolLogger] = None

def setup_async_logging(normal_log_path: str, audit_log_path: str, log_level: int = logging.INFO):
    """
    アプリケーション起動時に非同期ロガーを初期化する。
    
    Args:
        normal_log_path (str): 通常ログの出力先ファイルパス
        audit_log_path (str): 監査ログの出力先ファイルパス
        log_level (int, optional): 出力するログレベル(デフォルトは INFO)
    """
    global _async_logger

    # PGR:D4-4 多重呼出チェック(FIXED)
    if _async_logger is not None:
        return

    try:
        _async_logger = AsyncPoolLogger(normal_log_path, audit_log_path, log_level)
    except OSError as e:
        # PGR:DA-1 ファイル生成失敗時の例外処理(FIXED)
        if _async_logger is not None:
            _async_logger.shutdown()

        # PGR:D1-6 sysモジュールのimportがありません(FIXED)
        sys.stderr.write(f"[FATAL] PEPD failed to initialize logging: {e}\n")
        sys.exit(1)

def get_async_logger() -> AsyncPoolLogger:
    """
    初期化済みの非同期ロガーインスタンスを取得します。
    
    Returns:
        AsyncPoolLogger: 非同期ロガーインスタンス
        
    Raises:
        RuntimeError: setup_async_logging が呼び出される前に実行された場合
    """
    # PGR:DB-5 Optional[AsyncPoolLogger]に変更(FIXED)
    if _async_logger is None:
        raise RuntimeError("Logging is not initialized. Call setup_async_logging first.")
    return _async_logger

