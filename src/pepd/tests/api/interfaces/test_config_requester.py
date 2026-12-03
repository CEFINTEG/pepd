import json
import urllib.error
import io
from unittest.mock import patch, MagicMock

import pytest
from api.interfaces.config_requester import ConfigRequester
from flask import Flask

@pytest.fixture
def requester():
    """
    ダミーのFlaskアプリを作成し、
    アプリケーションコンテキスト内でConfigRequesterを返す
    """
    app = Flask(__name__)
    app.config["DAEMON_URL"] = "http://localhost:18080"
    
    with app.app_context():
        yield ConfigRequester()

# テスト
@patch('urllib.request.urlopen')
def test_request_success(mock_urlopen, requester):
    """【正常系】HTTP 200/202 などの成功応答を正しくパースできるか"""
    
    # モックのレスポンス
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"rule_id": "rule-123", "status": "ACCEPTED"}'
    mock_response.status = 202
    mock_response.__enter__.return_value = mock_response
    mock_urlopen.return_value = mock_response

    # 実行
    response_data, status_code = requester.post_rules({"action": "allow"})

    # 検証
    assert status_code == 202
    assert response_data["rule_id"] == "rule-123"
    assert response_data["status"] == "ACCEPTED"
    mock_urlopen.assert_called_once()

# 異常系テスト
@patch('urllib.request.urlopen')
def test_request_http_error(mock_urlopen, requester):
    """HTTP 400 などのエラー応答時、JSONエラーフォーマットをパースできるか"""
    
    error_json = b'{"code": "E1001_INVALID_ARGUMENT", "message": "Bad Request", "details": {}, "request_id": ""}'
    fp = io.BytesIO(error_json)
    http_error = urllib.error.HTTPError(
        url="http://localhost:8080/rules",
        code=400,
        msg="Bad Request",
        hdrs={},
        fp=fp
    )
    mock_urlopen.side_effect = http_error

    response_data, status_code = requester.post_rules({})

    assert status_code == 400
    assert response_data["code"] == "E1001_INVALID_ARGUMENT"

# 異常系テスト
@patch('urllib.request.urlopen')
def test_request_url_error(mock_urlopen, requester):
    """デーモンが起動していない(Connection Refused等)のハンドリング"""
    
    mock_urlopen.side_effect = urllib.error.URLError("Connection refused")

    response_data, status_code = requester.post_rules({})

    assert status_code == 502
    assert response_data["code"] == "E2001_PLATFORM_ADAPTER_FAILURE"
    assert "Connection refused" in response_data["message"]
