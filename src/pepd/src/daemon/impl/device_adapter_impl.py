import logging
from typing import Any

from common.config import DeviceConfig
from common.logging import get_async_logger
from common.models import RuleResource, RuleRequest, ValidationFormat, NormalLogEvent
from common.exceptions import DeviceInitialConfigurationError, DeviceConfigurationError
from daemon.interfaces.device_adapter import DeviceAdapter, DeviceAdapterFactory
from daemon.impl.cilium_adapter_impl import CiliumAdapterImpl

logger = logging.getLogger(__name__)


def _emit_normal_log(level: int, event: NormalLogEvent) -> None:
    """
    通常ログを出力する。
    ロガー未初期化状態での RuntimeError を回避する。
    """
    try:
        get_async_logger().emit_normal(level, event)
    except RuntimeError:
        pass


class GenericDeviceAdapterImpl(DeviceAdapter):
    """
    機器固有モジュール(アダプタ)の汎用実装クラス。
    """
    def __init__(self):
        self._connected = False
        self._config = None

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def init(self, config: Any) -> None:
        """初期化処理"""
        msg = f"Initializing generic device adapter with config: {config}"
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0300",
                name="GenericAdapterInit",
                request_id="system",
                message=msg,
                component="GenericDeviceAdapter",
            ),
        )
        try:
            self._config = config
        except Exception as e:
            raise DeviceInitialConfigurationError(f"Initialization failed: {e}")

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def connect(self) -> None:
        """機器に接続する"""
        msg_conn = "Connecting to the target device..."
        logger.info(msg_conn)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0301",
                name="GenericAdapterConnecting",
                request_id="system",
                message=msg_conn,
                component="GenericDeviceAdapter",
            ),
        )
        try:
            self._connected = True
            msg_ok = "Connected successfully."
            logger.info(msg_ok)
            _emit_normal_log(
                logging.INFO,
                NormalLogEvent(
                    signature_id="PEPD-0302",
                    name="GenericAdapterConnected",
                    request_id="system",
                    message=msg_ok,
                    component="GenericDeviceAdapter",
                ),
            )
        except Exception as e:
            raise DeviceInitialConfigurationError(f"Failed to connect: {e}")

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def disconnect(self) -> None:
        """機器から切断する"""
        msg_disc = "Disconnecting from the target device..."
        logger.info(msg_disc)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0303",
                name="GenericAdapterDisconnecting",
                request_id="system",
                message=msg_disc,
                component="GenericDeviceAdapter",
            ),
        )
        try:
            self._connected = False
            msg_ok = "Disconnected successfully."
            logger.info(msg_ok)
            _emit_normal_log(
                logging.INFO,
                NormalLogEvent(
                    signature_id="PEPD-0304",
                    name="GenericAdapterDisconnected",
                    request_id="system",
                    message=msg_ok,
                    component="GenericDeviceAdapter",
                ),
            )
        except Exception as e:
            raise DeviceInitialConfigurationError(f"Failed to disconnect: {e}")

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def set_config(self, rule_resource: RuleResource, operation: str = "CREATE") -> None:
        """機器を設定する"""
        if not self._connected:
            raise DeviceInitialConfigurationError("Cannot set config: Device is not connected.")

        msg = f"Setting configuration for rule_id: {rule_resource.rule_id} [Action: {rule_resource.rule_request.action}] [Operation: {operation}]"
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0305",
                name="GenericAdapterSetConfig",
                request_id=rule_resource.rule_request.request_id,
                message=msg,
                action=operation,
                target_platform=rule_resource.rule_request.target_platform,
                component="GenericDeviceAdapter",
            ),
        )
        try:
            pass
        except Exception as e:
            raise DeviceConfigurationError(f"Configuration failed for {rule_resource.rule_id}: {e}")

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def validate(self, rule_request: RuleRequest) -> ValidationFormat:
        """ルールリソースが正しいかどうか検証する"""
        msg = f"Validating rule request: {rule_request.request_id} for platform: {rule_request.target_platform}"
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0306",
                name="GenericAdapterValidate",
                request_id=rule_request.request_id,
                message=msg,
                action="VALIDATE",
                target_platform=rule_request.target_platform,
                component="GenericDeviceAdapter",
            ),
        )

        return ValidationFormat(valid=True, errors=[])

    async def apply_default_policy(self, default_action: str) -> None:
        """対象機器に対してデフォルトポリシー(allow/deny)を設定する"""
        if not self._connected:
            raise DeviceInitialConfigurationError("Cannot set config: Device is not connected.")

        msg = f"Applying default policy '{default_action}' for generic adapter (No-op)."
        logger.info(msg)
        _emit_normal_log(
            logging.INFO,
            NormalLogEvent(
                signature_id="PEPD-0307",
                name="GenericAdapterDefaultPolicy",
                request_id="system",
                message=msg,
                action="DEFAULT_POLICY",
                component="GenericDeviceAdapter",
            ),
        )
        try:
            pass
        except Exception as e:
            raise DeviceConfigurationError(f"Configuration failed for default policy: {e}")


class DeviceAdapterFactoryImpl(DeviceAdapterFactory):
    """
    対象基盤 (target_platform) に応じて適切な DeviceAdapter を生成する Factory クラス。
    """

    def __init__(self, platforms_config: dict[str, Any]):
        self.platforms_config = platforms_config
        self._adapters = {}

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def create_adapter(self, target_platform: str) -> DeviceAdapter:
        target = target_platform.lower()

        # 初期処理
        enabled_targets = self.platforms_config.get("enabled_targets", [])
        if target not in enabled_targets:
            raise ValueError(f"Platform '{target}' is not enabled in pep-config.yaml")

        # キャッシュから取得
        if target in self._adapters:
            return self._adapters[target]  # FIXME: ジョブは1つずつしか取得しないので安全なはずだが、target で取得するのはどうなのか

        connections = self.platforms_config.get("platform_connections", {})
        platform_cfg_dict = connections.get(target, {})
        device_config = DeviceConfig(platform_cfg_dict)

        # インスタンス生成
        if target == "cilium":
            adapter = CiliumAdapterImpl()
        else:
            adapter = GenericDeviceAdapterImpl()

        # アダプタの初期化
        # PGR: PZ-6 initを非同期関数とするならawaitをつける必要(FIXED)
        await adapter.init(device_config)

        self._adapters[target] = adapter
        return adapter

    # PGR: PZ-6 asyncをつける必要(FIXED)
    async def shutdown_all(self) -> None:
        """アプリケーション終了時に全てのアダプタを切断する"""
        for target, adapter in self._adapters.items():
            try:
                await adapter.disconnect()
            except Exception as e:
                logger.error("PEPD Error during disconnect from %s: %s", target, e)
                _emit_normal_log(
                    logging.WARNING,
                    NormalLogEvent(
                        signature_id="PEPD-0308",
                        name="AdapterShutdownWarning",
                        request_id="system",
                        message=f"Disconnect issue from {target}: {e}",
                        target_platform=target,
                        component="DeviceAdapterFactory",
                    ),
                )
