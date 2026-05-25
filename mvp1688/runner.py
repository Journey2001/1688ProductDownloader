from __future__ import annotations

import asyncio
import csv
import json
import logging
import random
import shutil
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from mvp1688.browser import close_context, create_context, ensure_login, pause_if_verification_needed
from mvp1688.document_writer import write_product_json
from mvp1688.downloader import download_assets, download_named_assets
from mvp1688.excel_reader import load_tasks
from mvp1688.extractor import capture_page_evidence, extract_artifacts, write_metadata
from mvp1688.pricing_data import build_pricing_rows, enrich_pricing_payload
from mvp1688.pricing_excel import populate_pricing_template_workbook, update_pricing_workbook
from mvp1688.utils import ensure_directory, extract_product_id, sanitize_filename


MAIN_DIR_NAME = "主图"
DETAIL_DIR_NAME = "详情图"
SKU_DIR_NAME = "sku图"
VIDEO_DIR_NAME = "视频"
DOC_FILENAME = "商品信息.json"
METADATA_FILENAME = "metadata.json"
HTML_FILENAME = "page.html"
SCREENSHOT_FILENAME = "page.png"
LEGACY_MEDIA_DIRS = ["main_images", "detail_images", "sku_images", "videos"]
DEFAULT_MAX_BATCH = 30
REPORT_FIELDNAMES = [
    "row_number",
    "source_name",
    "source_url",
    "product_id",
    "title",
    "status",
    "action",
    "failure_reason",
    "message",
    "attempt_count",
    "retry_count",
    "output_dir",
    "document_path",
    "metadata_path",
    "screenshot_path",
    "main_image_count",
    "detail_image_count",
    "sku_image_count",
    "video_count",
    "last_updated",
]
INT_FIELDS = {
    "row_number",
    "attempt_count",
    "retry_count",
    "main_image_count",
    "detail_image_count",
    "sku_image_count",
    "video_count",
}
DEFAULT_CONFIG_FILENAME = "gui_settings.json"


LogCallback = Callable[[str], None]
ManualConfirmCallback = Callable[[str], None]


@dataclass(slots=True)
class RunOptions:
    excel: str
    output: str = "output"
    pricing_template: str = ""
    profile_dir: str = "chrome_profile"
    limit: int = 0
    max_batch: int = DEFAULT_MAX_BATCH
    headless: bool = False
    channel: str = ""
    wait_ms: int = 2500
    min_delay_ms: int = 2500
    max_delay_ms: int = 6500
    force: bool = False
    retry_failed: bool = False
    start_from: int = 0
    skip_existing: bool = True
    manual_confirm: ManualConfirmCallback | None = field(default=None, repr=False, compare=False)


@dataclass(slots=True)
class RunResult:
    selected_count: int
    skipped_count: int
    success_count: int
    failed_count: int
    report_path: Path
    log_path: Path
    pricing_workbook_path: Path | None = None


def validate_options(options: RunOptions) -> tuple[Path, Path, Path | None]:
    excel_path = Path(options.excel).expanduser().resolve()
    output_dir = ensure_directory(Path(options.output).expanduser().resolve())
    pricing_template_path = (
        Path(options.pricing_template).expanduser().resolve() if options.pricing_template.strip() else None
    )

    if not excel_path.exists():
        raise FileNotFoundError(f"Excel 文件不存在: {excel_path}")
    if pricing_template_path is not None and not pricing_template_path.exists():
        raise FileNotFoundError(f"精算模板不存在: {pricing_template_path}")
    if options.min_delay_ms < 0 or options.max_delay_ms < 0:
        raise ValueError("随机等待时间不能为负数。")
    if options.max_delay_ms < options.min_delay_ms:
        raise ValueError("最大等待时间不能小于最小等待时间。")
    if options.max_batch < 0:
        raise ValueError("单批次上限不能为负数。")
    if options.start_from < 0:
        raise ValueError("起始行号不能为负数。")
    if options.limit < 0:
        raise ValueError("limit 不能为负数。")
    if options.wait_ms < 0:
        raise ValueError("wait_ms 不能为负数。")

    return excel_path, output_dir, pricing_template_path


async def run_download(options: RunOptions, *, log_callback: LogCallback | None = None) -> RunResult:
    excel_path, output_dir, pricing_template_path = validate_options(options)
    report_path = output_dir / "task_report.csv"
    logger, log_path = _setup_logger(output_dir)
    pricing_workbook_path: Path | None = None

    try:
        all_tasks = load_tasks(excel_path)
        existing_rows = _load_existing_report(report_path)
        selected_tasks = _apply_task_filters(all_tasks, options.limit, options.max_batch, options.start_from)

        selected_before_retry_filter = len(selected_tasks)
        if options.retry_failed:
            selected_tasks = [
                task
                for task in selected_tasks
                if _is_failed(existing_rows.get(_task_key(task)))
            ]

        if not selected_tasks:
            if options.retry_failed:
                if not existing_rows:
                    _log_message(logger, "当前没有历史 task_report.csv，无法按失败任务重跑。", log_callback)
                else:
                    _log_message(
                        logger,
                        f"已开启“只重跑失败项”，但当前选中的 {selected_before_retry_filter} 条任务里没有匹配的失败记录。",
                        log_callback,
                    )
            else:
                _log_message(logger, "没有需要处理的任务。", log_callback)
            return RunResult(0, 0, 0, 0, report_path, log_path, pricing_workbook_path)

        _log_message(
            logger,
            (
                f"任务准备完成: Excel 共 {len(all_tasks)} 条，当前选中 {len(selected_tasks)} 条，"
                f"输出目录: {output_dir}"
            ),
            log_callback,
        )
        if pricing_template_path is not None:
            pricing_workbook_path = _create_pricing_workbook_from_template(pricing_template_path, output_dir)
            _log_message(logger, f"精算结果表将输出到: {pricing_workbook_path}", log_callback)

        if options.headless:
            _log_message(logger, "提示：无头模式更容易触发风控，建议有人值守时优先使用有界面模式。", log_callback)
        if options.force:
            _log_message(logger, "已启用强制重跑模式，本次不会跳过已有结果。", log_callback)
        if options.retry_failed:
            _log_message(logger, "已启用失败重跑模式，本次仅处理历史报告中失败的任务。", log_callback)

        skipped_count = 0
        planned_items: list[dict[str, Any]] = []
        for task in selected_tasks:
            key = _task_key(task)
            previous_row = existing_rows.get(key)
            product_id = extract_product_id(task.url)
            item_dir = _resolve_item_dir(output_dir, task, product_id, previous_row)

            if not options.force and options.skip_existing and _is_task_completed(item_dir, previous_row):
                existing_rows[key] = _build_row(
                    task=task,
                    product_id=product_id,
                    item_dir=item_dir,
                    previous_row=previous_row,
                    status="success",
                    action="skipped_existing",
                    message="detected existing completed output",
                    failure_reason="",
                )
                skipped_count += 1
                _log_message(logger, f"[skip] 第 {task.row_number} 行已完成，跳过: {task.source_name or product_id}", log_callback)
                continue

            planned_items.append(
                {
                    "task": task,
                    "key": key,
                    "product_id": product_id,
                    "item_dir": item_dir,
                    "previous_row": previous_row,
                }
            )

        _write_report(report_path, existing_rows)

        if not planned_items:
            _maybe_update_pricing_workbook(
                pricing_workbook_path or excel_path,
                selected_tasks,
                existing_rows,
                logger,
                log_callback,
                use_template_mode=pricing_workbook_path is not None,
            )
            _log_message(logger, f"本次无需启动浏览器。跳过 {skipped_count} 条，待处理 0 条。", log_callback)
            return RunResult(len(selected_tasks), skipped_count, 0, 0, report_path, log_path, pricing_workbook_path)

        context = None
        success_count = 0
        failed_count = 0
        processed_count = 0

        try:
            context, page = await create_context(
                Path(options.profile_dir).expanduser().resolve(),
                headless=options.headless,
                channel=options.channel or None,
            )
            await ensure_login(page, manual_confirm=options.manual_confirm)

            for index, item in enumerate(planned_items, start=1):
                task = item["task"]
                key = item["key"]
                product_id = item["product_id"]
                item_dir = item["item_dir"]
                previous_row = item["previous_row"]

                if processed_count > 0:
                    await _sleep_between_products(options.min_delay_ms, options.max_delay_ms, logger, log_callback)

                _prepare_item_directory(item_dir)
                row = _build_row(
                    task=task,
                    product_id=product_id,
                    item_dir=item_dir,
                    previous_row=previous_row,
                    status="failed",
                    action="processing",
                    message="",
                    failure_reason="",
                )
                row["attempt_count"] = _next_attempt_count(previous_row)
                row["retry_count"] = max(int(row["attempt_count"]) - 1, 0)

                _log_message(
                    logger,
                    f"[{index}/{len(planned_items)}] 开始处理: 第 {task.row_number} 行 {task.source_name or product_id}",
                    log_callback,
                )

                try:
                    await page.goto(task.url, wait_until="domcontentloaded", timeout=60_000)
                    await page.wait_for_timeout(options.wait_ms + random.randint(300, 1200))
                    await pause_if_verification_needed(page, target_url=task.url, manual_confirm=options.manual_confirm)
                    await page.wait_for_timeout(random.randint(600, 1800))
                    await pause_if_verification_needed(page, target_url=task.url, manual_confirm=options.manual_confirm)

                    await capture_page_evidence(page, item_dir)
                    artifacts = await extract_artifacts(page, task)
                    write_metadata(item_dir, task, artifacts)

                    main_count = await download_assets(
                        context,
                        artifacts.main_images,
                        item_dir / MAIN_DIR_NAME,
                        prefix="main",
                        referer=page.url,
                    )
                    detail_count = await download_assets(
                        context,
                        artifacts.detail_images,
                        item_dir / DETAIL_DIR_NAME,
                        prefix="detail",
                        referer=page.url,
                    )
                    video_count = await download_assets(
                        context,
                        artifacts.videos,
                        item_dir / VIDEO_DIR_NAME,
                        prefix="video",
                        referer=page.url,
                    )
                    sku_count = await download_named_assets(
                        context,
                        artifacts.sku_images,
                        item_dir / SKU_DIR_NAME,
                        prefix="sku",
                        referer=page.url,
                    )
                    write_product_json(
                        item_dir,
                        task,
                        artifacts,
                        product_id,
                        sku_local_images=_collect_local_sku_images(item_dir / SKU_DIR_NAME),
                    )

                    row.update(
                        {
                            "title": artifacts.title or task.source_name,
                            "status": "success",
                            "action": "processed",
                            "message": "ok",
                            "failure_reason": "",
                            "main_image_count": main_count,
                            "detail_image_count": detail_count,
                            "sku_image_count": sku_count,
                            "video_count": video_count,
                            "last_updated": _now_text(),
                        }
                    )
                    success_count += 1
                    _log_message(
                        logger,
                        (
                            f"[ok] 第 {task.row_number} 行完成: 主图 {main_count}，"
                            f"详情图 {detail_count}，SKU 图 {sku_count}，视频 {video_count}"
                        ),
                        log_callback,
                    )
                except Exception as exc:
                    row.update(
                        {
                            "status": "failed",
                            "action": "processed",
                            "message": str(exc),
                            "failure_reason": _classify_exception(exc),
                            "last_updated": _now_text(),
                        }
                    )
                    failed_count += 1
                    logger.exception("处理失败: row=%s url=%s", task.row_number, task.url)
                    _log_message(logger, f"[failed] 第 {task.row_number} 行失败: {exc}", log_callback)

                existing_rows[key] = row
                _write_report(report_path, existing_rows)
                processed_count += 1

            _log_message(
                logger,
                (
                    f"任务完成: 成功 {success_count} 条，失败 {failed_count} 条，"
                    f"跳过 {skipped_count} 条。报告已输出到 {report_path}"
                ),
                log_callback,
            )
            _maybe_update_pricing_workbook(
                pricing_workbook_path or excel_path,
                selected_tasks,
                existing_rows,
                logger,
                log_callback,
                use_template_mode=pricing_workbook_path is not None,
            )
            return RunResult(
                len(selected_tasks),
                skipped_count,
                success_count,
                failed_count,
                report_path,
                log_path,
                pricing_workbook_path,
            )
        finally:
            if context is not None:
                await close_context(context)
    finally:
        _close_logger(logger)


def _apply_task_filters(tasks: list, limit: int, max_batch: int, start_from: int) -> list:
    result = tasks
    if start_from > 0:
        result = [task for task in result if getattr(task, "row_number", 0) >= start_from]
    if limit > 0:
        result = result[:limit]
    if max_batch > 0:
        result = result[:max_batch]
    return result


def _setup_logger(output_dir: Path) -> tuple[logging.Logger, Path]:
    logger = logging.getLogger(f"downloadcontent.{time.time_ns()}")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    log_path = output_dir / "run.log"
    handler = logging.FileHandler(log_path, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    return logger, log_path


def _close_logger(logger: logging.Logger) -> None:
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


def _log_message(logger: logging.Logger, message: str, log_callback: LogCallback | None) -> None:
    print(message)
    logger.info(message)
    if log_callback is not None:
        log_callback(message)


def _task_key(task: Any) -> tuple[int, str]:
    return int(task.row_number), str(task.url)


def _load_existing_report(report_path: Path) -> dict[tuple[int, str], dict[str, Any]]:
    if not report_path.exists():
        return {}

    rows: dict[tuple[int, str], dict[str, Any]] = {}
    with report_path.open("r", newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        for raw_row in reader:
            row = _normalize_report_row(raw_row)
            key = (int(row["row_number"]), str(row["source_url"]))
            rows[key] = row
    return rows


def _normalize_report_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for field in REPORT_FIELDNAMES:
        value = row.get(field, "")
        if field in INT_FIELDS:
            normalized[field] = _to_int(value)
        else:
            normalized[field] = value or ""

    if not normalized["attempt_count"] and normalized["status"]:
        normalized["attempt_count"] = 1
    normalized["retry_count"] = max(int(normalized["attempt_count"]) - 1, 0)
    return normalized


def _resolve_item_dir(
    output_dir: Path,
    task: Any,
    product_id: str,
    previous_row: dict[str, Any] | None,
) -> Path:
    if previous_row and previous_row.get("output_dir"):
        return Path(str(previous_row["output_dir"])).expanduser().resolve()

    row_prefix = f"{int(task.row_number):04d}"
    folder_name = sanitize_filename(
        f"{row_prefix}_{task.source_name or 'unnamed'}",
        fallback=f"{row_prefix}_unnamed",
    )
    return output_dir / folder_name


def _is_task_completed(item_dir: Path, previous_row: dict[str, Any] | None) -> bool:
    if previous_row and previous_row.get("status") not in ("", "success"):
        return False

    required_files = [
        item_dir / HTML_FILENAME,
        item_dir / SCREENSHOT_FILENAME,
        item_dir / METADATA_FILENAME,
        item_dir / DOC_FILENAME,
    ]
    required_dirs = [
        item_dir / MAIN_DIR_NAME,
        item_dir / DETAIL_DIR_NAME,
        item_dir / SKU_DIR_NAME,
        item_dir / VIDEO_DIR_NAME,
    ]

    return all(path.exists() for path in required_files + required_dirs)


def _build_row(
    *,
    task: Any,
    product_id: str,
    item_dir: Path,
    previous_row: dict[str, Any] | None,
    status: str,
    action: str,
    message: str,
    failure_reason: str,
) -> dict[str, Any]:
    row = dict(previous_row or {})
    row.update(
        {
            "row_number": int(task.row_number),
            "source_name": task.source_name,
            "source_url": task.url,
            "product_id": product_id,
            "title": row.get("title", ""),
            "status": status,
            "action": action,
            "failure_reason": failure_reason,
            "message": message,
            "attempt_count": int(row.get("attempt_count", 0) or 0),
            "retry_count": int(row.get("retry_count", 0) or 0),
            "output_dir": str(item_dir),
            "document_path": str(item_dir / DOC_FILENAME),
            "metadata_path": str(item_dir / METADATA_FILENAME),
            "screenshot_path": str(item_dir / SCREENSHOT_FILENAME),
            "main_image_count": int(row.get("main_image_count", 0) or 0),
            "detail_image_count": int(row.get("detail_image_count", 0) or 0),
            "sku_image_count": int(row.get("sku_image_count", 0) or 0),
            "video_count": int(row.get("video_count", 0) or 0),
            "last_updated": _now_text(),
        }
    )
    existing_summary = _collect_existing_output_summary(item_dir)
    if not row["title"]:
        row["title"] = existing_summary["title"]
    for field in ["main_image_count", "detail_image_count", "sku_image_count", "video_count"]:
        if not int(row.get(field, 0) or 0):
            row[field] = existing_summary[field]
    return row


def _next_attempt_count(previous_row: dict[str, Any] | None) -> int:
    if not previous_row:
        return 1
    current = int(previous_row.get("attempt_count", 0) or 0)
    if current <= 0 and previous_row.get("status"):
        current = 1
    return current + 1


def _prepare_item_directory(item_dir: Path) -> None:
    ensure_directory(item_dir)
    _remove_legacy_directories(item_dir)

    for filename in [HTML_FILENAME, SCREENSHOT_FILENAME, METADATA_FILENAME, DOC_FILENAME]:
        file_path = item_dir / filename
        if file_path.exists():
            file_path.unlink()

    for directory_name in [MAIN_DIR_NAME, DETAIL_DIR_NAME, VIDEO_DIR_NAME, SKU_DIR_NAME]:
        _clear_directory(ensure_directory(item_dir / directory_name))


def _collect_existing_output_summary(item_dir: Path) -> dict[str, Any]:
    summary = {
        "title": "",
        "main_image_count": _count_files(item_dir / MAIN_DIR_NAME),
        "detail_image_count": _count_files(item_dir / DETAIL_DIR_NAME),
        "sku_image_count": _count_files(item_dir / SKU_DIR_NAME),
        "video_count": _count_files(item_dir / VIDEO_DIR_NAME),
    }

    metadata_path = item_dir / METADATA_FILENAME
    if not metadata_path.exists():
        return summary

    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except Exception:
        return summary

    summary["title"] = str(payload.get("title", "") or "")
    return summary


async def _sleep_between_products(
    min_delay_ms: int,
    max_delay_ms: int,
    logger: logging.Logger,
    log_callback: LogCallback | None,
) -> None:
    if max_delay_ms <= 0:
        return
    delay_ms = random.randint(min_delay_ms, max_delay_ms)
    _log_message(logger, f"等待 {delay_ms}ms 后继续下一个商品...", log_callback)
    await asyncio.sleep(delay_ms / 1000)


def _write_report(path: Path, rows: dict[tuple[int, str], dict[str, Any]]) -> None:
    ordered_rows = sorted(
        (_ensure_report_fields(row) for row in rows.values()),
        key=lambda item: (int(item["row_number"]), str(item["source_url"])),
    )
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=REPORT_FIELDNAMES)
        writer.writeheader()
        writer.writerows(ordered_rows)


def _ensure_report_fields(row: dict[str, Any]) -> dict[str, Any]:
    normalized = {}
    for field in REPORT_FIELDNAMES:
        if field in INT_FIELDS:
            normalized[field] = _to_int(row.get(field, 0))
        else:
            normalized[field] = row.get(field, "") or ""
    return normalized


def _to_int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except Exception:
        return 0


def _is_failed(previous_row: dict[str, Any] | None) -> bool:
    return bool(previous_row) and str(previous_row.get("status", "")).lower() == "failed"


def _classify_exception(exc: Exception) -> str:
    message = str(exc).lower()
    if any(token in message for token in ["timeout", "timed out"]):
        return "timeout"
    if any(token in message for token in ["captcha", "verify", "login"]):
        return "verification"
    if any(token in message for token in ["403", "401", "429"]):
        return "access_denied"
    if any(token in message for token in ["connection", "network", "dns", "ssl"]):
        return "network"
    return "unknown"


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clear_directory(path: Path) -> None:
    for child in path.iterdir():
        if child.is_file():
            child.unlink()


def _count_files(path: Path) -> int:
    if not path.exists() or not path.is_dir():
        return 0
    return sum(1 for child in path.iterdir() if child.is_file())


def _remove_legacy_directories(item_dir: Path) -> None:
    for directory_name in LEGACY_MEDIA_DIRS:
        legacy_path = item_dir / directory_name
        if legacy_path.exists() and legacy_path.is_dir():
            shutil.rmtree(legacy_path)


def _create_pricing_workbook_from_template(template_path: Path, output_dir: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target_path = output_dir / f"{template_path.stem}_结果_{timestamp}{template_path.suffix}"
    shutil.copy2(template_path, target_path)
    return target_path


def _maybe_update_pricing_workbook(
    excel_path: Path,
    selected_tasks: list,
    rows_by_key: dict[tuple[int, str], dict[str, Any]],
    logger: logging.Logger,
    log_callback: LogCallback | None,
    *,
    use_template_mode: bool,
) -> None:
    row_payloads: dict[int, list] = {}
    ordered_payloads: list[list] = []
    for task in selected_tasks:
        report_row = rows_by_key.get(_task_key(task))
        if not report_row or str(report_row.get("status", "")).lower() != "success":
            continue

        metadata_path = Path(str(report_row.get("metadata_path", "") or "")).expanduser()
        if not metadata_path.exists():
            continue

        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
        except Exception:
            logger.exception("读取 metadata 失败: %s", metadata_path)
            continue

        page_html_path = metadata_path.with_name(HTML_FILENAME)
        if page_html_path.exists():
            try:
                payload = enrich_pricing_payload(payload, page_html_path.read_text(encoding="utf-8"))
            except Exception:
                logger.exception("读取 page.html 失败: %s", page_html_path)
        payload["sku_local_images"] = _collect_local_sku_images(_resolve_sku_directory(metadata_path.parent))

        pricing_rows = build_pricing_rows(task, payload)
        if pricing_rows:
            row_payloads[int(task.row_number)] = pricing_rows
            ordered_payloads.append(pricing_rows)

    if not row_payloads:
        return

    try:
        if use_template_mode:
            updated = populate_pricing_template_workbook(excel_path, ordered_payloads, log_callback=log_callback)
        else:
            updated = update_pricing_workbook(excel_path, row_payloads, log_callback=log_callback)
    except Exception:
        logger.exception("回填精算 Excel 失败: %s", excel_path)
        _log_message(logger, f"[warn] 精算表回填失败: {excel_path}", log_callback)
        return

    if updated:
        _log_message(logger, f"[ok] 已回填精算表: {excel_path}", log_callback)


def _collect_local_sku_images(sku_dir: Path) -> dict[str, str]:
    if not sku_dir.exists() or not sku_dir.is_dir():
        return {}
    images: dict[str, str] = {}
    for file_path in sorted(sku_dir.iterdir()):
        if not file_path.is_file():
            continue
        name = file_path.stem
        if "_" in name:
            name = name.split("_", 1)[1]
        images[name] = str(file_path)
    return images


def _resolve_sku_directory(item_dir: Path) -> Path:
    direct_candidate = item_dir / SKU_DIR_NAME
    if direct_candidate.exists() and direct_candidate.is_dir():
        return direct_candidate

    for child in item_dir.iterdir():
        if child.is_dir() and child.name.lower().startswith("sku"):
            return child
    return direct_candidate
