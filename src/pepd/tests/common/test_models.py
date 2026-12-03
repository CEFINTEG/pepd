import pytest
from common.models import ErrorFormat

# テスト
def test_error_format_valid_code():
    """定義済みの正しいエラーコードでインスタンス化できるか"""
    err = ErrorFormat(
        code="E1001_INVALID_ARGUMENT",
        message="Invalid input",
        details={},
        request_id="req-001"
    )
    assert err.code == "E1001_INVALID_ARGUMENT"
    assert err.to_dict()["code"] == "E1001_INVALID_ARGUMENT"

# 異常系テスト
def test_error_format_invalid_code():
    """未定義のエラーコードを指定した場合に ValueError が発生するか"""
    
    with pytest.raises(ValueError) as exc_info:
        ErrorFormat(
            code="E9999_TYPO_ERROR",
            message="This should fail",
            details={},
            request_id="req-002"
        )
    
    assert "Invalid error code" in str(exc_info.value)
    assert "E9999_TYPO_ERROR" in str(exc_info.value)
