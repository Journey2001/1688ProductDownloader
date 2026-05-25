from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from .models import ProductTask


def load_tasks(excel_path: Path) -> list[ProductTask]:
    workbook = load_workbook(excel_path, read_only=True, data_only=True)
    try:
        sheet = workbook.worksheets[0]
        header_map = _build_header_map(sheet)
        name_index = header_map.get("商品名", 0)
        url_index = header_map.get("商品链接", 1)
        tasks: list[ProductTask] = []
        for row_index, row in enumerate(
            sheet.iter_rows(min_row=2, values_only=True),
            start=2,
        ):
            source_name = (row[name_index] or "") if len(row) > name_index else ""
            url = (row[url_index] or "") if len(row) > url_index else ""

            source_name = str(source_name).strip()
            url = str(url).strip()

            if not source_name and not url:
                continue
            if not url:
                continue

            tasks.append(
                ProductTask(
                    row_number=row_index,
                    source_name=source_name,
                    url=url,
                )
            )
        return tasks
    finally:
        workbook.close()


def _build_header_map(sheet) -> dict[str, int]:
    header_map: dict[str, int] = {}
    for index, value in enumerate(sheet.iter_rows(min_row=1, max_row=1, values_only=True).__next__()):
        header = str(value or "").strip()
        if header and header not in header_map:
            header_map[header] = index
    return header_map
