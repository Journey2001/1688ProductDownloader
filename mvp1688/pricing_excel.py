from __future__ import annotations

from copy import copy
from pathlib import Path
from typing import Callable

from openpyxl import load_workbook
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, TwoCellAnchor
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import PatternFill
from openpyxl.utils import units
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .pricing_data import PricingRowData


LogCallback = Callable[[str], None]

SKU_HEADER = "SKU"
REQUIRED_HEADERS = [
    "商品名",
    "商品链接",
    "SKU图",
    "显示单价（人民币）",
    "显示运费（人民币）",
    "单批次购买数量（个）",
    "基础重量（g）",
    "包装重量（g）",
    "实际重量（g）",
    "首重重量（g）",
    "续重重量（g）",
    "首重价格（马币）",
    "续重价格（马币）",
    "运费（马币）",
    "佣金",
    "交易手续费",
    "优惠券（马币）",
    "汇率",
    "进价（人民币）",
    "运费（人民币）",
    "利润（人民币）",
    "优惠券（人民币）",
    "费率",
    "优惠率",
    "最终标价（人民币）",
    "最终标价（马币）",
    "保本价（人民币）",
    "保本价（马币）",
]
FORMULA_HEADERS = [
    "实际重量（g）",
    "运费（马币）",
    "进价（人民币）",
    "运费（人民币）",
    "优惠券（人民币）",
    "费率",
    "最终标价（人民币）",
    "最终标价（马币）",
    "保本价（人民币）",
    "保本价（马币）",
]
MANUAL_REVIEW_HEADERS = [
    "单批次购买数量（个）",
    "基础重量（g）",
    "包装重量（g）",
    "优惠券（马币）",
    "利润（人民币）",
]
MANUAL_REVIEW_FILL = PatternFill(fill_type="solid", fgColor="FFF4CC")
ZERO_WEIGHT_FILL = PatternFill(fill_type="solid", fgColor="F4B183")


def update_pricing_workbook(
    excel_path: Path,
    row_payloads: dict[int, list[PricingRowData]],
    *,
    log_callback: LogCallback | None = None,
) -> bool:
    if not row_payloads:
        return False

    workbook = load_workbook(excel_path)
    try:
        sheet = workbook.worksheets[0]
        _ensure_pricing_columns(sheet)
        header_map = _build_header_map(sheet)
        if not _is_pricing_sheet(header_map):
            return False

        _reset_sheet_images(sheet)
        _ensure_header_layout(sheet, header_map)
        _ensure_manual_review_highlight(sheet, header_map)
        _ensure_zero_weight_format(sheet, header_map)

        for row_number in sorted(row_payloads.keys(), reverse=True):
            pricing_rows = row_payloads.get(row_number) or []
            if not pricing_rows:
                continue
            _rewrite_product_block(sheet, row_number, pricing_rows, header_map)

        workbook.save(excel_path)
        if log_callback is not None:
            log_callback(f"已回填精算表: {excel_path}")
        return True
    finally:
        workbook.close()


def populate_pricing_template_workbook(
    excel_path: Path,
    ordered_payloads: list[list[PricingRowData]],
    *,
    log_callback: LogCallback | None = None,
) -> bool:
    if not ordered_payloads:
        return False

    workbook = load_workbook(excel_path)
    try:
        sheet = workbook.worksheets[0]
        _ensure_pricing_columns(sheet)
        header_map = _build_header_map(sheet)
        if not _is_pricing_sheet(header_map):
            return False

        _reset_sheet_images(sheet)
        _ensure_header_layout(sheet, header_map)
        _ensure_manual_review_highlight(sheet, header_map)
        _ensure_zero_weight_format(sheet, header_map)

        if sheet.max_row < 2:
            sheet.insert_rows(2, 1)
        template = _capture_row_template(sheet, 2, sheet.max_column)

        if sheet.max_row > 2:
            sheet.delete_rows(3, sheet.max_row - 2)
        _apply_row_template(sheet, 2, template)

        current_row = 2
        first_group = True
        for pricing_rows in ordered_payloads:
            if not pricing_rows:
                continue

            if first_group:
                first_group = False
            else:
                current_row += 1
                sheet.insert_rows(current_row, 1)
                _apply_row_template(sheet, current_row, template)

            extra_rows = max(len(pricing_rows) - 1, 0)
            if extra_rows:
                sheet.insert_rows(current_row + 1, extra_rows)
                for offset in range(1, extra_rows + 1):
                    _apply_row_template(sheet, current_row + offset, template)

            for offset, pricing_row in enumerate(pricing_rows):
                _write_pricing_row(
                    sheet,
                    current_row + offset,
                    pricing_row,
                    header_map,
                    keep_product_url=(offset == 0),
                )

            current_row += len(pricing_rows) - 1

        workbook.save(excel_path)
        if log_callback is not None:
            log_callback(f"已生成精算结果表: {excel_path}")
        return True
    finally:
        workbook.close()


def _rewrite_product_block(
    sheet: Worksheet,
    base_row: int,
    pricing_rows: list[PricingRowData],
    header_map: dict[str, int],
) -> None:
    template = _capture_row_template(sheet, base_row, sheet.max_column)
    continuation_count = _count_continuation_rows(sheet, base_row, header_map["商品链接"] + 1, header_map)
    if continuation_count:
        sheet.delete_rows(base_row + 1, continuation_count)

    extra_rows = max(len(pricing_rows) - 1, 0)
    if extra_rows:
        sheet.insert_rows(base_row + 1, extra_rows)
        for offset in range(1, extra_rows + 1):
            _apply_row_template(sheet, base_row + offset, template)

    for offset, pricing_row in enumerate(pricing_rows):
        current_row = base_row + offset
        if offset == 0:
            _apply_row_template(sheet, current_row, template)
        _write_pricing_row(
            sheet,
            current_row,
            pricing_row,
            header_map,
            keep_product_url=(offset == 0),
        )


def _write_pricing_row(
    sheet: Worksheet,
    row_index: int,
    pricing_row: PricingRowData,
    header_map: dict[str, int],
    *,
    keep_product_url: bool,
) -> None:
    _set_cell(sheet, row_index, header_map, "商品名", pricing_row.product_name)
    _set_cell(sheet, row_index, header_map, SKU_HEADER, pricing_row.sku_name)
    _set_cell(sheet, row_index, header_map, "SKU图", "")
    _set_cell(sheet, row_index, header_map, "商品链接", pricing_row.product_url if keep_product_url else "")
    _set_cell(sheet, row_index, header_map, "显示单价（人民币）", pricing_row.unit_price)
    _set_cell(sheet, row_index, header_map, "显示运费（人民币）", pricing_row.display_freight)
    _apply_manual_review_fill(sheet, row_index, header_map)
    _insert_sku_image(sheet, row_index, header_map, pricing_row.sku_image_path)

    weight_cell = sheet.cell(row=row_index, column=header_map["基础重量（g）"] + 1)
    weight_cell.value = pricing_row.base_weight_g
    weight_cell.comment = Comment(pricing_row.weight_comment, "Codex") if pricing_row.weight_comment else None

    for header in FORMULA_HEADERS:
        sheet.cell(row=row_index, column=header_map[header] + 1).value = _build_formula(header_map, header, row_index)


def _build_formula(header_map: dict[str, int], header: str, row_index: int) -> str:
    def ref(target_header: str) -> str:
        return f"{get_column_letter(header_map[target_header] + 1)}{row_index}"

    formulas = {
        "实际重量（g）": f"={ref('基础重量（g）')}+{ref('包装重量（g）')}",
        "运费（马币）": f"=({ref('实际重量（g）')}-{ref('首重重量（g）')})/{ref('续重重量（g）')}*{ref('续重价格（马币）')}+{ref('首重价格（马币）')}",
        "进价（人民币）": f"=({ref('显示单价（人民币）')}*{ref('单批次购买数量（个）')}+{ref('显示运费（人民币）')})/{ref('单批次购买数量（个）')}",
        "运费（人民币）": f"={ref('运费（马币）')}*{ref('汇率')}",
        "优惠券（人民币）": f"={ref('优惠券（马币）')}*{ref('汇率')}",
        "费率": f"={ref('佣金')}+{ref('交易手续费')}",
        "最终标价（人民币）": f"=((({ref('进价（人民币）')}+{ref('运费（人民币）')}+{ref('利润（人民币）')})/(1-{ref('费率')})+{ref('优惠券（人民币）')})/(1-{ref('优惠率')}))",
        "最终标价（马币）": f"={ref('最终标价（人民币）')}/{ref('汇率')}",
        "保本价（人民币）": f"=({ref('进价（人民币）')}+{ref('运费（人民币）')})/(1-{ref('费率')})",
        "保本价（马币）": f"={ref('保本价（人民币）')}/{ref('汇率')}",
    }
    return formulas[header]


def _set_cell(sheet: Worksheet, row_index: int, header_map: dict[str, int], header: str, value) -> None:
    sheet.cell(row=row_index, column=header_map[header] + 1).value = value


def _build_header_map(sheet: Worksheet) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for index in range(1, sheet.max_column + 1):
        header = str(sheet.cell(row=1, column=index).value or "").strip()
        if header and header not in header_map:
            header_map[header] = index - 1
    return header_map


def _is_pricing_sheet(header_map: dict[str, int]) -> bool:
    return all(header in header_map for header in REQUIRED_HEADERS + [SKU_HEADER])


def _ensure_pricing_columns(sheet: Worksheet) -> None:
    header_map = _build_header_map(sheet)
    if SKU_HEADER in header_map:
        pass
    elif "商品名" in header_map:
        insert_at = header_map["商品名"] + 2
        sheet.insert_cols(insert_at, 1)
        sheet.cell(row=1, column=insert_at).value = SKU_HEADER
        header_map = _build_header_map(sheet)

    if "SKU图" not in header_map and SKU_HEADER in header_map:
        insert_at = header_map[SKU_HEADER] + 2
        sheet.insert_cols(insert_at, 1)
        sheet.cell(row=1, column=insert_at).value = "SKU图"

    header_map = _build_header_map(sheet)
    if "商品主图" in header_map:
        sheet.delete_cols(header_map["商品主图"] + 1, 1)


def _capture_row_template(sheet: Worksheet, row_index: int, max_column: int) -> list[dict[str, object]]:
    template: list[dict[str, object]] = []
    for column_index in range(1, max_column + 1):
        cell = sheet.cell(row=row_index, column=column_index)
        template.append(
            {
                "value": cell.value,
                "style": copy(cell._style),
                "number_format": cell.number_format,
                "font": copy(cell.font),
                "fill": copy(cell.fill),
                "border": copy(cell.border),
                "alignment": copy(cell.alignment),
                "protection": copy(cell.protection),
                "comment": copy(cell.comment) if cell.comment else None,
                "hyperlink": copy(cell.hyperlink) if cell.hyperlink else None,
            }
        )
    return template


def _apply_row_template(sheet: Worksheet, row_index: int, template: list[dict[str, object]]) -> None:
    for column_index, snapshot in enumerate(template, start=1):
        cell = sheet.cell(row=row_index, column=column_index)
        cell.value = snapshot["value"]
        cell._style = copy(snapshot["style"])
        cell.number_format = snapshot["number_format"]
        cell.font = copy(snapshot["font"])
        cell.fill = copy(snapshot["fill"])
        cell.border = copy(snapshot["border"])
        cell.alignment = copy(snapshot["alignment"])
        cell.protection = copy(snapshot["protection"])
        cell.comment = copy(snapshot["comment"]) if snapshot["comment"] else None
        cell.hyperlink = copy(snapshot["hyperlink"]) if snapshot["hyperlink"] else None


def _count_continuation_rows(
    sheet: Worksheet,
    base_row: int,
    url_column: int,
    header_map: dict[str, int],
) -> int:
    count = 0
    row_index = base_row + 1
    unit_price_column = header_map["显示单价（人民币）"] + 1
    while row_index <= sheet.max_row:
        url_value = str(sheet.cell(row=row_index, column=url_column).value or "").strip()
        if url_value:
            break

        product_name = str(sheet.cell(row=row_index, column=1).value or "").strip()
        sku_name = str(sheet.cell(row=row_index, column=2).value or "").strip()
        unit_price = sheet.cell(row=row_index, column=unit_price_column).value
        if not any([product_name, sku_name, unit_price not in (None, "")]):
            break

        count += 1
        row_index += 1
    return count


def _ensure_zero_weight_format(sheet: Worksheet, header_map: dict[str, int]) -> None:
    column_letter = get_column_letter(header_map["基础重量（g）"] + 1)
    target_range = f"{column_letter}2:{column_letter}1048576"
    existing_rules = getattr(sheet.conditional_formatting, "_cf_rules", {})
    if any(str(cell_range) == target_range for cell_range in existing_rules.keys()):
        return
    fill = PatternFill(fill_type="solid", fgColor="FFF2CC")
    sheet.conditional_formatting.add(
        target_range,
        CellIsRule(operator="equal", formula=["0"], fill=ZERO_WEIGHT_FILL),
    )


def _ensure_header_layout(sheet: Worksheet, header_map: dict[str, int]) -> None:
    widths = {
        "商品名": 28,
        "SKU": 20,
        "SKU图": 14,
        "商品链接": 22,
        "显示单价（人民币）": 16,
        "显示运费（人民币）": 16,
        "单批次购买数量（个）": 16,
        "基础重量（g）": 15,
        "包装重量（g）": 15,
    }
    for header, width in widths.items():
        if header not in header_map:
            continue
        column_letter = get_column_letter(header_map[header] + 1)
        sheet.column_dimensions[column_letter].width = width

    sheet.row_dimensions[1].height = 32
    for column_index in range(1, sheet.max_column + 1):
        cell = sheet.cell(row=1, column=column_index)
        cell.alignment = copy(cell.alignment.copy(horizontal="center", vertical="center", wrap_text=True))


def _ensure_manual_review_highlight(sheet: Worksheet, header_map: dict[str, int]) -> None:
    for header in MANUAL_REVIEW_HEADERS:
        if header not in header_map:
            continue
        header_cell = sheet.cell(row=1, column=header_map[header] + 1)
        header_cell.fill = copy(MANUAL_REVIEW_FILL)


def _apply_manual_review_fill(sheet: Worksheet, row_index: int, header_map: dict[str, int]) -> None:
    for header in MANUAL_REVIEW_HEADERS:
        if header not in header_map:
            continue
        cell = sheet.cell(row=row_index, column=header_map[header] + 1)
        cell.fill = copy(MANUAL_REVIEW_FILL)


def _insert_sku_image(sheet: Worksheet, row_index: int, header_map: dict[str, int], image_path: str) -> None:
    if not image_path:
        return
    image_file = Path(image_path)
    if not image_file.exists():
        return
    column_index = header_map["SKU图"] + 1
    column_letter = get_column_letter(column_index)

    row_height_points = sheet.row_dimensions[row_index].height or 46
    column_width_chars = sheet.column_dimensions[column_letter].width or 14
    row_height_pixels = max(int(units.points_to_pixels(row_height_points)), 48)
    column_width_pixels = max(int(column_width_chars * 7 + 5), 72)

    image = XLImage(str(image_file))
    image.width = max(column_width_pixels - 8, 40)
    image.height = max(row_height_pixels - 8, 40)
    image.anchor = TwoCellAnchor(
        editAs="twoCell",
        _from=AnchorMarker(
            col=column_index - 1,
            row=row_index - 1,
            colOff=units.pixels_to_EMU(4),
            rowOff=units.pixels_to_EMU(4),
        ),
        to=AnchorMarker(
            col=column_index - 1,
            row=row_index - 1,
            colOff=units.pixels_to_EMU(max(column_width_pixels - 4, 8)),
            rowOff=units.pixels_to_EMU(max(row_height_pixels - 4, 8)),
        ),
    )
    sheet.add_image(image)
    sheet.row_dimensions[row_index].height = max(row_height_points, 46)


def _reset_sheet_images(sheet: Worksheet) -> None:
    sheet._images = []
