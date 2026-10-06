"""抖音创作者中心导出适配器。"""

from __future__ import annotations

import time as _dya_time
import tempfile as _dya_tempfile
from pathlib import Path as _DyaPath


class DouyinAnalyticsStopError(RuntimeError):
    """需要用户处理登录、风控或页面变化后才能继续。"""


_DOUYIN_CONTENT_MANAGE_URL = "https://creator.douyin.com/creator-micro/content/manage"


def _dya_public_error(exc, fallback):
    text = str(exc or "")
    for secret in ("access_token", "refresh_token", "cookie", "authorization"):
        if secret in text.lower():
            return fallback
    return f"{fallback} : {type(exc).__name__}"


def douyin_export_xlsx(account, owner_user_id):
    """使用当前账号登录态下载一次导出文件，返回临时文件路径。"""
    started_at = _dya_time.perf_counter()
    account_id = account.get("id")
    backend_logger.info(
        "douyin external call started : provider = creator_center | operation = export_metrics | account_id = %s | status = running",
        account_id,
    )
    playwright = browser = context = page = None
    temp_path = None
    succeeded = False
    try:
        from patchright.sync_api import sync_playwright

        cookie_path = _safe_cookie_path(account.get("file_path") or "", owner_user_id=owner_user_id, must_exist=True)
        playwright = sync_playwright().start()
        launch_kwargs = {"headless": False}
        try:
            from conf import LOCAL_CHROME_PATH
            if LOCAL_CHROME_PATH:
                launch_kwargs["executable_path"] = LOCAL_CHROME_PATH
            else:
                launch_kwargs["channel"] = "chrome"
        except ImportError:
            launch_kwargs["channel"] = "chrome"
        browser = playwright.chromium.launch(**launch_kwargs)
        context = browser.new_context(storage_state=str(cookie_path))
        page = context.new_page()
        page.goto(_DOUYIN_CONTENT_MANAGE_URL, wait_until="domcontentloaded", timeout=60_000)
        page.wait_for_timeout(1200)
        body_text = str(page.locator("body").inner_text(timeout=10_000) or "")
        lowered = body_text.lower()
        page_url = str(page.url or "").lower()
        login_url = "passport.douyin.com" in page_url or "/login" in page_url
        stopped_text = ("请登录", "扫码登录", "登录后", "验证码", "安全验证", "风险提示", "访问频繁", "操作频繁", "请求过于频繁", "稍后再试", "限流", "风控")
        stopped_lower = ("captcha", "verify", "risk control", "rate limit")
        if login_url or any(marker in body_text for marker in stopped_text) or any(marker in lowered for marker in stopped_lower):
            raise DouyinAnalyticsStopError("抖音登录态已失效或页面要求人工验证，请处理后重新调用")
        button = page.get_by_role("button", name="导出数据")
        if not button.count():
            button = page.get_by_text("导出数据", exact=True)
        if not button.count():
            raise DouyinAnalyticsStopError("抖音创作者中心页面结构已变化，未找到导出数据按钮")
        with page.expect_download(timeout=60_000) as download_info:
            button.first.click()
        download = download_info.value
        suffix = ".xlsx" if str(download.suggested_filename or "").lower().endswith(".xlsx") else ".xlsx"
        handle = _dya_tempfile.NamedTemporaryFile(prefix="douyin_metrics_", suffix=suffix, delete=False)
        temp_path = _DyaPath(handle.name)
        handle.close()
        download.save_as(str(temp_path))
        backend_logger.info(
            "douyin external call completed : provider = creator_center | operation = export_metrics | account_id = %s | status = success | duration_ms = %s",
            account_id, round((_dya_time.perf_counter() - started_at) * 1000),
        )
        succeeded = True
        return temp_path
    except DouyinAnalyticsStopError:
        backend_logger.warning(
            "douyin external call failed : provider = creator_center | operation = export_metrics | account_id = %s | status = stopped | duration_ms = %s",
            account_id, round((_dya_time.perf_counter() - started_at) * 1000),
        )
        raise
    except Exception as exc:
        backend_logger.exception(
            "douyin external call failed : provider = creator_center | operation = export_metrics | account_id = %s | status = failed | error_type = %s | duration_ms = %s",
            account_id, type(exc).__name__, round((_dya_time.perf_counter() - started_at) * 1000),
        )
        raise DouyinAnalyticsStopError(_dya_public_error(exc, "抖音创作者中心导出失败")) from exc
    finally:
        if not succeeded and temp_path and temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass
        if context:
            context.close()
        if browser:
            browser.close()
        if playwright:
            playwright.stop()

