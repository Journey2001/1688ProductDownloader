from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .models import ProductTask


@dataclass(slots=True)
class PricingRowData:
    product_name: str
    sku_name: str
    sku_image_path: str
    product_url: str
    unit_price: float | None
    display_freight: float | None
    base_weight_g: float
    weight_comment: str = ""


def build_pricing_rows(task: ProductTask, source: Any) -> list[PricingRowData]:
    product_name = str(_source_get(source, "title") or task.source_name or "").strip()
    product_url = str(task.url or "").strip()
    display_freight = _to_float(_source_get(source, "display_freight"))
    packaging_rows = _ensure_row_dicts(_source_get(source, "packaging_rows"))
    sku_display_order = _normalize_string_list(_source_get(source, "sku_display_order"))
    sku_weights = _normalize_sku_weights(_source_get(source, "sku_weights"))
    sku_details = _ensure_row_dicts(_source_get(source, "sku_details"))

    if not sku_details:
        weight_g, weight_comment = _resolve_weight({}, packaging_rows, sku_weights)
        return [
            PricingRowData(
                product_name=product_name,
                sku_name="",
                sku_image_path="",
                product_url=product_url,
                unit_price=None,
                display_freight=display_freight,
                base_weight_g=weight_g,
                weight_comment=weight_comment,
            )
        ]

    rows: list[PricingRowData] = []
    sku_local_images = _normalize_string_mapping(_source_get(source, "sku_local_images"))
    for sku_detail in sku_details:
        unit_price = _to_float(sku_detail.get("price") or sku_detail.get("original_price"))
        weight_g, weight_comment = _resolve_weight(sku_detail, packaging_rows, sku_weights)
        rows.append(
            PricingRowData(
                product_name=product_name,
                sku_name=str(sku_detail.get("spec_attrs") or "").strip(),
                sku_image_path=_resolve_sku_image_path(
                    str(sku_detail.get("spec_attrs") or "").strip(),
                    sku_local_images,
                ),
                product_url=product_url,
                unit_price=unit_price,
                display_freight=display_freight,
                base_weight_g=weight_g,
                weight_comment=weight_comment,
            )
        )
    return _sort_pricing_rows(rows, packaging_rows, sku_display_order)


def enrich_pricing_payload(payload: dict[str, Any], page_html: str) -> dict[str, Any]:
    enriched = dict(payload)
    if enriched.get("display_freight") in (None, ""):
        enriched["display_freight"] = _extract_display_freight(page_html)
    if not enriched.get("sku_weights"):
        enriched["sku_weights"] = _extract_sku_weights(page_html)
    return enriched


def _resolve_weight(
    sku_detail: dict[str, Any],
    packaging_rows: list[dict[str, str]],
    sku_weights: dict[str, float],
) -> tuple[float, str]:
    sku_id = str(sku_detail.get("sku_id") or "").strip()
    packaging_weight = _find_packaging_weight(packaging_rows, str(sku_detail.get("spec_attrs") or "").strip())

    if sku_id:
        sku_weight_kg = sku_weights.get(sku_id)
        if sku_weight_kg is not None:
            weight_g = round(sku_weight_kg * 1000, 3)
            if weight_g > 0:
                return weight_g, ""

    if packaging_weight is not None and packaging_weight > 0:
        return packaging_weight, ""

    if sku_id:
        sku_weight_kg = sku_weights.get(sku_id)
        if sku_weight_kg is not None:
            return 0.0, "抓取到的 SKU 重量为 0，请人工核对。"

    if packaging_weight is not None:
        return 0.0, "抓取到的包装重量为 0，请人工核对。"

    return 0.0, "没有抓到可用重量，请人工核对。"


def _find_packaging_weight(packaging_rows: list[dict[str, str]], sku_name: str) -> float | None:
    if not packaging_rows:
        return None

    weight_key = _find_matching_key(packaging_rows[0].keys(), ["重量"])
    if not weight_key:
        return None

    spec_key = _find_matching_key(packaging_rows[0].keys(), ["颜色", "规格", "尺码", "款式", "名称", "型号"])
    if spec_key and sku_name:
        normalized_sku_name = _normalize_text(sku_name)
        for row in packaging_rows:
            candidate_name = _normalize_text(row.get(spec_key, ""))
            if candidate_name and (
                candidate_name == normalized_sku_name
                or candidate_name in normalized_sku_name
                or normalized_sku_name in candidate_name
            ):
                return _to_float(row.get(weight_key))

    if len(packaging_rows) == 1:
        return _to_float(packaging_rows[0].get(weight_key))

    return None


def _find_matching_key(keys: Any, keywords: list[str]) -> str:
    normalized_keywords = [_normalize_text(keyword) for keyword in keywords]
    for key in keys:
        normalized_key = _normalize_text(key)
        if any(keyword in normalized_key for keyword in normalized_keywords):
            return str(key)
    return ""


def _normalize_text(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip().lower()


def _source_get(source: Any, field: str) -> Any:
    if isinstance(source, dict):
        return source.get(field)
    return getattr(source, field, None)


def _sort_pricing_rows(
    rows: list[PricingRowData],
    packaging_rows: list[dict[str, str]],
    sku_display_order: list[str],
) -> list[PricingRowData]:
    if len(rows) <= 1:
        return rows

    order_map = _build_order_map(packaging_rows, sku_display_order)
    if not order_map:
        return rows

    return sorted(
        rows,
        key=lambda row: (
            order_map.get(_normalize_text(row.sku_name), 10**9),
            _normalize_text(row.sku_name),
        ),
    )


def _build_order_map(packaging_rows: list[dict[str, str]], sku_display_order: list[str]) -> dict[str, int]:
    ordered_names: list[str] = []

    spec_key = ""
    if packaging_rows:
        spec_key = _find_matching_key(packaging_rows[0].keys(), ["颜色", "规格", "尺码", "款式", "名称", "型号"])
    if spec_key:
        for row in packaging_rows:
            name = str(row.get(spec_key, "")).strip()
            if name:
                ordered_names.append(name)

    if not ordered_names:
        ordered_names.extend(sku_display_order)

    order_map: dict[str, int] = {}
    for index, name in enumerate(ordered_names):
        normalized_name = _normalize_text(name)
        if normalized_name and normalized_name not in order_map:
            order_map[normalized_name] = index
    return order_map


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
        text = str(value or "").strip()
        if text:
            normalized.append(text)
    return normalized


def _normalize_string_mapping(values: Any) -> dict[str, str]:
    if not isinstance(values, dict):
        return {}
    normalized: dict[str, str] = {}
    for key, value in values.items():
        key_text = str(key or "").strip()
        value_text = str(value or "").strip()
        if key_text and value_text:
            normalized[key_text] = value_text
    return normalized


def _resolve_sku_image_path(sku_name: str, sku_local_images: dict[str, str]) -> str:
    if not sku_name or not sku_local_images:
        return ""
    normalized_target = _normalize_text(sku_name)
    for candidate_name, image_path in sku_local_images.items():
        normalized_candidate = _normalize_text(candidate_name)
        if (
            normalized_candidate == normalized_target
            or normalized_candidate in normalized_target
            or normalized_target in normalized_candidate
        ):
            return image_path
    return ""


def _extract_display_freight(page_html: str) -> float | None:
    for pattern in [
        r'"freightInfo":\{.*?"totalCost":([0-9]+(?:\.[0-9]+)?)',
        r'"postFeeValue":([0-9]+(?:\.[0-9]+)?)',
    ]:
        match = re.search(pattern, page_html, flags=re.DOTALL)
        if not match:
            continue
        parsed = _to_float(match.group(1))
        if parsed is not None:
            return parsed
    return None


def _extract_sku_weights(page_html: str) -> dict[str, float]:
    match = re.search(r'"skuWeight":(\{.*?\})', page_html, flags=re.DOTALL)
    if not match:
        return {}
    raw = match.group(1)
    normalized: dict[str, float] = {}
    for key, value in re.findall(r'"([^"]+)":([0-9]+(?:\.[0-9]+)?)', raw):
        parsed = _to_float(value)
        if parsed is None:
            continue
        normalized[key] = parsed
    return normalized


def _ensure_list(value: Any) -> list[Any]:
    if isinstance(value, list):
        return value
    return []


def _ensure_row_dicts(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    rows: list[dict[str, str]] = []
    for row in value:
        if not isinstance(row, dict):
            continue
        rows.append({str(key): "" if cell is None else str(cell) for key, cell in row.items()})
    return rows


def _to_float(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except Exception:
        return None
