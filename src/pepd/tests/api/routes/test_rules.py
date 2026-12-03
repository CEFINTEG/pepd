import os
import pytest
from unittest.mock import patch
from api.app import create_app
from common.config import load_yaml_config

# fixture
@pytest.fixture
def client():
    """Flask のテストクライアントを提供するフィクスチャ"""
    conf = load_yaml_config("config/pep-config.yaml")

    app = create_app(conf)
    app.config['TESTING'] = True
    with app.test_client() as client:
        yield client

# テスト
@patch('api.routes.rules.requester.post_rules')
def test_post_rules_success(mock_post_rules, client):
    """JSONを送信し、正しく ConfigRequester に転送されるか"""
    
    mock_post_rules.return_value = ({"rule_id": "rule-123", "status": "ACCEPTED"}, 202)
    
    response = client.post('/api/v1/rules', json={"dummy": "data"})
    
    assert response.status_code == 202
    assert response.json["rule_id"] == "rule-123"
    mock_post_rules.assert_called_once_with({"dummy": "data"})

# テスト
@patch('api.routes.rules.requester.get_list_rules')
def test_get_list_rules_success(mock_get_list_rules, client):
    """GET /api/v1/rules のクエリパラメータが正しくパース・転送されるか"""
    
    mock_get_list_rules.return_value = ([], 200)
    
    response = client.get('/api/v1/rules?status=ACCEPTED&target_platform=cilium&page=2&page_size=20')
    
    assert response.status_code == 200
    mock_get_list_rules.assert_called_once_with('ACCEPTED', 'cilium', 2, 20)

# 異常系テスト
def test_post_rules_not_json(client):
    """POSTリクエストのボディがJSONではない場合、400エラーで弾くか"""
    
    # JSON ではなくプレーンテキストを送信する
    response = client.post('/api/v1/rules', data="This is not JSON", content_type="text/plain")
    
    # Flask層で弾かれるため、ConfigRequester は呼ばれない
    assert response.status_code == 400
    assert response.json["code"] == "E1001_INVALID_ARGUMENT"
    assert "valid JSON" in response.json["message"]

# 異常系テスト
def test_get_list_rules_invalid_pagination(client):
    """GET /api/v1/rules のページネーションパラメータが数値でない場合、400で弾くか"""
   
    response = client.get('/api/v1/rules', query_string={'page': 'abc'})
    
    assert response.status_code == 400
    assert response.json["code"] == "E1001_INVALID_ARGUMENT"
    assert "integers" in response.json["message"]
