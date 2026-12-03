import json
import pytest
from unittest.mock import patch, MagicMock

from kubernetes.client.rest import ApiException

from common.models import RuleRequest, RuleResource, EndpointSet
from common.exceptions import DeviceInitialConfigurationError, DeviceConfigurationError
from daemon.impl.cilium_adapter_impl import CiliumAdapterImpl


class DummyDeviceConfig:
    """設定ファイルのダミー"""
    def __init__(self, kubeconfig=None, api_base_url=None, tls_verify=True, credential_file=None):
        self.kubeconfig = kubeconfig
        self.api_base_url = api_base_url
        self.tls_verify = tls_verify
        self.credential_file = credential_file


# fixture
@pytest.fixture
def adapter():
    """テスト対象のAdapterを初期化して返すフィクスチャ"""
    adapter_instance = CiliumAdapterImpl()
    adapter_instance._custom_api = MagicMock()
    return adapter_instance


@pytest.fixture
def dummy_rule_resource():
    """正常系のテストデータ (RuleResource)"""
    req = RuleRequest(
        request_id="req-12345",
        direction="ingress",
        action="allow",
        time_end="2026-12-31T23:59:59Z",
        source=EndpointSet(["192.168.1.0/24"]),
        destination=EndpointSet(["10.0.0.1/32"]),
        protocol="tcp",
        port=443,
        target_platform="cilium",
        platform_extensions={}
    )
    return RuleResource(
        rule_request=req,
        rule_id="rule-999",
        status="ACCEPTED",
        platform_results=[],
        created_at="2026-09-10T08:00:00Z",
        updated_at="2026-09-10T08:00:00Z"
    )


# テスト
@pytest.mark.asyncio
async def test_init_basic_success(adapter):
    """init: 基本設定値(kubeconfig)が正しく読み込まれるか"""
    config = DummyDeviceConfig(kubeconfig="/tmp/kubeconfig")
    await adapter.init(config)

    assert adapter._kubeconfig == "/tmp/kubeconfig"


# kubernetesモジュールのモック化
@patch("daemon.impl.cilium_adapter_impl.client")
@patch("daemon.impl.cilium_adapter_impl.config")
@pytest.mark.asyncio
async def test_connect_basic_success(mock_k8s_config, mock_k8s_client, adapter):
    """connect: kubeconfigを使ってK8sクライアントが生成されるか"""
    adapter._kubeconfig = "/dummy/config"

    await adapter.connect()

    mock_k8s_config.load_kube_config.assert_called_once_with(config_file="/dummy/config")
    assert mock_k8s_client.ApiClient.called
    assert mock_k8s_client.CustomObjectsApi.called
    assert adapter._connected is True


# テスト
@pytest.mark.asyncio
async def test_validate_success(adapter, dummy_rule_resource):
    """validate: サポート対象のパラメータなら valid=True になるか"""
    adapter._connected = True

    req = dummy_rule_resource.rule_request
    result = await adapter.validate(req)

    assert result.valid is True
    assert len(result.errors) == 0
    adapter._custom_api.create_cluster_custom_object.assert_called_once()


# テスト
def test_generate_cnp_manifest(adapter, dummy_rule_resource):
    """内部メソッド: PEPDモデルからCCNPマニフェストへの変換が正しいか"""
    manifest = adapter._generate_cnp_manifest(
        dummy_rule_resource.rule_request,
        dummy_rule_resource.rule_id,
    )

    assert manifest["apiVersion"] == "cilium.io/v2"
    assert manifest["kind"] == "CiliumClusterwideNetworkPolicy"
    assert manifest["metadata"]["name"] == "pepd-rule-rule-999"
    assert "namespace" not in manifest["metadata"]

    # Ingressの変換ルール検証
    assert "ingress" in manifest["spec"]
    ingress_rule = manifest["spec"]["ingress"][0]
    assert ingress_rule["fromCIDR"] == ["192.168.1.0/24"]
    assert ingress_rule["toPorts"][0]["ports"][0]["port"] == "443"
    assert ingress_rule["toPorts"][0]["ports"][0]["protocol"] == "TCP"


# テスト
@pytest.mark.asyncio
async def test_apply_default_policy_create_deny(adapter):
    """
    デフォルトポリシーが存在しない(404)場合、
    default_action="deny" のマニフェストで create されるか
    """
    adapter._connected = True

    mock_error = ApiException(status=404)
    adapter._custom_api.get_cluster_custom_object.side_effect = mock_error

    await adapter.apply_default_policy("deny")

    # get 確認
    adapter._custom_api.get_cluster_custom_object.assert_called_once()

    # create 確認
    adapter._custom_api.create_cluster_custom_object.assert_called_once()
    args, kwargs = adapter._custom_api.create_cluster_custom_object.call_args
    assert kwargs["plural"] == "ciliumclusterwidenetworkpolicies"
    manifest = kwargs["body"]

    # kind & endpointSelector (システムNamespace除外) 確認
    assert manifest["kind"] == "CiliumClusterwideNetworkPolicy"
    assert "namespace" not in manifest["metadata"]
    match_expr = manifest["spec"]["endpointSelector"]["matchExpressions"][0]
    assert match_expr["key"] == "k8s:io.kubernetes.pod.namespace"
    assert match_expr["operator"] == "NotIn"
    assert "kube-system" in match_expr["values"]

    # deny 確認
    assert manifest["spec"]["ingress"] == [{}]
    assert manifest["spec"]["egress"] == [{}]

    # patch 確認(呼び出しなし)
    adapter._custom_api.patch_cluster_custom_object.assert_not_called()


# テスト
@pytest.mark.asyncio
async def test_apply_default_policy_patch_allow(adapter):
    """
    デフォルトポリシーが既に存在する場合、default_action="allow" のマニフェストで patch されるか
    """
    adapter._connected = True

    adapter._custom_api.get_cluster_custom_object.return_value = {"metadata": {"name": "pepd-default-policy"}}

    await adapter.apply_default_policy("allow")

    # get 確認
    adapter._custom_api.get_cluster_custom_object.assert_called_once()
    # patch 確認
    adapter._custom_api.patch_cluster_custom_object.assert_called_once()
    args, kwargs = adapter._custom_api.patch_cluster_custom_object.call_args
    assert kwargs["plural"] == "ciliumclusterwidenetworkpolicies"
    manifest = kwargs["body"]

    # allow 確認
    assert manifest["kind"] == "CiliumClusterwideNetworkPolicy"
    assert manifest["spec"]["ingress"] == [{"fromEntities": ["all"]}]
    assert manifest["spec"]["egress"] == [{"toEntities": ["all"]}]

    # create 確認(呼び出しなし)
    adapter._custom_api.create_cluster_custom_object.assert_not_called()


# テスト
@pytest.mark.asyncio
async def test_init_success(adapter):
    """init: 全ての設定値が正しく読み込まれるか"""
    config = DummyDeviceConfig(
        kubeconfig="/tmp/kubeconfig",
        api_base_url="https://localhost:6443",
        tls_verify=False,
        credential_file="/tmp/token"
    )
    await adapter.init(config)

    assert adapter._kubeconfig == "/tmp/kubeconfig"
    assert adapter._api_base_url == "https://localhost:6443"
    assert adapter._tls_verify is False
    assert adapter._credential_file == "/tmp/token"


# テスト
@patch("daemon.impl.cilium_adapter_impl.client")
@pytest.mark.asyncio
async def test_connect_with_api_base_url(mock_k8s_client, adapter, tmp_path):
    """connect: api_base_url が設定されている場合、Configuration が直接生成されるか"""
    token_file = tmp_path / "dummy-token"
    token_file.write_text("test-token-12345")

    adapter._api_base_url = "https://192.168.1.100:6443"
    adapter._tls_verify = False
    adapter._credential_file = str(token_file)

    await adapter.connect()

    mock_k8s_client.Configuration.assert_called_once()
    config_instance = mock_k8s_client.Configuration.return_value
    assert config_instance.host == "https://192.168.1.100:6443"
    assert config_instance.verify_ssl is False
    assert config_instance.api_key == {"authorization": "Bearer test-token-12345"}

    mock_k8s_client.ApiClient.assert_called_with(config_instance)
    assert adapter._connected is True


# テスト
@patch("daemon.impl.cilium_adapter_impl.client")
@patch("daemon.impl.cilium_adapter_impl.config")
@pytest.mark.asyncio
async def test_connect_success(mock_k8s_config, mock_k8s_client, adapter):
    """connect: api_base_url が無い場合、kubeconfigを使ってK8sクライアントが生成されるか"""
    adapter._api_base_url = None
    adapter._kubeconfig = "/dummy/config"

    await adapter.connect()

    mock_k8s_config.load_kube_config.assert_called_once_with(config_file="/dummy/config")
    mock_k8s_client.ApiClient.assert_called_with()  # 引数なし
    assert adapter._connected is True


# テスト
@pytest.mark.asyncio
async def test_set_config_delete(adapter, dummy_rule_resource):
    """set_config: operation='DELETE' の場合に削除APIが呼ばれるか"""
    adapter._connected = True
    adapter._custom_api = MagicMock()

    await adapter.set_config(dummy_rule_resource, operation="DELETE")

    adapter._custom_api.delete_cluster_custom_object.assert_called_once()
    args, kwargs = adapter._custom_api.delete_cluster_custom_object.call_args
    assert kwargs["name"] == f"pepd-rule-{dummy_rule_resource.rule_id}"
    assert kwargs["plural"] == "ciliumclusterwidenetworkpolicies"

    adapter._custom_api.create_cluster_custom_object.assert_not_called()


# 異常系テスト
@pytest.mark.asyncio
async def test_connect_missing_kubeconfig(adapter):
    """connect: kubeconfigが未設定の場合にエラーになるか"""
    adapter._kubeconfig = None

    with pytest.raises(DeviceInitialConfigurationError) as exc_info:
        await adapter.connect()

    assert "kubeconfig not set" in str(exc_info.value)


# 異常系テスト
@patch("daemon.impl.cilium_adapter_impl.config")
@pytest.mark.asyncio
async def test_connect_k8s_error(mock_k8s_config, adapter):
    """connect: load_kube_configでエラーが発生した場合に独自例外になるか"""
    adapter._kubeconfig = "/invalid/config"
    mock_k8s_config.load_kube_config.side_effect = Exception("File not found")

    with pytest.raises(DeviceInitialConfigurationError) as exc_info:
        await adapter.connect()

    assert "File not found" in str(exc_info.value)


# 異常系テスト
@pytest.mark.asyncio
async def test_validate_unsupported_protocol(adapter, dummy_rule_resource):
    """validate: Ciliumで非対応のプロトコルを指定した場合に弾くか"""
    adapter._connected = True

    adapter._custom_api = MagicMock()
    mock_error = ApiException(status=422, reason="Unprocessable Entity")
    mock_error.body = json.dumps({"message": "Unsupported value: \"http\""})
    adapter._custom_api.create_cluster_custom_object.side_effect = mock_error

    req = dummy_rule_resource.rule_request
    req.protocol = "http"

    result = await adapter.validate(req)

    assert result.valid is False
    assert result.errors[0]["code"] == "E1001_INVALID_ARGUMENT"
    assert "Unsupported value: \"http\"" in result.errors[0]["message"]


# 異常系テスト
@pytest.mark.asyncio
async def test_validate_unsupported_action(adapter, dummy_rule_resource):
    """validate: Ciliumで非対応のアクション(deny)を指定した場合に弾くか"""
    adapter._connected = True

    adapter._custom_api = MagicMock()
    mock_error = ApiException(status=422, reason="Unprocessable Entity")
    mock_error.body = json.dumps({"message": "Deny is not supported in standard CNP"})
    adapter._custom_api.create_cluster_custom_object.side_effect = mock_error

    req = dummy_rule_resource.rule_request
    req.action = "deny"

    result = await adapter.validate(req)

    assert result.valid is False
    assert result.errors[0]["code"] == "E1001_INVALID_ARGUMENT"
    assert "Deny is not supported" in result.errors[0]["message"]


# 異常系テスト
@pytest.mark.asyncio
async def test_set_config_not_connected(adapter, dummy_rule_resource):
    """set_config: 接続前に呼び出されるとエラーになるか"""
    adapter._connected = False

    with pytest.raises(DeviceInitialConfigurationError) as exc_info:
        await adapter.set_config(dummy_rule_resource)

    assert "Not connected" in str(exc_info.value)


# 異常系テスト
@pytest.mark.asyncio
async def test_apply_default_policy_api_error(adapter):
    """
    K8s API が 404 以外のエラー(例: 500)を返した場合、
    DeviceConfigurationError が発生するか
    """
    adapter._connected = True

    mock_error = ApiException(status=500, reason="Internal Server Error")
    adapter._custom_api.get_cluster_custom_object.side_effect = mock_error

    with pytest.raises(DeviceConfigurationError) as exc_info:
        await adapter.apply_default_policy("deny")

    assert "Kubernetes API Error (500)" in str(exc_info.value)

    # create/patch 確認(呼び出しなし)
    adapter._custom_api.create_cluster_custom_object.assert_not_called()
    adapter._custom_api.patch_cluster_custom_object.assert_not_called()


# 異常系テスト
@pytest.mark.asyncio
async def test_apply_default_policy_not_connected(adapter):
    """
    接続前 (connectされていない状態) に呼び出された場合、
    DeviceInitialConfigurationError が発生するか
    """
    adapter._connected = False

    with pytest.raises(DeviceInitialConfigurationError) as exc_info:
        await adapter.apply_default_policy("deny")

    assert "Not connected" in str(exc_info.value)


# 異常系テスト
@pytest.mark.asyncio
async def test_connect_missing_both(adapter):
    """connect: kubeconfig も api_base_url も無い場合にエラーになるか"""
    adapter._kubeconfig = None
    adapter._api_base_url = None

    with pytest.raises(DeviceInitialConfigurationError) as exc_info:
        await adapter.connect()

    assert "kubeconfig not set and api_base_url not provided" in str(exc_info.value)

