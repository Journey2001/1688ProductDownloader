from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Callable

from playwright.async_api import BrowserContext, Error, Page, async_playwright

from .utils import ensure_directory


ANTI_BOT_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
window.chrome = window.chrome || { runtime: {} };
Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
Object.defineProperty(navigator, 'languages', { get: () => ['zh-CN', 'zh', 'en-US', 'en'] });
"""


async def create_context(
    profile_dir: Path,
    *,
    headless: bool,
    channel: str | None,
) -> tuple[BrowserContext, Page]:
    playwright = await async_playwright().start()
    normalized_channel = (channel or "").strip() or "chrome"

    try:
        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(ensure_directory(profile_dir)),
            headless=headless,
            channel=normalized_channel,
            viewport={"width": 1440, "height": 960},
            args=[
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
            ],
            ignore_default_args=["--enable-automation"],
        )
    except Error as exc:
        await playwright.stop()
        raise RuntimeError(_build_launch_error_message(profile_dir, normalized_channel, exc)) from exc

    await context.add_init_script(ANTI_BOT_SCRIPT)
    context.set_default_timeout(20_000)
    page = context.pages[0] if context.pages else await context.new_page()
    context._playwright_instance = playwright  # type: ignore[attr-defined]
    return context, page


async def close_context(context: BrowserContext) -> None:
    playwright = getattr(context, "_playwright_instance", None)
    await context.close()
    if playwright:
        await playwright.stop()


async def ensure_login(page: Page, *, manual_confirm: Callable[[str], None] | None = None) -> None:
    await page.goto("https://www.1688.com", wait_until="domcontentloaded")
    await page.wait_for_timeout(2_000)

    needs_manual_login = "login" in page.url.lower() or "verify" in page.url.lower()
    if not needs_manual_login:
        try:
            login_button = page.locator("text=登录").first
            needs_manual_login = await login_button.is_visible(timeout=2_000)
        except Exception:
            needs_manual_login = False

    if needs_manual_login:
        prompt = "\n请在浏览器中完成 1688 登录或验证码验证，完成后再继续。"
        await _wait_for_manual_confirm(prompt, manual_confirm)


async def pause_if_verification_needed(
    page: Page,
    *,
    target_url: str | None = None,
    manual_confirm: Callable[[str], None] | None = None,
) -> bool:
    needs_pause = False
    current_url = page.url.lower()

    if any(token in current_url for token in ("login", "verify", "captcha")):
        needs_pause = True

    if not needs_pause:
        selectors = [
            "#nc_1_wrapper",
            ".nc-container",
            ".baxia-dialog",
            "iframe[src*='captcha']",
            "iframe[src*='verify']",
            "[class*='captcha']",
            "[class*='verify']",
        ]
        for selector in selectors:
            try:
                if await page.locator(selector).first.is_visible(timeout=800):
                    needs_pause = True
                    break
            except Exception:
                continue

    if not needs_pause:
        return False

    prompt = "\n检测到登录或验证码，请在浏览器中手动处理后再继续。"
    await _wait_for_manual_confirm(prompt, manual_confirm)
    await page.wait_for_timeout(2_000)

    if target_url and page.url != target_url:
        try:
            await page.goto(target_url, wait_until="domcontentloaded", timeout=60_000)
            await page.wait_for_timeout(2_000)
        except Exception:
            pass

    return True


async def _wait_for_manual_confirm(prompt: str, manual_confirm: Callable[[str], None] | None) -> None:
    if manual_confirm is None:
        await asyncio.to_thread(input, f"{prompt}\n按回车继续...")
        return
    await asyncio.to_thread(manual_confirm, prompt)


def _build_launch_error_message(profile_dir: Path, channel: str, exc: Exception) -> str:
    message = str(exc)
    tips = [
        f"浏览器启动失败。当前使用的浏览器通道是: {channel}",
        f"登录态目录是: {profile_dir}",
    ]

    lowered = message.lower()
    if "access is denied" in lowered or "拒绝访问" in message:
        tips.append("这通常是登录态目录正在被别的 Chrome/Chromium 进程占用，或者当前浏览器通道和该目录不兼容。")
        tips.append("请先关闭所有 Chrome、Chromium 和 1688 相关浏览器窗口后重试。")
    tips.append("如果仍然失败，可以把“浏览器登录态目录”换成一个新的空目录，再重新登录 1688。")
    tips.append(f"原始错误: {message}")
    return "\n".join(tips)
