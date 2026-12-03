# PGR: PZ-8 asyncioを使うためにimport asyncioを追加(FIXED)
import asyncio
import logging
import json
# PGR: PZ-8 Callable, castを使うためにtypingを追加(FIXED)
# PGR:P2-2 型チェックのために導入(FIXED)
from typing import Any, Callable, cast, Optional

from kubernetes import client, config
# PGR: PZ-7 型指定誤りを修正(FIXED)
from kubernetes.client.exceptions import ApiException

from common.logging import get_async_logger
from common.models import RuleResource, RuleRequest, ValidationFormat, NormalLogEvent
from common.exceptions import DeviceInitialConfigurationError, DeviceConfigurationError
from daemon.interfaces.device_adapter import DeviceAdapter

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


class CiliumAdapterImpl(DeviceAdapter):
    """
    Cilium基盤向けの機器固有モジュール（Adapter）。
    Kubernetes API と通信し、CiliumClusterwideNetworkPolicy の作成および検証を行います。
    """
    def __init__(self):
        self._connected: bool = False
        self._api_client: Optional[client.ApiClient] = None
        self._custom_api: Optional[client.CustomObjectsApi] = None

        self._kubeconfig: Optional[str] = None
        self._api_base_url: Optional[str] = None
        self._tls_verify: bool = True
        self._credential_file: Optional[str] = None

    # PGR:PZ-7 device_configではなく, configを受け取るように変更(FIXED)
    # PGR:PZ-qa asyncをつける必要(FIXED)
    async def init(self, config: Any) -> None:
        """
        初期化処理: kubeconfig のファイル位置を受け取って保持する

        Args:
            config (Any): 制御対象基盤のための構成情報(DeviceConfig)

        Raises:
            DeviceInitialConfigurationError: 構成情報が不正な場合
        """
        msg_init = f"[Cilium] Initializing adapter with config: {config}"
        logger.debug(msg_init)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-0400",
                name="CiliumAdapterInit",
                request_id="system",
                message=msg_init,
                target_platform="cilium",
                component="CiliumAdapter",
            ),
        )
        try:
            if isinstance(config, dict):
                self._kubeconfig = config.get("kubeconfig", None)  # type: ignore
                self._api_base_url = config.get("api_base_url", None)
                self._tls_verify = config.get("tls_verify", True)
                self._credential_file = config.get("credential_file", None)
            else:
                self._kubeconfig = getattr(config, "kubeconfig", None)
                self._api_base_url = getattr(config, "api_base_url", None)
                self._tls_verify = getattr(config, "tls_verify", True)
                self._credential_file = getattr(config, "credential_file", None)

            msg_cfg = f"[Cilium] Target Kubeconfig: {self._kubeconfig}"
            logger.debug(msg_cfg)  # type: ignore
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0401",
                    name="CiliumAdapterConfigLoaded",
                    request_id="system",
                    message=msg_cfg,
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )
        except Exception as e:
            raise DeviceInitialConfigurationError(f"[Cilium] Initialization failed: {e}")

    # PGR:PZ-qa asyncをつける必要(FIXED)
    async def connect(self) -> None:
        """
        api url もしくは kubeconfig を使って接続する

        Raises:
            DeviceInitialConfigurationError: kubeconfig が不正な場合や接続に失敗した場合
        """
        msg_conn = "[Cilium] Connecting to Kubernetes API Server..."
        logger.debug(msg_conn)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-0402",
                name="CiliumConnecting",
                request_id="system",
                message=msg_conn,
                target_platform="cilium",
                component="CiliumAdapter",
            ),
        )

        try:
            if self._api_base_url:
                configuration = client.Configuration()
                configuration.host = self._api_base_url
                configuration.verify_ssl = self._tls_verify

                if not self._tls_verify:
                    configuration.assert_hostname = False

                if self._credential_file:
                    with open(self._credential_file, 'r') as f:
                        token = f.read().strip()
                    configuration.api_key = {"authorization": "Bearer " + token}

                self._api_client = client.ApiClient(configuration)
                msg_direct = f"[Cilium] Using direct API connection to {self._api_base_url}"
                logger.debug(msg_direct)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0403",
                        name="CiliumDirectApiConfigured",
                        request_id="system",
                        message=msg_direct,
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )
            else:
                if self._kubeconfig is None:
                    raise DeviceInitialConfigurationError("[Cilium] kubeconfig not set and api_base_url not provided")

                await asyncio.to_thread(config.load_kube_config, config_file=self._kubeconfig)
                self._api_client = client.ApiClient()
                msg_kc = f"[Cilium] Using kubeconfig: {self._kubeconfig}"
                logger.debug(msg_kc)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0404",
                        name="CiliumKubeconfigLoaded",
                        request_id="system",
                        message=msg_kc,
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )

            self._custom_api = client.CustomObjectsApi(self._api_client)

            version_api = client.VersionApi(self._api_client)
            # PGR: PZ-6 asyncio.to_threadを使って同期関数を非同期で呼び出すように修正(FIXED)
            version_info = await asyncio.to_thread(
                cast(Callable[..., Any], version_api.get_code)
            )
            msg_ver = f"[Cilium] Successfully connected. K8s Version: {version_info.git_version}"
            logger.debug(msg_ver)
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0405",
                    name="CiliumConnected",
                    request_id="system",
                    message=msg_ver,
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )

            self._connected = True
        except Exception as e:
            self._connected = False
            raise DeviceInitialConfigurationError(f"[Cilium] Failed to connect: {e}")

    # PGR:PZ-qa asyncをつける必要(FIXED)
    async def disconnect(self) -> None:
        """
        connect 後にリソースを解放(切断)する
        Raises:
            DeviceInitialConfigurationError: 切断に失敗した場合
        """
        msg_disc = "[Cilium] Disconnecting from Kubernetes API Server..."
        logger.debug(msg_disc)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-0406",
                name="CiliumDisconnecting",
                request_id="system",
                message=msg_disc,
                target_platform="cilium",
                component="CiliumAdapter",
            ),
        )
        try:
            # PGR: PZ-6 _api_clientをローカル変数に代入、asyncio.to_threadを使用(FIXED)
            api_client = self._api_client
            if api_client:
                await asyncio.to_thread(api_client.close)
            self._connected = False
            self._api_client = None
            self._custom_api = None
            msg_done = "[Cilium] Disconnected successfully."
            logger.debug(msg_done)
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0407",
                    name="CiliumDisconnected",
                    request_id="system",
                    message=msg_done,
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )
        except Exception as e:
            raise DeviceInitialConfigurationError(f"[Cilium] Failed to disconnect: {e}")

    # PGR:PZ-qa asyncをつける必要(FIXED)
    async def set_config(self, rule_resource: RuleResource, operation: str = "CREATE") -> None:
        """
        機器を設定する

        Args:
            rule_resource (RuleResource): ルールリクエストの結果を保持するリソース

        Raises:
            DeviceInitialConfigurationError: 構成情報が不正な場合や接続に失敗した場合
            DeviceConfigurationError: ルールの適用に失敗した場合
            DeviceConfigurationError: 既存のポリシーとの競合が発生した場合
            DeviceConfigurationError: Kubernetes API エラーが発生した場合
        """
        custom_api = self._custom_api
        if not self._connected or custom_api is None:
            raise DeviceInitialConfigurationError("[Cilium] Cannot set config: Not connected to K8s.")

        req_id = rule_resource.rule_request.request_id
        policy_name = f"pepd-rule-{rule_resource.rule_id}"
        if operation == "DELETE":
            msg_del = f"[Cilium] Deleting CiliumClusterwideNetworkPolicy: {policy_name}..."
            logger.debug(msg_del)
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0408",
                    name="CiliumPolicyDeleting",
                    request_id=req_id,
                    message=msg_del,
                    action="DELETE",
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )
            try:
                resp = await asyncio.to_thread(
                    cast(Callable[..., Any], custom_api.delete_cluster_custom_object),
                    group="cilium.io",
                    version="v2",
                    plural="ciliumclusterwidenetworkpolicies",
                    name=policy_name
                )
                msg_del_ok = f"[Cilium] Successfully deleted CiliumClusterwideNetworkPolicy: {policy_name}"
                logger.debug(msg_del_ok)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0409",
                        name="CiliumPolicyDeleted",
                        request_id=req_id,
                        message=msg_del_ok,
                        action="DELETE",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )
            except ApiException as e:
                if e.status == 404:
                    msg_404 = f"[Cilium] Policy {policy_name} not found. Skipped."
                    logger.debug(msg_404)
                    _emit_normal_log(
                        logging.DEBUG,
                        NormalLogEvent(
                            signature_id="PEPD-0410",
                            name="CiliumPolicyDeleteNotFound",
                            request_id=req_id,
                            message=msg_404,
                            action="DELETE",
                            target_platform="cilium",
                            component="CiliumAdapter",
                        ),
                    )
                else:
                    raise DeviceConfigurationError(f"[Cilium] Kubernetes API Error ({e.status}): {e.reason}")
            except Exception as e:
                raise DeviceConfigurationError(f"[Cilium] Deletion failed: {e}")
        else:
            msg_app = f"[Cilium] Applying rule_id: {rule_resource.rule_id} as CiliumClusterwideNetworkPolicy..."
            logger.debug(msg_app)
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0411",
                    name="CiliumPolicyApplying",
                    request_id=req_id,
                    message=msg_app,
                    action="CREATE",
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )
            manifest = self._generate_cnp_manifest(rule_resource.rule_request, rule_resource.rule_id)
            try:
                # PGR: PZ-6 asyncio.to_threadを使って同期関数を非同期で呼び出すように修正(FIXED)
                resp = await asyncio.to_thread(
                    cast(Callable[..., Any], custom_api.create_cluster_custom_object),
                    group="cilium.io",
                    version="v2",
                    plural="ciliumclusterwidenetworkpolicies",
                    body=manifest
                )
                msg_app_ok = f"[Cilium] Successfully applied CiliumClusterwideNetworkPolicy. UID: {resp['metadata']['uid']}"
                logger.debug(msg_app_ok)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0412",
                        name="CiliumPolicyApplied",
                        request_id=req_id,
                        message=msg_app_ok,
                        action="CREATE",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )

            except ApiException as e:
                if e.status == 409:
                    raise DeviceConfigurationError(f"[Cilium] Conflict: Policy for rule '{rule_resource.rule_id}' already exists.")
                raise DeviceConfigurationError(f"[Cilium] Kubernetes API Error ({e.status}): {e.reason}")
            except Exception as e:
                raise DeviceConfigurationError(f"[Cilium] Configuration failed: {e}")

    # PGR:PZ-qa asyncをつける必要(FIXED)
    async def validate(self, rule_request: RuleRequest) -> ValidationFormat:
        """
        Cilium の dry-run を用いて検証を行う

        Args:
            rule_request (RuleRequest): 検証対象となるルールリクエスト。

        Returns:
            ValidationFormat: dry-run による検証結果
        """
        msg_val = f"[Cilium] Performing dry-run validation for request: {rule_request.request_id}"
        logger.debug(msg_val)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-0413",
                name="CiliumDryRunStarting",
                request_id=rule_request.request_id,
                message=msg_val,
                action="VALIDATE",
                target_platform="cilium",
                component="CiliumAdapter",
            ),
        )

        custom_api = self._custom_api
        if not self._connected or custom_api is None:
            return ValidationFormat(valid=False, errors=[{"code": "E9000_INTERNAL_ERROR", "message": "Not connected to K8s."}])

        # Dry-run 用のマニフェストを生成((rule_id が未確定のため、request_idを仮利用)
        manifest = self._generate_cnp_manifest(rule_request, rule_id=f"dryrun-{rule_request.request_id}")

        try:
            # PGR: PZ-6 asyncio.to_threadを使って同期関数を非同期で呼び出すように修正(FIXED)
            await asyncio.to_thread(
                cast(Callable[..., Any], custom_api.create_cluster_custom_object),
                group="cilium.io",
                version="v2",
                plural="ciliumclusterwidenetworkpolicies",
                body=manifest,
                dry_run="All"  # 重要
            )
            msg_pass = "[Cilium] Dry-run validation passed."
            logger.debug(msg_pass)
            _emit_normal_log(
                logging.DEBUG,
                NormalLogEvent(
                    signature_id="PEPD-0414",
                    name="CiliumDryRunPassed",
                    request_id=rule_request.request_id,
                    message=msg_pass,
                    action="VALIDATE",
                    target_platform="cilium",
                    component="CiliumAdapter",
                ),
            )
            return ValidationFormat(valid=True, errors=[])

        except ApiException as e:
            error_message = f"Cilium Dry-run validation failed: {e.reason}"
            try:
                err_body = json.loads(e.body or "{}")
                error_message += f" - {err_body.get('message', '')}"
            except (ValueError, TypeError):
                pass

            return ValidationFormat(valid=False, errors=[{
                "code": "E1001_INVALID_ARGUMENT",
                "message": error_message
            }])
        except Exception as e:
            return ValidationFormat(valid=False, errors=[{"code": "E9000_INTERNAL_ERROR", "message": str(e)}])

    async def apply_default_policy(self, default_action: str) -> None:
        """
        対象機器に対してデフォルトポリシー(allow/deny)を設定する。
        デーモン起動時に1度だけ呼ばれることを想定。

        Args:
            default_action (str): 'allow' または 'deny'

        Raises:
            DeviceInitialConfigurationError: 機器に接続できないなど問題が発生した場合
            DeviceConfigurationError: 機器がエラーを返してきた場合

        """
        custom_api = self._custom_api
        if not self._connected or custom_api is None:
            raise DeviceInitialConfigurationError("[Cilium] Cannot apply default policy: Not connected to K8s.")

        msg_def = f"[Cilium] Applying default policy '{default_action}'..."
        logger.debug(msg_def)
        _emit_normal_log(
            logging.DEBUG,
            NormalLogEvent(
                signature_id="PEPD-0415",
                name="CiliumDefaultPolicyApplying",
                request_id="system",
                message=msg_def,
                action="DEFAULT_POLICY",
                target_platform="cilium",
                component="CiliumAdapter",
            ),
        )

        policy_name = "pepd-default-policy"
        manifest: dict[str, Any] = {
            "apiVersion": "cilium.io/v2",
            "kind": "CiliumClusterwideNetworkPolicy",
            "metadata": {
                "name": policy_name,
                "labels": {
                    "managed-by": "pepd",
                    "policy-type": "default"
                }
            },
            "spec": {
                "endpointSelector": {
                    "matchExpressions": [
                        {
                            "key": "k8s:io.kubernetes.pod.namespace",
                            "operator": "NotIn",
                            "values": [
                                "kube-system", "kube-public", "kube-node-lease"
                            ]
                        }
                    ]
                }
            }
        }

        if default_action == "allow":
            # デフォルトAllow: Ingress/Egress 共に全てのエンティティからの通信を許可
            manifest["spec"]["ingress"] = [{"fromEntities": ["all"]}]
            manifest["spec"]["egress"] = [{"toEntities": ["all"]}]
        else:
            # デフォルトDeny: Ingress/Egress に空のルールオブジェクト [{}] を指定してデフォルト拒否を有効化
            manifest["spec"]["ingress"] = [{}]
            manifest["spec"]["egress"] = [{}]

        try:
            # 既存ポリシーが存在確認
            exists = False
            try:
                await asyncio.to_thread(
                    cast(Callable[..., Any], custom_api.get_cluster_custom_object),
                    group="cilium.io",
                    version="v2",
                    plural="ciliumclusterwidenetworkpolicies",
                    name=policy_name
                )
                exists = True
            except ApiException as e:
                if e.status == 404:
                    exists = False
                else:
                    raise

            # Patch または Create
            if exists:
                msg_p = f"[Cilium] Default policy '{policy_name}' exists. Updating (Patching)..."
                logger.debug(msg_p)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0416",
                        name="CiliumDefaultPolicyPatching",
                        request_id="system",
                        message=msg_p,
                        action="DEFAULT_POLICY",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )
                await asyncio.to_thread(
                    cast(Callable[..., Any], custom_api.patch_cluster_custom_object),
                    group="cilium.io",
                    version="v2",
                    plural="ciliumclusterwidenetworkpolicies",
                    name=policy_name,
                    body=manifest
                )
                msg_p_ok = f"[Cilium] Successfully updated default policy '{policy_name}'."
                logger.debug(msg_p_ok)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0417",
                        name="CiliumDefaultPolicyPatched",
                        request_id="system",
                        message=msg_p_ok,
                        action="DEFAULT_POLICY",
                        status="APPLIED",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )
            else:
                msg_c = f"[Cilium] Default policy '{policy_name}' not found. Creating..."
                logger.debug(msg_c)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0418",
                        name="CiliumDefaultPolicyCreating",
                        request_id="system",
                        message=msg_c,
                        action="DEFAULT_POLICY",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )
                await asyncio.to_thread(
                    cast(Callable[..., Any], custom_api.create_cluster_custom_object),
                    group="cilium.io",
                    version="v2",
                    plural="ciliumclusterwidenetworkpolicies",
                    body=manifest
                )
                msg_c_ok = f"[Cilium] Successfully created default policy '{policy_name}'."
                logger.debug(msg_c_ok)
                _emit_normal_log(
                    logging.DEBUG,
                    NormalLogEvent(
                        signature_id="PEPD-0419",
                        name="CiliumDefaultPolicyCreated",
                        request_id="system",
                        message=msg_c_ok,
                        action="DEFAULT_POLICY",
                        status="APPLIED",
                        target_platform="cilium",
                        component="CiliumAdapter",
                    ),
                )

        except ApiException as e:
            raise DeviceConfigurationError(f"[Cilium] Kubernetes API Error ({e.status}): {e.reason}")
        except Exception as e:
            raise DeviceConfigurationError(f"[Cilium] Failed to apply default policy: {e}")

    # PGR: PZ-8 dict[str, Any]を返すように型指定を追加(FIXED)
    def _generate_cnp_manifest(self, req: RuleRequest, rule_id: str) -> dict[str, Any]:
        """
        内部ヘルパー: RuleRequest から CiliumClusterwideNetworkPolicy マニフェストを作成する

        Args:
            req (RuleRequest): ルールリクエスト
            rule_id (str): ルールID

        Returns:
            dict: CiliumClusterwideNetworkPolicy マニフェスト
        """
        # Ingress/Egress
        port_spec = {
            "port": str(req.port),
            "protocol": req.protocol.upper()
        }

        # manifest
        manifest: dict[str, Any] = {
            "apiVersion": "cilium.io/v2",
            "kind": "CiliumClusterwideNetworkPolicy",
            "metadata": {
                "name": f"pepd-rule-{rule_id}",
                "labels": {
                    "managed-by": "pepd",
                    "request-id": req.request_id
                }
            },
            "spec": {
                "endpointSelector": {}  # 空のセレクタはすべての Pod
            }
        }

        # Ingress/Egress 組立
        if req.direction == "ingress":
            ingress_rule = {
                "fromCIDR": req.source.ip_cidrs,
                "toPorts": [{"ports": [port_spec]}]
            }
            manifest["spec"]["ingress"] = [ingress_rule]

        elif req.direction == "egress":
            egress_rule = {
                "toCIDR": req.destination.ip_cidrs,
                "toPorts": [{"ports": [port_spec]}]
            }
            manifest["spec"]["egress"] = [egress_rule]

        return manifest
