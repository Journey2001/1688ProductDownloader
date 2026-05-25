from __future__ import annotations

import html as html_lib
import json
import re
from pathlib import Path
from typing import Any

from playwright.async_api import Page

from .models import ProductArtifacts, ProductTask
from .utils import dedupe_keep_order


TITLE_SELECTORS = [
    "h1",
    "[class*='title']",
    ".title-text",
]


async def capture_page_evidence(page: Page, item_dir: Path) -> None:
    html_path = item_dir / "page.html"
    screenshot_path = item_dir / "page.png"
    html_path.write_text(await page.content(), encoding="utf-8")
    await page.screenshot(path=str(screenshot_path), full_page=True)


async def extract_artifacts(page: Page, task: ProductTask) -> ProductArtifacts:
    html = await page.content()
    structured = await _extract_structured_payload(page, html)

    title = structured["title"] or await _extract_title(page)
    main_images = dedupe_keep_order([_normalize_url(url) for url in structured["main_images"]])
    sku_images = {
        name: _normalize_url(url)
        for name, url in structured["sku_images"].items()
        if name and _normalize_url(url)
    }
    sku_props = _normalize_sku_props(
        structured["sku_props"],
        structured["packaging_rows"],
        structured["sku_details"],
        sku_images,
    )
    sku_details = _normalize_sku_details(structured["sku_details"], sku_images)
    videos = dedupe_keep_order([_normalize_url(url) for url in structured["videos"]])
    detail_images = dedupe_keep_order([_normalize_url(url) for url in structured["detail_images"]])

    if not main_images:
        main_images = _fallback_main_images_from_html(html)
    if not detail_images:
        detail_images = _fallback_detail_images_from_html(html)
    if not sku_details and sku_images:
        sku_details = [
            {
                "spec_attrs": name,
                "price": "",
                "original_price": "",
                "can_book_count": "",
                "sale_count": "",
                "sku_id": "",
                "image_url": url,
            }
            for name, url in sku_images.items()
        ]

    all_images = dedupe_keep_order(main_images + list(sku_images.values()) + detail_images)

    return ProductArtifacts(
        title=title or task.source_name,
        current_url=page.url,
        detail_url=structured["detail_url"],
        display_freight=structured["display_freight"],
        min_order_quantity=structured["min_order_quantity"],
        sku_props=sku_props,
        sku_display_order=structured["sku_display_order"],
        sku_weights=structured["sku_weights"],
        product_attributes=structured["product_attributes"],
        packaging_rows=structured["packaging_rows"],
        main_images=main_images,
        detail_images=detail_images,
        sku_images=sku_images,
        sku_details=sku_details,
        videos=videos,
        all_images=all_images,
    )


def write_metadata(item_dir: Path, task: ProductTask, artifacts: ProductArtifacts) -> None:
    payload: dict[str, Any] = {
        "row_number": task.row_number,
        "source_name": task.source_name,
        "source_url": task.url,
        "current_url": artifacts.current_url,
        "title": artifacts.title,
        "detail_url": artifacts.detail_url,
        "display_freight": artifacts.display_freight,
        "min_order_quantity": artifacts.min_order_quantity,
        "sku_props": artifacts.sku_props,
        "sku_display_order": artifacts.sku_display_order,
        "sku_weights": artifacts.sku_weights,
        "product_attributes": artifacts.product_attributes,
        "packaging_rows": artifacts.packaging_rows,
        "main_images": artifacts.main_images,
        "detail_images": artifacts.detail_images,
        "sku_images": artifacts.sku_images,
        "sku_details": artifacts.sku_details,
        "videos": artifacts.videos,
        "all_images": artifacts.all_images,
    }
    (item_dir / "metadata.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


async def _extract_title(page: Page) -> str:
    for selector in TITLE_SELECTORS:
        try:
            text = await page.locator(selector).first.text_content(timeout=2_000)
            if text and text.strip():
                return text.strip()
        except Exception:
            continue
    try:
        return (await page.title()).strip()
    except Exception:
        return ""


async def _extract_structured_payload(page: Page, html: str) -> dict[str, Any]:
    payload = {
        "title": "",
        "main_images": [],
        "sku_images": {},
        "sku_details": [],
        "sku_props": [],
        "detail_url": "",
        "detail_images": [],
        "videos": [],
        "display_freight": None,
        "min_order_quantity": None,
        "sku_display_order": [],
        "sku_weights": {},
        "product_attributes": {},
        "packaging_rows": [],
    }

    try:
        data = await page.evaluate(
            """
            () => {
              const result = (window.context || {}).result || {};
              const data = result.data || {};
              const globalData = (result.global || {}).globalData || {};
              const model = globalData.model || {};
              const gallery = (data.gallery || {}).fields || {};
              const description = (data.description || {}).fields || {};
              const wirelessVideo = model.wirelessVideo || {};
              const tradeModel = model.tradeModel || data.tradeModel || {};
              const shippingServices = (data.shippingServices || {}).fields || {};
              const freightInfo = shippingServices.freightInfo || {};
              const skuImages = {};
              const skuDetails = [];
              const skuProps = [];
              const skuDisplayOrder = [];
              const skuWeights = {};
              const productAttributes = {};
              for (const prop of model.skuProps || []) {
                const propName = prop.prop || prop.name || '';
                const values = [];
                for (const item of prop.value || []) {
                  if (item.name) {
                    skuDisplayOrder.push(String(item.name));
                    values.push({
                      name: String(item.name),
                      imageUrl: item.imageUrl || '',
                    });
                  }
                  if (item.name && item.imageUrl && !skuImages[item.name]) {
                    skuImages[item.name] = item.imageUrl;
                  }
                }
                if (propName || values.length) {
                  skuProps.push({
                    name: String(propName || `sku${skuProps.length + 1}`),
                    values,
                  });
                }
              }
              const skuMap = tradeModel.skuMap || ((tradeModel.tradeWithoutPromotion || {}).skuMapOriginal) || [];
              for (const sku of skuMap) {
                skuDetails.push({
                  specAttrs: sku.specAttrs || '',
                  price: sku.discountPrice == null ? String(sku.price || '') : String(sku.discountPrice),
                  originalPrice: sku.price == null ? '' : String(sku.price),
                  canBookCount: sku.canBookCount == null ? '' : String(sku.canBookCount),
                  saleCount: sku.saleCount == null ? '' : String(sku.saleCount),
                  skuId: sku.skuId == null ? '' : String(sku.skuId),
                });
              }
              for (const [skuId, weight] of Object.entries(freightInfo.skuWeight || {})) {
                if (skuId && weight != null && weight !== '') {
                  skuWeights[String(skuId)] = Number(weight);
                }
              }
              for (const [key, value] of Object.entries(model.offerIDatacenterSellInfo || {})) {
                if (value) {
                  productAttributes[key] = String(value);
                }
              }
              document.querySelectorAll('#productAttributes tr').forEach((row) => {
                const cells = Array.from(row.querySelectorAll('th, td'))
                  .map((cell) => (cell.innerText || '').replace(/\\s+/g, ' ').trim())
                  .filter(Boolean);
                for (let index = 0; index + 1 < cells.length; index += 2) {
                  if (cells[index] && cells[index + 1] && !productAttributes[cells[index]]) {
                    productAttributes[cells[index]] = cells[index + 1];
                  }
                }
              });
              const packagingScale = ((data.productPackInfo || {}).fields || {}).pieceWeightScale || {};
              const packagingColumns = (packagingScale.columnList || [])
                .map((column) => ({ label: column.label || column.name || '', name: column.name || '' }))
                .filter((column) => column.label && column.name);
              let packagingRows = (packagingScale.pieceWeightScaleInfo || []).map((row) => {
                const result = {};
                for (const column of packagingColumns) {
                  result[column.label] = row[column.name] == null ? '' : String(row[column.name]);
                }
                if (row.skuId != null && row.skuId !== '') {
                  result.sku_id = String(row.skuId);
                }
                return result;
              });
              if (!packagingRows.length) {
                const table = document.querySelector('#productPackInfo table');
                if (table) {
                  const headers = Array.from(table.querySelectorAll('thead th'))
                    .map((cell) => (cell.innerText || '').replace(/\\s+/g, ' ').trim())
                    .filter(Boolean);
                  const rows = Array.from(table.querySelectorAll('tbody tr'));
                  packagingRows = rows.map((row) => {
                    const values = Array.from(row.querySelectorAll('td'))
                      .map((cell) => (cell.innerText || '').replace(/\\s+/g, ' ').trim());
                    const result = {};
                    values.forEach((value, index) => {
                      const key = headers[index] || `字段${index + 1}`;
                      result[key] = value;
                    });
                    return result;
                  }).filter((row) => Object.keys(row).length);
                }
              }
              if (!skuProps.length && packagingColumns.length && packagingScale.pieceWeightScaleInfo) {
                const skuColumns = packagingColumns.filter((column) => /^sku\\d+$/i.test(column.name || ''));
                for (const column of skuColumns) {
                  const values = [];
                  const seenValues = new Set();
                  for (const row of packagingScale.pieceWeightScaleInfo || []) {
                    const rawValue = row[column.name];
                    const text = rawValue == null ? '' : String(rawValue).trim();
                    if (!text || seenValues.has(text)) {
                      continue;
                    }
                    seenValues.add(text);
                    values.push({ name: text, imageUrl: '' });
                  }
                  if (column.label || values.length) {
                    skuProps.push({
                      name: String(column.label || column.name || `sku${skuProps.length + 1}`),
                      values,
                    });
                  }
                }
              }
              const videos = [];
              if (wirelessVideo.videoUrls) {
                for (const key of Object.keys(wirelessVideo.videoUrls)) {
                  const value = wirelessVideo.videoUrls[key];
                  if (value) videos.push(value);
                }
              }
              return {
                title: model.subject || '',
                mainImages: gallery.mainImage || [],
                skuProps,
                skuImages,
                skuDetails,
                detailUrl: description.detailUrl || '',
                videos,
                displayFreight: freightInfo.totalCost ?? shippingServices.totalCost ?? shippingServices.postFeeValue ?? null,
                minOrderQuantity: tradeModel.beginAmount ?? null,
                skuDisplayOrder,
                skuWeights,
                productAttributes,
                packagingRows,
              };
            }
            """
        )
        payload["title"] = data.get("title", "")
        payload["main_images"] = data.get("mainImages", [])
        payload["sku_props"] = data.get("skuProps", [])
        payload["sku_images"] = data.get("skuImages", {})
        payload["sku_details"] = data.get("skuDetails", [])
        payload["detail_url"] = data.get("detailUrl", "")
        payload["videos"] = data.get("videos", [])
        payload["display_freight"] = _to_float(data.get("displayFreight"))
        payload["min_order_quantity"] = _to_int(data.get("minOrderQuantity"))
        payload["sku_display_order"] = _normalize_string_list(data.get("skuDisplayOrder"))
        payload["sku_weights"] = _normalize_sku_weights(data.get("skuWeights"))
        payload["product_attributes"] = data.get("productAttributes", {})
        payload["packaging_rows"] = data.get("packagingRows", [])
    except Exception:
        payload["title"] = _extract_first_match(html, r'"subject":"([^"]+)"')
        payload["main_images"] = _extract_urls_with_regex(
            _extract_first_match(html, r'"mainImage":\[(.*?)\]'),
            image_only=True,
        )
        payload["sku_props"] = []
        payload["sku_images"] = _extract_sku_images_from_html(html)
        payload["sku_details"] = _extract_sku_details_from_html(html)
        payload["detail_url"] = _extract_first_match(html, r'"detailUrl":"([^"]+)"')
        payload["videos"] = _extract_urls_with_regex(html, video_only=True)
        payload["display_freight"] = _extract_display_freight_from_html(html)
        payload["min_order_quantity"] = _extract_min_order_quantity_from_html(html)
        payload["sku_display_order"] = _extract_sku_display_order_from_html(html)
        payload["sku_weights"] = _extract_sku_weights_from_html(html)
        payload["product_attributes"] = _extract_product_attributes_from_html(html)
        payload["packaging_rows"] = _extract_packaging_rows_from_html(html)

    if not payload["title"]:
        payload["title"] = _extract_first_match(html, r'"subject":"([^"]+)"')
    if not payload["main_images"]:
        payload["main_images"] = _extract_urls_with_regex(
            _extract_first_match(html, r'"mainImage":\[(.*?)\]'),
            image_only=True,
        )
    if not payload["sku_images"]:
        payload["sku_images"] = _extract_sku_images_from_html(html)
    if not payload["sku_details"]:
        payload["sku_details"] = _extract_sku_details_from_html(html)
    if not payload["sku_props"]:
        payload["sku_props"] = _extract_sku_props_from_html(html)
    if not payload["detail_url"]:
        payload["detail_url"] = _extract_first_match(html, r'"detailUrl":"([^"]+)"')
    if not payload["videos"]:
        payload["videos"] = _extract_video_urls_from_html(html)
    if payload["display_freight"] is None:
        payload["display_freight"] = _extract_display_freight_from_html(html)
    if payload["min_order_quantity"] is None:
        payload["min_order_quantity"] = _extract_min_order_quantity_from_html(html)
    if not payload["sku_display_order"]:
        payload["sku_display_order"] = _extract_sku_display_order_from_html(html)
    if not payload["sku_weights"]:
        payload["sku_weights"] = _extract_sku_weights_from_html(html)
    if not payload["product_attributes"]:
        payload["product_attributes"] = _extract_product_attributes_from_html(html)
    if not payload["packaging_rows"]:
        payload["packaging_rows"] = _extract_packaging_rows_from_html(html)
    if not payload["sku_props"]:
        payload["sku_props"] = _normalize_sku_props(
            [],
            payload["packaging_rows"],
            payload["sku_details"],
            payload["sku_images"],
        )

    if payload["detail_url"]:
        detail_html = await _fetch_text(page, payload["detail_url"])
        payload["detail_images"] = _extract_detail_images_from_detail_html(detail_html)

    return payload


def _extract_urls_with_regex(
    html: str,
    *,
    image_only: bool = False,
    video_only: bool = False,
) -> list[str]:
    pattern = r"https?:\/\/[^\"'<>\s]+"
    candidates = re.findall(pattern, html, flags=re.IGNORECASE)
    results: list[str] = []
    for candidate in candidates:
        lowered = candidate.lower()
        if image_only and not re.search(r"\.(jpg|jpeg|png|webp|gif)", lowered):
            continue
        if video_only and not re.search(r"\.(mp4|m3u8)", lowered):
            continue
        if not video_only and "alicdn.com" not in lowered and "1688.com" not in lowered:
            continue
        results.append(candidate)
    return results


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    normalized = url.strip().replace("&quot;);", "").replace("&quot;", "")
    if normalized.startswith("//"):
        normalized = f"https:{normalized}"
    normalized = normalized.replace("\\/", "/")
    if "?" in normalized:
        normalized = normalized.split("?", 1)[0]
    normalized = normalized.rstrip(')"\' \\')
    if normalized.endswith(".webp"):
        normalized = normalized[:-5]
    if normalized.endswith("_"):
        normalized = normalized[:-1]
    return normalized


def _extract_first_match(text: str, pattern: str) -> str:
    match = re.search(pattern, text, flags=re.DOTALL)
    if not match:
        return ""
    return match.group(1).replace("\\/", "/")


def _extract_sku_images_from_html(html: str) -> dict[str, str]:
    result: dict[str, str] = {}
    sku_block = _extract_first_match(html, r'"skuProps":\[(.*?)\],"status"')
    if not sku_block:
        return result
    for url, name in re.findall(r'"imageUrl":"([^"]+)","name":"([^"]+)"', sku_block):
        normalized = _normalize_url(url)
        if name and normalized and name not in result:
            result[name] = normalized
    return result


def _extract_sku_props_from_html(html: str) -> list[dict[str, Any]]:
    block = _extract_first_match(html, r'"skuProps":(\[.*?\]),"status"')
    if not block:
        return []

    try:
        payload = json.loads(block)
    except Exception:
        return []

    if not isinstance(payload, list):
        return []

    result: list[dict[str, Any]] = []
    for index, raw_prop in enumerate(payload, start=1):
        if not isinstance(raw_prop, dict):
            continue
        prop_name = html_lib.unescape(str(raw_prop.get("prop") or raw_prop.get("name") or "")).strip() or f"sku{index}"
        values: list[dict[str, str]] = []
        raw_values = raw_prop.get("value") or raw_prop.get("values") or []
        if isinstance(raw_values, list):
            for raw_value in raw_values:
                if not isinstance(raw_value, dict):
                    continue
                value_name = html_lib.unescape(str(raw_value.get("name") or "")).strip()
                image_url = _normalize_url(str(raw_value.get("imageUrl") or raw_value.get("image_url") or ""))
                if not value_name:
                    continue
                values.append({"name": value_name, "image_url": image_url})
        result.append({"name": prop_name, "values": values})
    return result


def _extract_video_urls_from_html(html: str) -> list[str]:
    direct = _extract_urls_with_regex(html, video_only=True)
    if direct:
        return direct

    results: list[str] = []
    for pattern in [
        r'"videoUrls":\{"ios":"([^"]+)"',
        r'"videoUrls":\{.*?"android":"([^"]+)"',
    ]:
        value = _extract_first_match(html, pattern)
        if value:
            results.append(value)
    return dedupe_keep_order([_normalize_url(url) for url in results])


def _extract_sku_details_from_html(html: str) -> list[dict[str, str]]:
    trade_model_match = re.search(r'"tradeModel":(\{.*?\}),"verticalBizType"', html, flags=re.DOTALL)
    if not trade_model_match:
        return []

    try:
        payload = json.loads(trade_model_match.group(1))
    except Exception:
        return []

    sku_map = payload.get("skuMap") or ((payload.get("tradeWithoutPromotion") or {}).get("skuMapOriginal")) or []
    details: list[dict[str, str]] = []
    for sku in sku_map:
        details.append(
            {
                "spec_attrs": "" if sku.get("specAttrs") is None else str(sku.get("specAttrs")),
                "price": "" if sku.get("discountPrice") is None else str(sku.get("discountPrice")),
                "original_price": "" if sku.get("price") is None else str(sku.get("price")),
                "can_book_count": "" if sku.get("canBookCount") is None else str(sku.get("canBookCount")),
                "sale_count": "" if sku.get("saleCount") is None else str(sku.get("saleCount")),
                "sku_id": "" if sku.get("skuId") is None else str(sku.get("skuId")),
                "image_url": "",
            }
        )
    return details


def _extract_product_attributes_from_html(html: str) -> dict[str, str]:
    result: dict[str, str] = {}

    data_center_match = re.search(r'"offerIDatacenterSellInfo":(\{.*?\}),"offerId"', html, flags=re.DOTALL)
    if data_center_match:
        try:
            payload = json.loads(data_center_match.group(1))
            for key, value in payload.items():
                if isinstance(value, str) and value and key != "sellPointModel":
                    result[key] = value
        except Exception:
            pass

    dom_section_match = re.search(r'<div id="productAttributes".*?</table></div></div></div></div>', html, flags=re.DOTALL)
    if dom_section_match:
        section = dom_section_match.group(0)
        pairs = re.findall(r'<span>([^<]+)</span></td><td class="ant-table-cell"><span>([^<]+)</span>', section)
        for key, value in pairs:
            clean_key = key.strip()
            clean_value = value.strip()
            if clean_key and clean_value and clean_key not in result:
                result[clean_key] = clean_value

    return result


def _extract_display_freight_from_html(html: str) -> float | None:
    for pattern in [
        r'"freightInfo":\{.*?"totalCost":([0-9]+(?:\.[0-9]+)?)',
        r'"postFeeValue":([0-9]+(?:\.[0-9]+)?)',
    ]:
        value = _extract_first_match(html, pattern)
        parsed = _to_float(value)
        if parsed is not None:
            return parsed
    return None


def _extract_min_order_quantity_from_html(html: str) -> int | None:
    for pattern in [
        r'"beginAmount":([0-9]+)',
        r'"beginNum":([0-9]+)',
    ]:
        value = _extract_first_match(html, pattern)
        parsed = _to_int(value)
        if parsed is not None:
            return parsed
    return None


def _extract_sku_weights_from_html(html: str) -> dict[str, float]:
    match = re.search(r'"skuWeight":(\{.*?\})', html, flags=re.DOTALL)
    if not match:
        return {}
    try:
        payload = json.loads(match.group(1))
    except Exception:
        return {}
    return _normalize_sku_weights(payload)


def _extract_sku_display_order_from_html(html: str) -> list[str]:
    sku_block = _extract_first_match(html, r'"skuProps":\[(.*?)\],"status"')
    if not sku_block:
        return []
    names = re.findall(r'"name":"([^"]+)"', sku_block)
    return _normalize_string_list(names)


def _extract_packaging_rows_from_html(html: str) -> list[dict[str, str]]:
    columns_match = re.search(r'"columnList":(\[.*?\])\}\},"id":"productPackInfo"', html, flags=re.DOTALL)
    rows_match = re.search(r'"pieceWeightScaleInfo":(\[.*?\]),"columnList"', html, flags=re.DOTALL)
    result: list[dict[str, str]] = []
    if columns_match and rows_match:
        try:
            columns = json.loads(columns_match.group(1))
            rows = json.loads(rows_match.group(1))
            column_defs = [
                {"label": column.get("label") or column.get("name"), "name": column.get("name")}
                for column in columns
                if column.get("label") or column.get("name")
            ]

            for row in rows:
                normalized_row: dict[str, str] = {}
                for column in column_defs:
                    name = column.get("name")
                    label = column.get("label")
                    if not name or not label:
                        continue
                    normalized_row[str(label)] = "" if row.get(name) is None else str(row.get(name))
                if row.get("skuId") is not None:
                    normalized_row["sku_id"] = str(row.get("skuId"))
                if normalized_row:
                    result.append(normalized_row)
        except Exception:
            result = []

    if result:
        return result

    section_match = re.search(
        r'<div id="productPackInfo".*?<table>(.*?)</table>',
        html,
        flags=re.DOTALL,
    )
    if not section_match:
        return []

    table_html = section_match.group(1)
    headers = [
        _strip_html_tags(value)
        for value in re.findall(r'<th[^>]*>(.*?)</th>', table_html, flags=re.DOTALL)
    ]
    headers = [header for header in headers if header]
    rows: list[dict[str, str]] = []
    for row_html in re.findall(r'<tr[^>]*>(.*?)</tr>', table_html, flags=re.DOTALL):
        cells = [
            _strip_html_tags(value)
            for value in re.findall(r'<td[^>]*>(.*?)</td>', row_html, flags=re.DOTALL)
        ]
        cells = [cell for cell in cells if cell]
        if not cells:
            continue
        row: dict[str, str] = {}
        for index, cell in enumerate(cells):
            key = headers[index] if index < len(headers) else f"字段{index + 1}"
            row[key] = cell
        rows.append(row)
    return rows


def _strip_html_tags(value: str) -> str:
    text = re.sub(r"<[^>]+>", " ", value)
    text = text.replace("&nbsp;", " ")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _normalize_sku_details(raw_rows: list[dict[str, Any]], sku_images: dict[str, str]) -> list[dict[str, str]]:
    normalized_rows: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for raw_row in raw_rows:
        spec_attrs = html_lib.unescape(str(raw_row.get("spec_attrs") or raw_row.get("specAttrs") or "").strip())
        price = str(raw_row.get("price") or "").strip()
        original_price = str(raw_row.get("original_price") or raw_row.get("originalPrice") or "").strip()
        can_book_count = str(raw_row.get("can_book_count") or raw_row.get("canBookCount") or "").strip()
        sale_count = str(raw_row.get("sale_count") or raw_row.get("saleCount") or "").strip()
        sku_id = str(raw_row.get("sku_id") or raw_row.get("skuId") or "").strip()
        image_url = _normalize_url(str(raw_row.get("image_url") or raw_row.get("imageUrl") or sku_images.get(spec_attrs, "")))
        dedupe_key = (spec_attrs, price or original_price, sku_id)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        normalized_rows.append(
            {
                "spec_attrs": spec_attrs,
                "price": price,
                "original_price": original_price,
                "can_book_count": can_book_count,
                "sale_count": sale_count,
                "sku_id": sku_id,
                "image_url": image_url,
            }
        )
    return normalized_rows


def _normalize_sku_weights(raw_weights: Any) -> dict[str, float]:
    if not isinstance(raw_weights, dict):
        return {}
    normalized: dict[str, float] = {}
    for sku_id, value in raw_weights.items():
        parsed = _to_float(value)
        if parsed is None:
            continue
        normalized[str(sku_id)] = parsed
    return normalized


def _normalize_string_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    normalized: list[str] = []
    for value in values:
        text = html_lib.unescape(str(value or "").strip())
        if text:
            normalized.append(text)
    return normalized


def _normalize_text(value: Any) -> str:
    return re.sub(r"\s+", "", html_lib.unescape(str(value or "")).strip().lower())


def _normalize_sku_props(
    raw_props: Any,
    packaging_rows: list[dict[str, Any]],
    sku_details: list[dict[str, Any]],
    sku_images: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    sku_images = sku_images or {}
    normalized: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    if isinstance(raw_props, list):
        for index, raw_prop in enumerate(raw_props, start=1):
            if not isinstance(raw_prop, dict):
                continue
            name = html_lib.unescape(str(raw_prop.get("name") or raw_prop.get("prop") or "")).strip()
            values: list[dict[str, str]] = []
            seen_values: set[str] = set()
            raw_values = raw_prop.get("values") or raw_prop.get("value") or []
            if isinstance(raw_values, list):
                for raw_value in raw_values:
                    if isinstance(raw_value, dict):
                        value_name = html_lib.unescape(
                            str(raw_value.get("name") or raw_value.get("value") or "")
                        ).strip()
                        image_url = _normalize_url(
                            str(raw_value.get("image_url") or raw_value.get("imageUrl") or "")
                        )
                    else:
                        value_name = html_lib.unescape(str(raw_value or "")).strip()
                        image_url = ""
                    if not value_name or value_name in seen_values:
                        continue
                    seen_values.add(value_name)
                    values.append({"name": value_name, "image_url": image_url})
            prop_name = name or f"sku{index}"
            dedupe_name = prop_name.lower()
            if dedupe_name in seen_names:
                continue
            seen_names.add(dedupe_name)
            normalized.append({"name": prop_name, "values": values})

    if normalized:
        return _attach_sku_images_to_props(normalized, sku_images)

    packaging_props = _derive_sku_props_from_packaging_rows(packaging_rows)
    if packaging_props:
        return _attach_sku_images_to_props(packaging_props, sku_images)

    return _attach_sku_images_to_props(_derive_sku_props_from_sku_details(sku_details), sku_images)


def _derive_sku_props_from_packaging_rows(packaging_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not packaging_rows:
        return []

    excluded_keywords = ["长", "宽", "高", "体积", "重量", "sku id", "skuid", "id"]
    candidate_keys: list[str] = []
    for key in packaging_rows[0].keys():
        key_text = html_lib.unescape(str(key or "")).strip()
        normalized_key = re.sub(r"\s+", "", key_text).lower()
        if not key_text:
            continue
        if any(keyword in normalized_key for keyword in excluded_keywords):
            continue
        candidate_keys.append(str(key))

    if not candidate_keys:
        return []

    result: list[dict[str, Any]] = []
    for index, key in enumerate(candidate_keys, start=1):
        values: list[dict[str, str]] = []
        seen_values: set[str] = set()
        for row in packaging_rows:
            value = html_lib.unescape(str(row.get(key, "") or "")).strip()
            if not value or value in seen_values:
                continue
            seen_values.add(value)
            values.append({"name": value, "image_url": ""})
        result.append({"name": html_lib.unescape(str(key)).strip() or f"sku{index}", "values": values})
    return result


def _derive_sku_props_from_sku_details(sku_details: list[dict[str, Any]]) -> list[dict[str, Any]]:
    split_rows: list[list[str]] = []
    max_parts = 0
    for row in sku_details:
        spec_attrs = html_lib.unescape(str(row.get("spec_attrs") or row.get("specAttrs") or "")).strip()
        if not spec_attrs:
            continue
        parts = [part.strip() for part in spec_attrs.split(">") if part.strip()]
        if not parts:
            continue
        split_rows.append(parts)
        max_parts = max(max_parts, len(parts))

    if max_parts <= 0:
        return []

    result: list[dict[str, Any]] = []
    for index in range(max_parts):
        values: list[dict[str, str]] = []
        seen_values: set[str] = set()
        for parts in split_rows:
            if index >= len(parts):
                continue
            value = parts[index]
            if not value or value in seen_values:
                continue
            seen_values.add(value)
            values.append({"name": value, "image_url": ""})
        result.append({"name": f"sku{index + 1}", "values": values})
    return result


def _attach_sku_images_to_props(
    sku_props: list[dict[str, Any]],
    sku_images: dict[str, str],
) -> list[dict[str, Any]]:
    if not sku_props or not sku_images:
        return sku_props

    normalized_image_map = {
        _normalize_text(name): url
        for name, url in sku_images.items()
        if _normalize_text(name) and url
    }
    if not normalized_image_map:
        return sku_props

    enriched: list[dict[str, Any]] = []
    for prop in sku_props:
        values: list[dict[str, str]] = []
        for raw_value in prop.get("values") or []:
            value_name = str(raw_value.get("name") or "").strip()
            image_url = _normalize_url(str(raw_value.get("image_url") or raw_value.get("imageUrl") or ""))
            if not image_url:
                image_url = normalized_image_map.get(_normalize_text(value_name), "")
            values.append({"name": value_name, "image_url": image_url})
        enriched.append({"name": str(prop.get("name") or "").strip(), "values": values})
    return enriched


def _to_float(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except Exception:
        return None


def _to_int(value: Any) -> int | None:
    try:
        return int(str(value).strip())
    except Exception:
        return None


async def _fetch_text(page: Page, url: str) -> str:
    try:
        response = await page.context.request.get(
            url,
            headers={
                "Referer": page.url,
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/132.0.0.0 Safari/537.36"
                ),
            },
            timeout=30_000,
        )
        if not response.ok:
            return ""
        return await response.text()
    except Exception:
        return ""


def _extract_detail_images_from_detail_html(detail_html: str) -> list[str]:
    urls = _extract_urls_with_regex(detail_html, image_only=True)
    filtered: list[str] = []
    for url in urls:
        normalized = _normalize_url(url)
        lowered = normalized.lower()
        if not normalized:
            continue
        if "shop" in lowered and "img" not in lowered:
            continue
        if not any(host in lowered for host in ("cbu01.alicdn.com", "img.alicdn.com", "cbu01.alicdn.com")):
            continue
        filtered.append(normalized)
    return dedupe_keep_order(filtered)


def _fallback_main_images_from_html(html: str) -> list[str]:
    gallery_block = _extract_first_match(html, r'"mainImage":\[(.*?)\]')
    return dedupe_keep_order(_extract_urls_with_regex(gallery_block, image_only=True))


def _fallback_detail_images_from_html(html: str) -> list[str]:
    return []
