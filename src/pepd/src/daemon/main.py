import asyncio
import logging
import os
import sys
# PGR: PZ-qa tempfileのインポートは必要か(FIXED)
#import tempfile
from contextlib import asynccontextmanager

import connexion
import uvicorn

from datetime import datetime

from common.config import parse_args_and_load_config, get_config
from common.models import NormalLogEvent
from common.logging import setup_async_logging, get_async_logger

from daemon.impl.rule_store_impl import RuleStoreImpl
from daemon.impl.job_queue_impl import AsyncDelayQueueWithKey
from daemon.impl.controller_impl import ControllerImpl
from daemon.impl.device_adapter_impl import DeviceAdapterFactoryImpl
from daemon.dispatcher import Dispatcher

from daemon.api import handlers

from typing import Any, Callable, AsyncContextManager, Optional

# マイクロ秒を出力するためのカスタムフォーマッタ
class MicrosecondLogFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None):
        dt = datetime.fromtimestamp(record.created)
        return dt.strftime("%Y-%m-%d %H:%M:%S.%f")

# ログの設定
log_handler = logging.StreamHandler()
log_formatter = MicrosecondLogFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log_handler.setFormatter(log_formatter)

logger = None

def _emit_normal_log(level: int, event: NormalLogEvent) -> None:
    """
    通常ログを出力する。
    ロガー未初期化状態での RuntimeError を回避する。

    Args:
        level (int): ログ出力レベル
        event (NormalLogEvent): 出力する通常ログイベント
    """
    try:
        get_async_logger().emit_normal(level, event)
    except RuntimeError:
        pass

# 依存関係の初期化と注入
@asynccontextmanager
async def lifespan(app: connexion.AsyncApp):
    conf = get_config()

    # ログ
    level_map = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}
    log_level = level_map.get(conf.log_level.lower(), logging.INFO)
    setup_async_logging(conf.log_file, conf.log_file.replace(".log", "_audit.log"), log_level)

    logger = logging.getLogger(__name__)

    """サーバー起動時と終了時の処理"""
    logger.info("Initializing pepd...")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0001",
            name="DaemonInitializing",
            request_id="system",
            message="Initializing pepd...",
            component="Main",
        ),
    )
    
    # ルールストア
    logger.info(f"Setting up SQLite database at {conf.rule_db_path}...")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0002",
            name="DatabaseInitializing",
            request_id="system",
            message=f"Setting up SQLite database at {conf.rule_db_path}...",
            component="Main",
        ),
    )
    rule_store = RuleStoreImpl(conf.rule_db_path)
    await rule_store.init_db()
    # キュー
    job_queue = AsyncDelayQueueWithKey(max_size=conf.queue_max_size)

    # アダプター
    adapter_factory = DeviceAdapterFactoryImpl(platforms_config=conf.platforms)
    # アダプターを介したデフォルトポリシーの設定
    logger.info(f"Applying default policy '{conf.default_action}' to enabled platforms...")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0100",
            name="DefaultPolicyApplying",
            request_id="system",
            message=f"Applying default policy '{conf.default_action}' to enabled platforms...",
            action="DEFAULT_POLICY",
            component="Main",
        ),
    )
    for target in conf.platforms.get("enabled_targets", []):
        adapter = None
        try:
            adapter = await adapter_factory.create_adapter(target)
            await adapter.connect()
            await adapter.apply_default_policy(conf.default_action)
            logger.info(f"Successfully applied default policy to {target}.")
            _emit_normal_log(
                logging.INFO,
                NormalLogEvent(
                    signature_id="PEPD-0101",
                    name="DefaultPolicyApplied",
                    request_id="system",
                    message=f"Successfully applied default policy to {target}.",
                    action="DEFAULT_POLICY",
                    status="APPLIED",
                    target_platform=target,
                    component="Main",
                ),
            )
        except Exception as e:
            logger.error(f"[FATAL] Failed to apply default policy to {target}: {e}")
            logger.error("Stopping pepd startup because default policy application failed.")
            _emit_normal_log(
                logging.ERROR,
                NormalLogEvent(
                    signature_id="PEPD-0102",
                    name="DefaultPolicyFailed",
                    request_id="system",
                    message=f"[FATAL] Failed to apply default policy to {target}: {e}. Stopping pepd startup.",
                    action="DEFAULT_POLICY",
                    status="FAILED",
                    target_platform=target,
                    error_code="E2001_PLATFORM_ADAPTER_FAILURE",
                    component="Main",
                ),
            )
            try:
                get_async_logger().shutdown()
            except Exception:
                pass
            sys.exit(1)
        finally:
            if adapter:
                try:
                    await adapter.disconnect()
                except Exception as e:
                    logger.warning(f"Error disconnecting adapter for {target} during startup: {e}")
                    _emit_normal_log(
                        logging.WARNING,
                        NormalLogEvent(
                            signature_id="PEPD-0103",
                            name="AdapterDisconnectWarning",
                            request_id="system",
                            message=f"Error disconnecting adapter for {target} during startup: {e}",
                            target_platform=target,
                            component="Main",
                        ),
                    )

    # コントローラー
    controller = ControllerImpl(rule_store, job_queue, adapter_factory)

    # ディスパッチャー
    dispatcher = Dispatcher(job_queue, rule_store, controller)
    dispatcher_task = asyncio.create_task(dispatcher.start())
    logger.info("Dispatcher background task started.")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0003",
            name="DispatcherStarted",
            request_id="system",
            message="Dispatcher background task started.",
            component="Main",
        ),
    )

    # 依存性の注入
    handlers.rule_store = rule_store
    handlers.job_queue = job_queue
    handlers.controller = controller
    
    logger.info("pepd initialized and ready to accept requests.")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0004",
            name="DaemonStarted",
            request_id="system",
            message="pepd initialized and ready to accept requests.",
            component="Main",
        ),
    )
    
    yield
    
    logger.info("Shutting down pepd...")
    _emit_normal_log(
        logging.INFO,
        NormalLogEvent(
            signature_id="PEPD-0005",
            name="DaemonShuttingDown",
            request_id="system",
            message="Shutting down pepd...",
            component="Main",
        ),
    )

    dispatcher.stop()
    try:
        await asyncio.wait_for(dispatcher_task, timeout=5.0)
    except asyncio.TimeoutError:
        logger.warning("Dispatcher task did not stop gracefully. Forcing cancellation...")
        _emit_normal_log(
            logging.WARNING,
            NormalLogEvent(
                signature_id="PEPD-0006",
                name="DispatcherStopTimeout",
                request_id="system",
                message="Dispatcher task did not stop gracefully. Forcing cancellation...",
                component="Main",
            ),
        )
        dispatcher_task.cancel()

    # PZ-6 アダプターのシャットダウンはawaitで行う必要(FIXED)
    await adapter_factory.shutdown_all()

    try:
        get_async_logger().shutdown()
    except Exception as e:
        print("PEPD log shutdown error", e)
        pass


# Connexion
def create_app(lifespan_hook: Optional[Callable[[connexion.AsyncApp], AsyncContextManager[Any]]] = None) -> connexion.AsyncApp:
    current_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(current_dir))
    openapi_dir = os.path.join(project_root, "config")

    app = connexion.AsyncApp(__name__, specification_dir=openapi_dir, lifespan=lifespan_hook)
    app.add_api(
        "connexion.yaml",
        resolver=connexion.resolver.RelativeResolver("daemon.api.handlers"),
        validate_responses=True,
        strict_validation=True
    )
    return app

app = create_app(lifespan_hook=lifespan)

if __name__ == "__main__":
    conf = parse_args_and_load_config()

    print(f"Starting uvicorn server on {conf.bind_address}:{conf.port}...")

    uvicorn.run(
        "daemon.main:app",
        host=conf.uvicorn_bind_address,
        port=conf.uvicorn_port,
        log_level=conf.log_level.lower(),
        reload=False
    )


