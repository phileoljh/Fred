import os
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests
from dotenv import load_dotenv

# ==========================================
# 環境變數載入 (.env)
# ==========================================
# 明確指定載入與本腳本同目錄下的 .env，避免因執行時的工作目錄不同而找不到設定檔
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)


def _get_required_env(name: str) -> str:
    """讀取必填環境變數，若未設定或為空值則拋出明確錯誤。"""
    value = (os.getenv(name) or "").strip()
    if not value:
        raise ValueError(f"缺少必要環境變數 {name}，請先於 {ENV_PATH} 中設定後再執行。")
    return value


def _get_int_env(name: str, default: int) -> int:
    """安全讀取整數型態環境變數，若留空則回傳預設值，格式錯誤或負數則拋出錯誤。"""
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError as exc:
        raise ValueError(f"環境變數 {name} 必須為整數，目前數值為：{raw!r}") from exc
    if parsed < 0:
        raise ValueError(f"環境變數 {name} 不可為負數，目前數值為：{parsed}")
    return parsed


def _get_bool_env(name: str, default: bool) -> bool:
    """安全讀取布林型態環境變數，避免非預期字串造成誤判。"""
    raw = (os.getenv(name) or "").strip().lower()
    if not raw:
        return default
    if raw in ("true", "1", "yes", "y", "on"):
        return True
    if raw in ("false", "0", "no", "n", "off"):
        return False
    raise ValueError(f"環境變數 {name} 必須為布林值 (true/false)，目前數值為：{raw!r}")


# Cloudflare 帳號 ID 與 API 權杖（必填，皆從 .env 讀取，嚴禁寫死於程式碼中）
ACCOUNT_ID = _get_required_env("CF_ACCOUNT_ID")
API_TOKEN = _get_required_env("CF_API_TOKEN")
# Cloudflare Pages 專案名稱（選填，預設為 fred-epv）
PROJECT_NAME = (os.getenv("CF_PROJECT_NAME") or "fred-epv").strip()

# 部署保留策略參數（皆可於 .env 覆寫）
KEEP_COUNT = _get_int_env("KEEP_COUNT", 10)
KEEP_DAYS = _get_int_env("KEEP_DAYS", 14)
# 模擬執行開關：預設為 True（只列出待刪清單不實際刪除），確認無誤後再於 .env 設為 false
DRY_RUN = _get_bool_env("DRY_RUN", True)

BASE_URL = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/pages/projects/{PROJECT_NAME}/deployments"
HEADERS = {
    "Authorization": f"Bearer {API_TOKEN}",
    "Content-Type": "application/json",
}

def fetch_all_deployments():
    deployments = []
    page = 1
    per_page = 25
    while True:
        resp = requests.get(BASE_URL, headers=HEADERS, params={"page": page, "per_page": per_page}, timeout=30)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("success"):
            raise RuntimeError(f"API error: {payload.get('errors')}")
        items = payload.get("result", [])
        if not items:
            break
        deployments.extend(items)
        if len(items) < per_page:
            break
        page += 1
    return deployments

def delete_deployment(dep_id: str):
    url = f"{BASE_URL}/{dep_id}"
    for attempt in range(4):
        resp = requests.delete(url, headers=HEADERS, timeout=30)
        if resp.status_code in (200, 204):
            return True, resp.status_code
        if resp.status_code == 429:
            retry_after = int(resp.headers.get("Retry-After", 2 ** attempt))
            time.sleep(retry_after)
            continue
        return False, f"{resp.status_code}: {resp.text}"
    return False, "429 rate limit exceeded after retries"

def _extract_commit_message(dep: dict) -> str:
    """從 Cloudflare Pages 部署資料安全擷取 Git Commit Message 首行標題。"""
    trigger = dep.get("deployment_trigger") or {}
    metadata = trigger.get("metadata") or {}
    raw_message = metadata.get("commit_message")
    if not isinstance(raw_message, str):
        return "(無 commit message)"
    lines = [line.strip() for line in raw_message.splitlines() if line.strip()]
    return lines[0] if lines else "(無 commit message)"


def main():
    all_deps = fetch_all_deployments()
    # 依建立時間由新到舊排序
    all_deps.sort(key=lambda d: d.get("created_on", ""), reverse=True)

    cutoff_time = datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)
    candidates = []

    for idx, dep in enumerate(all_deps):
        if idx == 0 or idx < KEEP_COUNT:
            continue
        created_str = dep.get("created_on", "")
        try:
            created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
        except ValueError:
            continue
        if created_dt < cutoff_time:
            commit_msg = _extract_commit_message(dep)
            candidates.append((dep["id"], created_str, commit_msg, dep.get("url", "")))

    print(f"Total deployments: {len(all_deps)} | Candidates to delete: {len(candidates)} | DRY_RUN={DRY_RUN}")
    for dep_id, created_str, commit_msg, url in candidates:
        print(f"  - {dep_id} | {created_str} | {url} | {commit_msg}")

    if DRY_RUN or not candidates:
        return

    for dep_id, created_str, commit_msg, _ in candidates:
        ok, info = delete_deployment(dep_id)
        print(f"DELETE {dep_id} ({created_str}) -> ok={ok}, status={info} | {commit_msg}")
        time.sleep(0.3)

if __name__ == "__main__":
    main()