from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from playwright.async_api import Locator, Page

from .browser import close_context, create_context, ensure_login, pause_if_verification_needed
from .utils import ensure_directory


FAVORITES_URL = "https://purchase.1688.com/favorites/favorite_offer.htm"
FAVORITES_LIST_SELECTOR = ".favorite-offers-offer-list-content"
FAVORITES_CARD_SELECTOR = ".favorite-offers-offer"
PAGINATION_SELECTOR = ".favorite-offers-offer-list-page-content"
NEXT_PAGE_SELECTOR = f"{PAGINATION_SELECTOR} .next-pagination-item.next"
DEFAULT_OUTPUT_BASENAME = "favorite_links"


@dataclass(slots=True)
class FavoriteExportOptions:
    profile_dir: str = "chrome_profile"
    output: str = "output"
    limit: int = 0
    headless: bool = False
    channel: str = "chrome"


@dataclass(slots=True)
class FavoriteItem:
    title: str
    url: str


@dataclass(slots=True)
class FavoriteExportResult:
    count: int
    output_path: Path


async def export_favorites_to_excel(options: FavoriteExportOptions) -> FavoriteExportResult:
    if options.limit < 0:
        raise ValueError("limit 不能小于 0")

    output_target = Path(options.output).expanduser().resolve()
    output_path = _resolve_output_path(output_target)

    context = None
    try:
        context, page = await create_context(
            Path(options.profile_dir).expanduser().resolve(),
            headless=options.headless,
            channel=options.channel or None,
        )
        await ensure_login(page)
        await page.goto(FAVORITES_URL, wait_until="domcontentloaded", timeout=60_000)
        await page.wait_for_timeout(3_000)
        await pause_if_verification_needed(page, target_url=FAVORITES_URL)

        items = await _collect_favorite_items(page, limit=options.limit)
        _write_items_to_excel(output_path, items)
        return FavoriteExportResult(count=len(items), output_path=output_path)
    finally:
        if context is not None:
            await close_context(context)


async def _collect_favorite_items(page: Page, *, limit: int) -> list[FavoriteItem]:
    results: list[FavoriteItem] = []
    seen_urls: set[str] = set()
    page_number = 1

    while True:
        await _wait_for_favorites_list(page)
        page_items = await _extract_items_from_current_page(page)

        added_this_page = 0
        for item in page_items:
            if not item.url or item.url in seen_urls:
                continue
            seen_urls.add(item.url)
            results.append(item)
            added_this_page += 1
            if limit > 0 and len(results) >= limit:
                return results

        if added_this_page == 0:
            return results

        next_button = page.locator(NEXT_PAGE_SELECTOR).first
        if not await _can_go_next(next_button):
            return results

        first_url = page_items[0].url if page_items else ""
        await next_button.click()
        page_number += 1
        await _wait_for_next_page(page, previous_first_url=first_url, page_number=page_number)
        await pause_if_verification_needed(page, target_url=FAVORITES_URL)


async def _wait_for_favorites_list(page: Page) -> None:
    await page.locator(FAVORITES_LIST_SELECTOR).first.wait_for(state="visible", timeout=30_000)
    await page.wait_for_function(
        """selector => {
            const root = document.querySelector(selector);
            return !!root && root.querySelectorAll('.favorite-offers-offer').length > 0;
        }""",
        arg=FAVORITES_LIST_SELECTOR,
        timeout=30_000,
    )
    await page.wait_for_timeout(800)


async def _extract_items_from_current_page(page: Page) -> list[FavoriteItem]:
    rows = await page.locator(FAVORITES_LIST_SELECTOR).first.evaluate(
        """root => {
            const cards = [...root.querySelectorAll('.favorite-offers-offer')];
            return cards.map(card => {
                const link = card.querySelector(
                    'a.favorite-offers-offer-content[href], a[href*="detail.1688.com/offer/"]'
                );
                const title = (
                    card.querySelector('.favorite-offers-offer-title')?.innerText ||
                    link?.innerText ||
                    ''
                ).trim().split('\\n')[0].trim();
                const href = link?.href || '';
                return { title, url: href };
            });
        }"""
    )
    return [FavoriteItem(title=str(row["title"]).strip(), url=_normalize_url(str(row["url"]).strip())) for row in rows]


async def _can_go_next(next_button: Locator) -> bool:
    if await next_button.count() == 0:
        return False
    classes = (await next_button.get_attribute("class") or "").lower()
    disabled_attr = await next_button.get_attribute("disabled")
    aria_disabled = await next_button.get_attribute("aria-disabled")
    return "disabled" not in classes and disabled_attr is None and aria_disabled != "true"


async def _wait_for_next_page(page: Page, *, previous_first_url: str, page_number: int) -> None:
    await page.wait_for_function(
        """({ selector, previousFirstUrl }) => {
            const root = document.querySelector(selector);
            const firstLink = root?.querySelector(
                '.favorite-offers-offer a.favorite-offers-offer-content[href], ' +
                '.favorite-offers-offer a[href*="detail.1688.com/offer/"]'
            );
            if (!firstLink || !firstLink.href) {
                return false;
            }
            return firstLink.href !== previousFirstUrl;
        }""",
        arg={"selector": FAVORITES_LIST_SELECTOR, "previousFirstUrl": previous_first_url},
        timeout=30_000,
    )
    await page.wait_for_timeout(1_000)


def _resolve_output_path(output_target: Path) -> Path:
    if output_target.suffix.lower() == ".xlsx":
        ensure_directory(output_target.parent)
        return output_target

    output_dir = ensure_directory(output_target)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return output_dir / f"{DEFAULT_OUTPUT_BASENAME}_{timestamp}.xlsx"


def _write_items_to_excel(output_path: Path, items: list[FavoriteItem]) -> None:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "收藏商品"

    sheet.append(["商品名", "商品链接"])
    for item in items:
        sheet.append([item.title, item.url])
        link_cell = sheet.cell(row=sheet.max_row, column=2)
        link_cell.hyperlink = item.url
        link_cell.style = "Hyperlink"

    sheet.column_dimensions["A"].width = 60
    sheet.column_dimensions["B"].width = 50
    workbook.save(output_path)


def _normalize_url(url: str) -> str:
    if url.startswith("//"):
        return f"https:{url}"
    return url
