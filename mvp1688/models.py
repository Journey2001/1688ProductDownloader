from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ProductTask:
    row_number: int
    source_name: str
    url: str


@dataclass(slots=True)
class ProductArtifacts:
    title: str = ""
    current_url: str = ""
    detail_url: str = ""
    display_freight: float | None = None
    min_order_quantity: int | None = None
    sku_props: list[dict[str, Any]] = field(default_factory=list)
    sku_display_order: list[str] = field(default_factory=list)
    sku_weights: dict[str, float] = field(default_factory=dict)
    product_attributes: dict[str, str] = field(default_factory=dict)
    packaging_rows: list[dict[str, str]] = field(default_factory=list)
    main_images: list[str] = field(default_factory=list)
    detail_images: list[str] = field(default_factory=list)
    sku_images: dict[str, str] = field(default_factory=dict)
    sku_details: list[dict[str, str]] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    all_images: list[str] = field(default_factory=list)
