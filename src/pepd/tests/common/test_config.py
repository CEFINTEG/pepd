# ./tests/common/test_config.py

import os
import yaml
import tempfile
import pytest
from common.config import load_yaml_config

def create_temp_yaml(data: dict) -> str:
    """テスト用の一時YAMLファイルを作成してパスを返す"""
    with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
        yaml.dump(data, f)
        return f.name

# テスト
def test_load_yaml_config_success():
    """設定値が正しく読み込まれるか"""
    config_data = {
        "runtime": {
            "default_action": "deny",
            "queue_max_size": 5000
        }
    }
    yaml_path = create_temp_yaml(config_data)
    
    try:
        conf = load_yaml_config(yaml_path)
        assert conf.default_action == "deny"
        assert conf.queue_max_size == 5000
    finally:
        os.remove(yaml_path)

# 異常系テスト
def test_load_yaml_config_missing_default_action(monkeypatch):
    """必須項目 default_action が欠落している場合、SystemExit(1) になるか"""
    config_data = {
        "runtime": {
            "queue_max_size": 5000
        }
    }
    yaml_path = create_temp_yaml(config_data)
    
    try:
        with pytest.raises(SystemExit) as excinfo:
            load_yaml_config(yaml_path)
        assert excinfo.value.code == 1
    finally:
        os.remove(yaml_path)

# 異常系テスト
def test_load_yaml_config_invalid_default_action(monkeypatch):
    """default_action が allow/deny 以外の場合、SystemExit(1) になるか"""
    config_data = {
        "runtime": {
            "default_action": "permit", # 無効な値
            "queue_max_size": 5000
        }
    }
    yaml_path = create_temp_yaml(config_data)
    
    try:
        with pytest.raises(SystemExit) as excinfo:
            load_yaml_config(yaml_path)
        assert excinfo.value.code == 1
    finally:
        os.remove(yaml_path)

# 異常系テスト
def test_load_yaml_config_invalid_queue_size(monkeypatch):
    """queue_max_size が 0 や文字列など不正な値の場合、SystemExit(1) になるか"""
    config_data = {
        "runtime": {
            "default_action": "allow",
            "queue_max_size": 0  # 1以上である必要がある
        }
    }
    yaml_path = create_temp_yaml(config_data)
    
    try:
        with pytest.raises(SystemExit) as excinfo:
            load_yaml_config(yaml_path)
        assert excinfo.value.code == 1
    finally:
        os.remove(yaml_path)
