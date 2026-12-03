import argparse
import csv
import datetime
import json
import re
import sys
import time
from typing import Any, Dict
import requests
import yaml
import subprocess
import urllib.request

def replace_placeholders(data: Any, context: Dict[str, str]) -> Any:
    """
    データ内のプレースホルダ（{rule_id}, {now_ms}, {now+5m} 等）を置換する。
    """
    if isinstance(data, str):
        for key, value in context.items():
            data = data.replace(f"{{{key}}}", str(value))

        if "{now_ms}" in data:
            now_ms_str = datetime.datetime.now().strftime("%Y%m%d%H%M%S%f")[:-3]
            data = data.replace("{now_ms}", now_ms_str)

        def time_replacer(match):
            sign = match.group(1)
            amount = match.group(2)
            unit = match.group(3)

            dt = datetime.datetime.now(datetime.timezone.utc)
            if sign and amount and unit:
                val = int(amount)
                delta = datetime.timedelta()
                if unit == 's':
                    delta = datetime.timedelta(seconds=val)
                elif unit == 'm':
                    delta = datetime.timedelta(minutes=val)
                elif unit == 'h':
                    delta = datetime.timedelta(hours=val)
                elif unit == 'd':
                    delta = datetime.timedelta(days=val)

                if sign == '+':
                    dt += delta
                elif sign == '-':
                    dt -= delta

            return dt.isoformat(timespec='seconds').replace("+00:00", "Z")

        data = re.sub(r"\{now(?:([+-])(\d+)([smhd]))?\}", time_replacer, data)
        return data

    elif isinstance(data, list):
        return [replace_placeholders(item, context) for item in data]
    elif isinstance(data, dict):
        return {k: replace_placeholders(v, context) for k, v in data.items()}
    return data


def partial_match(expected: Any, actual: Any) -> bool:
    """
    期待値（expected）が実際の結果（actual）に部分一致するか判定する。
    """
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return False
        for k, v in expected.items():
            if k not in actual or not partial_match(v, actual[k]):
                return False
        return True
    elif isinstance(expected, list):
        if not isinstance(actual, list):
            return False
        if len(expected) == 0:
            return len(actual) == 0
        for expected_item in expected:
            if not any(partial_match(expected_item, actual_item) for actual_item in actual):
                return False
        return True
    else:
        return expected == actual


def extract_variables(response_data: Any, extract_mapping: Dict[str, str], context: Dict[str, str]) -> None:
    """
    JSONレスポンスから指定されたキーの値を抽出し、コンテキスト変数に保存する。
    """
    if not isinstance(response_data, dict):
        return
    for resp_key, var_name in extract_mapping.items():
        if resp_key in response_data:
            context[var_name] = response_data[resp_key]
            print(f"  [抽出] 変数 '{var_name}' に '{response_data[resp_key]}' を保存しました。")


def main() -> None:
    parser = argparse.ArgumentParser(description="PEPD API 総合テストランナー")
    parser.add_argument("--url", required=True, help="ベースURL (例: http://localhost:18080)")
    parser.add_argument("--scenario", required=True, help="実行するシナリオ番号")
    parser.add_argument("--wait", type=int, default=0, help="ステップ間の待機時間 (ミリ秒)")
    args = parser.parse_args()

    yaml_file = f"scenario{args.scenario}.yaml"
    run_timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    csv_file = f"results/result_scenario{args.scenario}_{run_timestamp}.csv"

    try:
        with open(yaml_file, "r", encoding="utf-8") as f:
            scenario_data = yaml.safe_load(f)
    except FileNotFoundError:
        print(f"エラー: 設定ファイル '{yaml_file}' が見つかりません。")
        sys.exit(1)

    scenario_name = scenario_data.get("scenario", f"シナリオ{args.scenario}")
    tests = scenario_data.get("tests", [])

    print(f"=== シナリオ開始: {scenario_name} ===")
    print(f"出力ファイル: {csv_file}")

    with open(csv_file, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["scenario", "test", "path", "inputs", "expected", "応答", "成否"])

        for test in tests:
            test_name = test.get("test", "【NG】テスト名が設定されていません")
            print(f"\n--- テスト開始: {test_name} ---")

            context_vars: Dict[str, str] = {}
            steps = test.get("steps", [])

            for step in steps:
                if "pause" in step:
                    print(f"\n[PAUSE] {step['pause']}")
                    input("準備ができたら Enter キーを押して再開してください...")
                    continue

                if "wait" in step:
                    wait_sec = float(step["wait"])
                    print(f"\n[WAIT] {wait_sec}秒間待機します...")
                    time.sleep(wait_sec)
                    continue

                if "command" in step:
                    cmd = step["command"]
                    print(f"[INFO] コマンドを実行中: {cmd}")
                    res = subprocess.run(cmd, shell=True)
                    if res.returncode != 0:
                        raise RuntimeError(f"コマンド実行に失敗しました (exit={res.returncode}): {cmd}")
                    if "restart pepd" in cmd:
                        print("[INFO] pepd の再起動完了を待機しています...")
                        time.sleep(2)
                        for _ in range(26):
                            try:
                                with urllib.request.urlopen("http://127.0.0.1:18080/rules", timeout=2) as r:
                                    if r.status in (200, 400, 404):
                                        break
                            except Exception:
                                time.sleep(0.5)
                        print("[INFO] pepd の再起動が完了しました。")

                raw_path = step.get("path", "")
                method = step.get("method", "GET").upper()
                inputs = step.get("inputs", None)
                raw_body = step.get("raw_body", None)
                headers = step.get("headers", None)
                expected = replace_placeholders(step.get("expected", {}), context_vars)
                extract = step.get("extract", {})

                path = replace_placeholders(raw_path, context_vars)
                request_payload = replace_placeholders(inputs, context_vars) if inputs is not None else None
                full_url = f"{args.url.rstrip('/')}{path}"

                print(f"実行: [{full_url} {method}] [{context_vars}]")

                try:
                    if raw_body is not None:
                        response = requests.request(
                            method,
                            full_url,
                            data=raw_body.encode("utf-8"),
                            headers=headers or {"Content-Type": "text/plain"}
                        )
                    elif method == "GET":
                        response = requests.get(full_url, params=request_payload, headers=headers)
                    elif method == "DELETE":
                        response = requests.delete(full_url, json=request_payload, headers=headers)
                    elif method == "PATCH":
                        response = requests.patch(full_url, json=request_payload, headers=headers)
                    else:
                        response = requests.post(full_url, json=request_payload, headers=headers)

                    actual_status = response.status_code
                    try:
                        actual_body = response.json()
                    except ValueError:
                        actual_body = response.text

                    is_pass = True
                    reason = []

                    if "status_code" in expected:
                        if actual_status != expected["status_code"]:
                            is_pass = False
                            reason.append(f"Status mismatch, expected:[{expected['status_code']}], actual[{actual_status})][{actual_body}]")

                    if "body" in expected:
                        if not partial_match(expected["body"], actual_body):
                            is_pass = False
                            reason.append(f"Body mismatch, expected[{expected['body']}], actual[{actual_body}]")

                    result_str = f"PASS ({actual_body})" if is_pass else f"FAIL ({', '.join(reason)})"
                    print(f"結果: {result_str} (Status: {actual_status})")

                    input_log = raw_body if raw_body is not None else (
                        json.dumps(request_payload, ensure_ascii=False) if request_payload is not None else ""
                    )
                    writer.writerow([
                        scenario_name,
                        test_name,
                        f"{method} {path}",
                        input_log,
                        json.dumps(expected, ensure_ascii=False),
                        json.dumps(actual_body, ensure_ascii=False) if isinstance(actual_body, (dict, list)) else actual_body,
                        result_str
                    ])

                    if not is_pass:
                        print(f"\n[中断] テストが失敗したため、シナリオの実行を中断します。結果は {csv_file} を確認してください。")
                        sys.exit(1)

                    if is_pass and extract and isinstance(actual_body, dict):
                        extract_variables(actual_body, extract, context_vars)

                except requests.RequestException as e:
                    print(f"通信エラー: {e}")
                    writer.writerow([
                        scenario_name,
                        test_name,
                        f"{method} {path}",
                        raw_body if raw_body is not None else json.dumps(request_payload, ensure_ascii=False),
                        json.dumps(expected, ensure_ascii=False),
                        str(e),
                        "FAIL (Connection Error)"
                    ])
                    print(f"\n[中断] 通信エラーが発生したため、シナリオの実行を中断します。結果は {csv_file} を確認してください。")
                    sys.exit(1)

                if args.wait > 0:
                    time.sleep(args.wait / 1000.0)

    print(f"\n=== シナリオ完了: 結果は {csv_file} に保存されました ===")


if __name__ == "__main__":
    main()
