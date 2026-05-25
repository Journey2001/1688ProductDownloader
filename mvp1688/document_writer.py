from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import ProductArtifacts, ProductTask


def write_product_document(item_dir: Path, task: ProductTask, artifacts: ProductArtifacts, product_id: str) -> None:
    lines: list[str] = [
        "# 商品信息",
        "",
        f"- 标题：{artifacts.title or task.source_name}",
        f"- 商品名：{task.source_name or ''}",
        f"- 商品ID：{product_id}",
        f"- 商品链接：{task.url}",
        "",
        "## 商品属性",
        "",
    ]

    if artifacts.product_attributes:
        lines.extend(
            [
                "| 属性 | 值 |",
                "| --- | --- |",
            ]
        )
        for key, value in artifacts.product_attributes.items():
            safe_key = str(key).replace("\n", " ").strip()
            safe_value = str(value).replace("\n", " ").strip()
            lines.append(f"| {safe_key} | {safe_value} |")
    else:
        lines.append("暂无商品属性数据。")

    lines.extend(
        [
            "",
            "## SKU 信息",
            "",
        ]
    )

    if artifacts.sku_details:
        headers = [
            ("spec_attrs", "规格"),
            ("price", "现价"),
            ("original_price", "原价"),
            ("can_book_count", "库存"),
            ("sale_count", "销量"),
            ("sku_id", "SKU ID"),
            ("image_url", "SKU图片"),
        ]
        lines.append("| " + " | ".join(label for _, label in headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in artifacts.sku_details:
            values = [str(row.get(key, "")).replace("\n", " ").strip() for key, _ in headers]
            lines.append("| " + " | ".join(values) + " |")
    elif artifacts.sku_images:
        lines.extend(
            [
                "| 规格 | SKU图片 |",
                "| --- | --- |",
            ]
        )
        for spec_name, image_url in artifacts.sku_images.items():
            lines.append(f"| {str(spec_name).strip()} | {str(image_url).strip()} |")
    else:
        lines.append("暂无 SKU 数据。")

    lines.extend(
        [
            "",
            "## 包装信息",
            "",
        ]
    )

    if artifacts.packaging_rows:
        headers = list(artifacts.packaging_rows[0].keys())
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join(["---"] * len(headers)) + " |")
        for row in artifacts.packaging_rows:
            values = [str(row.get(header, "")).replace("\n", " ").strip() for header in headers]
            lines.append("| " + " | ".join(values) + " |")
    else:
        lines.append("暂无包装信息数据。")

    (item_dir / "商品信息.md").write_text("\n".join(lines), encoding="utf-8")


def write_product_json(
    item_dir: Path,
    task: ProductTask,
    artifacts: ProductArtifacts,
    product_id: str,
    *,
    sku_local_images: dict[str, str] | None = None,
) -> None:
    payload = _build_product_payload(task, artifacts, product_id, sku_local_images or {})
    (item_dir / "商品信息.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _build_product_payload(
    task: ProductTask,
    artifacts: ProductArtifacts,
    product_id: str,
    sku_local_images: dict[str, str],
) -> dict[str, Any]:
    sku_categories = _normalize_sku_categories(artifacts)
    sku_category_names = [category["name"] for category in sku_categories]
    packaging_rows = _normalize_packaging_rows(artifacts.packaging_rows)

    return {
        "title": artifacts.title or task.source_name,
        "product_name": task.source_name or "",
        "product_id": product_id,
        "product_url": task.url,
        "current_url": artifacts.current_url,
        "detail_url": artifacts.detail_url,
        "display_freight": artifacts.display_freight,
        "min_order_quantity": artifacts.min_order_quantity,
        "product_attributes": dict(artifacts.product_attributes),
        "sku_category_names": sku_category_names,
        "sku_categories": sku_categories,
        "skus": _build_sku_entries(artifacts, sku_categories, sku_local_images, packaging_rows),
    }


def _normalize_sku_categories(artifacts: ProductArtifacts) -> list[dict[str, Any]]:
    categories: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for index, raw_category in enumerate(artifacts.sku_props, start=1):
        if not isinstance(raw_category, dict):
            continue
        name = str(raw_category.get("name") or "").strip() or f"sku{index}"
        dedupe_name = _normalize_text(name)
        if dedupe_name in seen_names:
            continue
        seen_names.add(dedupe_name)

        values: list[dict[str, str]] = []
        seen_values: set[str] = set()
        for raw_value in raw_category.get("values") or []:
            if isinstance(raw_value, dict):
                value_name = str(raw_value.get("name") or "").strip()
                image_url = str(raw_value.get("image_url") or raw_value.get("imageUrl") or "").strip()
            else:
                value_name = str(raw_value or "").strip()
                image_url = ""
            normalized_value = _normalize_text(value_name)
            if not value_name or normalized_value in seen_values:
                continue
            seen_values.add(normalized_value)
            values.append({"name": value_name, "image_url": image_url})

        categories.append({"name": name, "values": values})

    return categories


def _build_sku_entries(
    artifacts: ProductArtifacts,
    sku_categories: list[dict[str, Any]],
    sku_local_images: dict[str, str],
    packaging_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for row in artifacts.sku_details:
        combined_name = str(row.get("spec_attrs") or "").strip()
        split_values = _split_spec_attrs(combined_name)
        image_url = str(row.get("image_url") or "").strip()
        image_source_type = "sku" if image_url else ""
        if not image_url:
            image_url = _resolve_category_image_url(split_values, sku_categories)
            if image_url:
                image_source_type = "attribute"
        local_image_path = _resolve_local_image_path(combined_name, sku_local_images)
        if not local_image_path:
            for value in split_values:
                local_image_path = _resolve_local_image_path(value, sku_local_images)
                if local_image_path:
                    break

        sku_values: list[dict[str, str]] = []
        sku_value_map: dict[str, str] = {}
        for index, value in enumerate(split_values):
            category_name = (
                str(sku_categories[index].get("name") or "").strip()
                if index < len(sku_categories)
                else f"sku{index + 1}"
            )
            sku_values.append({"category_name": category_name, "value": value})
            sku_value_map[category_name] = value
        packaging_info = _match_packaging_row(
            packaging_rows,
            str(row.get("sku_id") or "").strip(),
            sku_value_map,
        )

        entries.append(
            {
                "combined_name": combined_name,
                "spec_attrs": combined_name,
                "sku_values": sku_values,
                "sku_value_map": sku_value_map,
                "price": str(row.get("price") or "").strip(),
                "original_price": str(row.get("original_price") or "").strip(),
                "can_book_count": str(row.get("can_book_count") or "").strip(),
                "sale_count": str(row.get("sale_count") or "").strip(),
                "sku_id": str(row.get("sku_id") or "").strip(),
                "display_freight": artifacts.display_freight,
                "image_url": image_url,
                "image_source_type": image_source_type,
                "local_image_path": local_image_path,
                **_packaging_fields_for_sku(packaging_info),
            }
        )

    if entries:
        return entries

    for spec_name, image_url in artifacts.sku_images.items():
        combined_name = str(spec_name).strip()
        entries.append(
            {
                "combined_name": combined_name,
                "spec_attrs": combined_name,
                "sku_values": [],
                "sku_value_map": {},
                "price": "",
                "original_price": "",
                "can_book_count": "",
                "sale_count": "",
                "sku_id": "",
                "display_freight": artifacts.display_freight,
                "image_url": str(image_url).strip(),
                "image_source_type": "attribute" if str(image_url).strip() else "",
                "local_image_path": _resolve_local_image_path(combined_name, sku_local_images),
                **_packaging_fields_for_sku(_match_packaging_row(packaging_rows, "", {})),
            }
        )
    return entries


def _split_spec_attrs(spec_attrs: str) -> list[str]:
    normalized = str(spec_attrs or "").replace("&gt;", ">").strip()
    if not normalized:
        return []
    parts = [part.strip() for part in normalized.split(">") if part.strip()]
    return parts or [normalized]


def _resolve_local_image_path(sku_name: str, sku_local_images: dict[str, str]) -> str:
    normalized_target = _normalize_text(sku_name)
    if not normalized_target:
        return ""
    for candidate_name, image_path in sku_local_images.items():
        normalized_candidate = _normalize_text(candidate_name)
        if (
            normalized_candidate == normalized_target
            or normalized_candidate in normalized_target
            or normalized_target in normalized_candidate
        ):
            return image_path
    return ""


def _resolve_category_image_url(split_values: list[str], sku_categories: list[dict[str, Any]]) -> str:
    for index, value in enumerate(split_values):
        if index >= len(sku_categories):
            continue
        for candidate in sku_categories[index].get("values") or []:
            candidate_name = str(candidate.get("name") or "").strip()
            candidate_image_url = str(candidate.get("image_url") or "").strip()
            if candidate_image_url and _normalize_text(candidate_name) == _normalize_text(value):
                return candidate_image_url
    return ""


def _normalize_packaging_rows(packaging_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for raw_row in packaging_rows:
        if not isinstance(raw_row, dict):
            continue
        row = {str(key): value for key, value in raw_row.items()}
        normalized.append(row)
    return normalized


def _match_packaging_row(
    packaging_rows: list[dict[str, Any]],
    sku_id: str,
    sku_value_map: dict[str, str],
) -> dict[str, Any]:
    if not packaging_rows:
        return {}

    normalized_sku_id = str(sku_id or "").strip()
    if normalized_sku_id:
        for row in packaging_rows:
            if str(row.get("sku_id") or "").strip() == normalized_sku_id:
                return dict(row)

    if sku_value_map:
        for row in packaging_rows:
            matches_all = True
            for key, value in sku_value_map.items():
                if _normalize_text(row.get(key, "")) != _normalize_text(value):
                    matches_all = False
                    break
            if matches_all:
                return dict(row)

    return {}


def _packaging_fields_for_sku(packaging_row: dict[str, Any]) -> dict[str, Any]:
    if not packaging_row:
        return {}
    return {
        str(key): value
        for key, value in packaging_row.items()
        if _normalize_text(key) != "sku_id"
    }


def _normalize_text(value: Any) -> str:
    return "".join(str(value or "").strip().lower().split())
