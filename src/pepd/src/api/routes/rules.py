from flask import Blueprint, request, jsonify
from api.interfaces.config_requester import ConfigRequester
from common.models import ErrorFormat

from typing import Tuple, Optional, Any, Mapping

rules_bp = Blueprint('rules', __name__)
requester = ConfigRequester()

def _get_json_payload() -> Tuple[Optional[dict[str, Any]], Optional[Tuple[Mapping[str, Any], int]]]:
    """リクエストが正しいJSON形式かどうかの「形」の検証を行う"""
    request_id = ""

    if request.is_json:
        payload = request.get_json(silent=True)
        if isinstance(payload, dict):
            request_id = payload.get("request_id", "")
            return payload, None

    err = ErrorFormat(
        code="E1001_INVALID_ARGUMENT",
        message="Request body must be valid JSON",
        details={},
        request_id=request_id
    ).to_dict()
    return None, (err, 400)

@rules_bp.route('/rules', methods=['POST'])
def post_rules():
    """認可ルール作成"""
    body, error_response = _get_json_payload()
    if error_response or body is None:
        return jsonify(error_response[0] if error_response else {}), error_response[1] if error_response else 400

    response_data, status_code = requester.post_rules(body)
    return jsonify(response_data), status_code

@rules_bp.route('/rules/<rule_id>', methods=['DELETE'])
def delete_rules(rule_id: str):
    """認可ルール取消"""
    response_data, status_code = requester.delete_rules(rule_id)
    return jsonify(response_data), status_code

@rules_bp.route('/rules/<rule_id>', methods=['GET'])
def get_rules(rule_id: str):
    """認可ルール取得(単一)"""
    response_data, status_code = requester.get_rules(rule_id)
    return jsonify(response_data), status_code

@rules_bp.route('/rules', methods=['GET'])
def get_list_rules():
    """認可ルール取得(条件付き一覧)"""
    status = request.args.get('status')
    target_platform = request.args.get('target_platform')

    page_str = request.args.get('page', '1')
    page_size_str = request.args.get('page_size', '10')

    try:
        page = int(page_str)
        page_size = int(page_size_str)
    except ValueError:
        err = ErrorFormat(
            code="E1001_INVALID_ARGUMENT",
            message="page and page_size must be integers",
            details={},
            request_id=""
        ).to_dict()
        return jsonify(err), 400

    response_data, status_code = requester.get_list_rules(status, target_platform, page, page_size)
    return jsonify(response_data), status_code

@rules_bp.route('/rules/<rule_id>/expiry', methods=['PATCH'])
def patch_rules(rule_id: str):
    """有効期限更新"""
    body, error_response = _get_json_payload()
    if error_response or body is None:
        return jsonify(error_response[0] if error_response else {}), error_response[1] if error_response else 400

    response_data, status_code = requester.patch_rules(rule_id, body)
    return jsonify(response_data), status_code

@rules_bp.route('/rules/<rule_id>/status', methods=['GET'])
def get_rules_status(rule_id: str):
    """適用状態取得"""
    response_data, status_code = requester.get_rules_status(rule_id)
    return jsonify(response_data), status_code

@rules_bp.route('/rules/validate', methods=['POST'])
def post_validate_rules():
    """認可ルール適用前検証"""
    body, error_response = _get_json_payload()
    if error_response or body is None:
        return jsonify(error_response[0] if error_response else {}), error_response[1] if error_response else 400

    response_data, status_code = requester.post_validate_rules(body)
    return jsonify(response_data), status_code
