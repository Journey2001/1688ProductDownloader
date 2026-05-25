from __future__ import annotations

from pathlib import Path

from playwright.async_api import BrowserContext

from .utils import dedupe_keep_order, ensure_directory, sanitize_filename, suffix_from_url


async def download_assets(
    context: BrowserContext,
    urls: list[str],
    target_dir: Path,
    *,
    prefix: str,
    referer: str,
) -> int:
    ensure_directory(target_dir)
    downloaded = 0
    request = context.request

    for index, url in enumerate(dedupe_keep_order(urls), start=1):
        suffix = suffix_from_url(url, default=".jpg")
        filename = sanitize_filename(f"{prefix}_{index:02d}", max_length=40) + suffix
        destination = target_dir / filename
        if destination.exists():
            downloaded += 1
            continue

        try:
            response = await request.get(
                url,
                headers={
                    "Referer": referer,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/132.0.0.0 Safari/537.36"
                    ),
                },
                timeout=30_000,
            )
            if not response.ok:
                continue
            destination.write_bytes(await response.body())
            downloaded += 1
        except Exception:
            continue

    return downloaded


async def download_named_assets(
    context: BrowserContext,
    assets: dict[str, str],
    target_dir: Path,
    *,
    prefix: str,
    referer: str,
) -> int:
    ensure_directory(target_dir)
    downloaded = 0
    request = context.request

    for index, (name, url) in enumerate(assets.items(), start=1):
        suffix = suffix_from_url(url, default=".jpg")
        base_name = sanitize_filename(name, fallback=f"{prefix}_{index:02d}", max_length=80)
        filename = f"{index:02d}_{base_name}{suffix}"
        destination = target_dir / filename
        if destination.exists():
            downloaded += 1
            continue

        try:
            response = await request.get(
                url,
                headers={
                    "Referer": referer,
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/132.0.0.0 Safari/537.36"
                    ),
                },
                timeout=30_000,
            )
            if not response.ok:
                continue
            destination.write_bytes(await response.body())
            downloaded += 1
        except Exception:
            continue

    return downloaded
