from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
from pathlib import Path
from typing import Any

import gradio as gr

from mvp1688.favorites_exporter import FavoriteExportOptions, export_favorites_to_excel
from mvp1688.runner import DEFAULT_CONFIG_FILENAME, RunOptions, run_download


BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / DEFAULT_CONFIG_FILENAME


def load_settings() -> dict[str, Any]:
    defaults = {
        "excel": "",
        "pricing_template": "",
        "output": str((BASE_DIR / "output").resolve()),
        "profile_dir": str((BASE_DIR / "chrome_profile").resolve()),
        "limit": 0,
        "max_batch": 30,
        "headless": False,
        "channel": "",
        "wait_ms": 2500,
        "min_delay_ms": 2500,
        "max_delay_ms": 6500,
        "force": False,
        "retry_failed": False,
        "start_from": 0,
        "skip_existing": True,
        "favorite_output": str((BASE_DIR / "output").resolve()),
        "favorite_profile_dir": str((BASE_DIR / "chrome_profile").resolve()),
        "favorite_limit": 0,
        "favorite_headless": False,
        "favorite_channel": "chrome",
    }
    if not CONFIG_PATH.exists():
        return defaults

    try:
        saved = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return defaults

    defaults.update({key: value for key, value in saved.items() if key in defaults})
    defaults["channel"] = str(defaults.get("channel", "") or "chrome")
    defaults["favorite_channel"] = str(defaults.get("favorite_channel", "") or "chrome")
    return defaults


def save_settings(
    excel: str,
    pricing_template: str,
    output: str,
    profile_dir: str,
    limit: int,
    max_batch: int,
    headless: bool,
    channel: str,
    wait_ms: int,
    min_delay_ms: int,
    max_delay_ms: int,
    force: bool,
    retry_failed: bool,
    start_from: int,
    skip_existing: bool,
) -> str:
    settings = load_settings()
    settings.update(
        {
            "excel": excel.strip(),
            "pricing_template": pricing_template.strip(),
            "output": output.strip(),
            "profile_dir": profile_dir.strip(),
            "limit": int(limit or 0),
            "max_batch": int(max_batch or 0),
            "headless": bool(headless),
            "channel": channel.strip() or "chrome",
            "wait_ms": int(wait_ms or 0),
            "min_delay_ms": int(min_delay_ms or 0),
            "max_delay_ms": int(max_delay_ms or 0),
            "force": bool(force),
            "retry_failed": bool(retry_failed),
            "start_from": int(start_from or 0),
            "skip_existing": bool(skip_existing),
        }
    )
    CONFIG_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"配置已保存到: {CONFIG_PATH}"


def save_favorite_settings(
    output: str,
    profile_dir: str,
    limit: int,
    headless: bool,
    channel: str,
) -> str:
    settings = load_settings()
    settings.update(
        {
            "favorite_output": output.strip(),
            "favorite_profile_dir": profile_dir.strip(),
            "favorite_limit": int(limit or 0),
            "favorite_headless": bool(headless),
            "favorite_channel": channel.strip() or "chrome",
        }
    )
    CONFIG_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"配置已保存到: {CONFIG_PATH}"


def pick_excel(current_value: str) -> str:
    selected = _choose_file_dialog(
        title="选择 Excel 文件",
        initial_value=current_value,
        filetypes=[("Excel 文件", "*.xlsx *.xlsm *.xls"), ("所有文件", "*.*")],
    )
    return selected or current_value


def pick_directory(current_value: str, title: str) -> str:
    selected = _choose_directory_dialog(title=title, initial_value=current_value)
    return selected or current_value


def open_output_directory(output: str) -> str:
    target = Path(output.strip() or (BASE_DIR / "output")).expanduser()
    target_dir = target.parent if target.suffix else target
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(target_dir))  # type: ignore[attr-defined]
        return f"已打开输出目录: {target_dir}"
    except Exception as exc:
        return f"打开输出目录失败: {exc}"


def run_with_live_logs(
    excel: str,
    pricing_template: str,
    output: str,
    profile_dir: str,
    limit: int,
    max_batch: int,
    headless: bool,
    channel: str,
    wait_ms: int,
    min_delay_ms: int,
    max_delay_ms: int,
    force: bool,
    retry_failed: bool,
    start_from: int,
    skip_existing: bool,
):
    save_message = save_settings(
        excel,
        pricing_template,
        output,
        profile_dir,
        limit,
        max_batch,
        headless,
        channel,
        wait_ms,
        min_delay_ms,
        max_delay_ms,
        force,
        retry_failed,
        start_from,
        skip_existing,
    )

    message_queue: queue.Queue[str | None] = queue.Queue()
    log_lines: list[str] = [save_message]
    status_text = "运行中..."

    def _log_callback(message: str) -> None:
        message_queue.put(message)

    def _worker() -> None:
        try:
            options = RunOptions(
                excel=excel.strip(),
                pricing_template=pricing_template.strip(),
                output=output.strip(),
                profile_dir=profile_dir.strip(),
                limit=int(limit or 0),
                max_batch=int(max_batch or 0),
                headless=bool(headless),
                channel=channel.strip(),
                wait_ms=int(wait_ms or 0),
                min_delay_ms=int(min_delay_ms or 0),
                max_delay_ms=int(max_delay_ms or 0),
                force=bool(force),
                retry_failed=bool(retry_failed),
                start_from=int(start_from or 0),
                skip_existing=bool(skip_existing),
                manual_confirm=_native_confirm,
            )
            result = asyncio.run(run_download(options, log_callback=_log_callback))
            message_queue.put(
                (
                    f"完成: 选中 {result.selected_count} 条，成功 {result.success_count} 条，"
                    f"失败 {result.failed_count} 条，跳过 {result.skipped_count} 条。"
                )
            )
            message_queue.put(f"报告: {result.report_path}")
            message_queue.put(f"日志: {result.log_path}")
            if result.pricing_workbook_path:
                message_queue.put(f"精算结果表: {result.pricing_workbook_path}")
        except Exception as exc:
            message_queue.put(f"运行失败: {exc}")
        finally:
            message_queue.put(None)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    yield "\n".join(log_lines), status_text

    while True:
        try:
            item = message_queue.get(timeout=0.2)
        except queue.Empty:
            if thread.is_alive():
                continue
            item = None

        if item is None:
            break

        log_lines.append(item)
        yield "\n".join(log_lines), status_text

    yield "\n".join(log_lines), "已完成"


def run_favorite_export_with_live_logs(
    output: str,
    profile_dir: str,
    limit: int,
    headless: bool,
    channel: str,
):
    save_message = save_favorite_settings(output, profile_dir, limit, headless, channel)

    message_queue: queue.Queue[str | None] = queue.Queue()
    log_lines: list[str] = [save_message]
    status_text = "运行中..."

    def _worker() -> None:
        try:
            result = asyncio.run(
                export_favorites_to_excel(
                    FavoriteExportOptions(
                        output=output.strip(),
                        profile_dir=profile_dir.strip(),
                        limit=int(limit or 0),
                        headless=bool(headless),
                        channel=channel.strip() or "chrome",
                    )
                )
            )
            message_queue.put(f"完成: 已导出 {result.count} 条收藏商品")
            message_queue.put(f"Excel: {result.output_path}")
        except Exception as exc:
            message_queue.put(f"运行失败: {exc}")
        finally:
            message_queue.put(None)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    yield "\n".join(log_lines), status_text

    while True:
        try:
            item = message_queue.get(timeout=0.2)
        except queue.Empty:
            if thread.is_alive():
                continue
            item = None

        if item is None:
            break

        log_lines.append(item)
        yield "\n".join(log_lines), status_text

    yield "\n".join(log_lines), "已完成"


def _native_confirm(prompt: str) -> None:
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        messagebox.showinfo("需要人工处理", prompt, parent=root)
        root.destroy()
    except Exception:
        input(f"{prompt}\n按回车继续...")


def _choose_file_dialog(title: str, initial_value: str, filetypes: list[tuple[str, str]]) -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            title=title,
            initialdir=_resolve_initial_dir(initial_value),
            filetypes=filetypes,
            parent=root,
        )
        root.destroy()
        return selected
    except Exception:
        return ""


def _choose_directory_dialog(title: str, initial_value: str) -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(
            title=title,
            initialdir=_resolve_initial_dir(initial_value),
            mustexist=False,
            parent=root,
        )
        root.destroy()
        return selected
    except Exception:
        return ""


def _resolve_initial_dir(current_value: str) -> str:
    if current_value:
        path = Path(current_value).expanduser()
        if path.exists():
            return str(path if path.is_dir() else path.parent)
    return str(BASE_DIR)


def build_demo() -> gr.Blocks:
    settings = load_settings()

    with gr.Blocks(title="1688 下载器", theme=gr.themes.Soft()) as demo:
        gr.Markdown(
            """
            # 1688 下载器
            支持两类任务：
            1. 按 Excel 批量下载商品详情
            2. 导出收藏商品链接到 Excel
            """
        )

        with gr.Tabs():
            with gr.Tab("商品下载"):
                with gr.Row():
                    excel = gr.Textbox(label="任务 Excel", value=settings["excel"], scale=8)
                    browse_excel = gr.Button("选择 Excel", scale=2)

                with gr.Row():
                    pricing_template = gr.Textbox(label="精算模板", value=settings["pricing_template"], scale=8)
                    browse_pricing_template = gr.Button("选择模板", scale=2)

                with gr.Row():
                    output = gr.Textbox(label="输出目录", value=settings["output"], scale=8)
                    browse_output = gr.Button("选择输出目录", scale=2)

                with gr.Row():
                    profile_dir = gr.Textbox(label="浏览器登录态目录", value=settings["profile_dir"], scale=8)
                    browse_profile = gr.Button("选择登录态目录", scale=2)

                with gr.Row():
                    limit = gr.Number(label="只处理前 N 条（0=全部）", value=settings["limit"], precision=0)
                    max_batch = gr.Number(label="单批最大条数（0=不限制）", value=settings["max_batch"], precision=0)
                    start_from = gr.Number(
                        label="从 Excel 第几行开始（0=从头开始）",
                        value=settings["start_from"],
                        precision=0,
                    )

                gr.Markdown("说明：Excel 第 1 行是表头，第 2 行是第一条数据。这里填 2 表示从第一条数据开始。")

                with gr.Row():
                    wait_ms = gr.Number(label="页面基础等待(ms)", value=settings["wait_ms"], precision=0)
                    min_delay_ms = gr.Number(label="最短间隔(ms)", value=settings["min_delay_ms"], precision=0)
                    max_delay_ms = gr.Number(label="最长间隔(ms)", value=settings["max_delay_ms"], precision=0)

                with gr.Row():
                    channel = gr.Textbox(label="浏览器通道", value=settings["channel"], placeholder="例如 chrome")
                    headless = gr.Checkbox(label="无头模式", value=settings["headless"])
                    skip_existing = gr.Checkbox(label="跳过已完成", value=settings["skip_existing"])

                with gr.Row():
                    force = gr.Checkbox(label="强制重跑", value=settings["force"])
                    retry_failed = gr.Checkbox(label="只重跑失败项", value=settings["retry_failed"])

                with gr.Row():
                    save_button = gr.Button("保存设置", variant="secondary")
                    open_output_button = gr.Button("打开输出目录", variant="secondary")
                    run_button = gr.Button("开始执行", variant="primary")

                status = gr.Textbox(label="状态", value="待执行", interactive=False)
                logs = gr.Textbox(label="运行日志", value="", lines=18, interactive=False)

                browse_excel.click(fn=pick_excel, inputs=[excel], outputs=[excel])
                browse_pricing_template.click(fn=pick_excel, inputs=[pricing_template], outputs=[pricing_template])
                browse_output.click(
                    fn=lambda current: pick_directory(current, "选择输出目录"),
                    inputs=[output],
                    outputs=[output],
                )
                browse_profile.click(
                    fn=lambda current: pick_directory(current, "选择浏览器登录态目录"),
                    inputs=[profile_dir],
                    outputs=[profile_dir],
                )
                save_button.click(
                    fn=save_settings,
                    inputs=[
                        excel,
                        pricing_template,
                        output,
                        profile_dir,
                        limit,
                        max_batch,
                        headless,
                        channel,
                        wait_ms,
                        min_delay_ms,
                        max_delay_ms,
                        force,
                        retry_failed,
                        start_from,
                        skip_existing,
                    ],
                    outputs=[status],
                )
                open_output_button.click(fn=open_output_directory, inputs=[output], outputs=[status])
                run_button.click(
                    fn=run_with_live_logs,
                    inputs=[
                        excel,
                        pricing_template,
                        output,
                        profile_dir,
                        limit,
                        max_batch,
                        headless,
                        channel,
                        wait_ms,
                        min_delay_ms,
                        max_delay_ms,
                        force,
                        retry_failed,
                        start_from,
                        skip_existing,
                    ],
                    outputs=[logs, status],
                )

            with gr.Tab("收藏导出"):
                gr.Markdown("导出 1688 收藏商品到 Excel，表头固定为：`商品名`、`商品链接`。")

                with gr.Row():
                    favorite_output = gr.Textbox(
                        label="输出目录或 Excel 路径",
                        value=settings["favorite_output"],
                        scale=8,
                    )
                    browse_favorite_output = gr.Button("选择输出目录", scale=2)

                with gr.Row():
                    favorite_profile_dir = gr.Textbox(
                        label="浏览器登录态目录",
                        value=settings["favorite_profile_dir"],
                        scale=8,
                    )
                    browse_favorite_profile = gr.Button("选择登录态目录", scale=2)

                with gr.Row():
                    favorite_limit = gr.Number(
                        label="提取前 N 条（0=全部）",
                        value=settings["favorite_limit"],
                        precision=0,
                    )
                    favorite_channel = gr.Textbox(
                        label="浏览器通道",
                        value=settings["favorite_channel"],
                        placeholder="例如 chrome",
                    )
                    favorite_headless = gr.Checkbox(
                        label="无头模式",
                        value=settings["favorite_headless"],
                    )

                with gr.Row():
                    save_favorite_button = gr.Button("保存设置", variant="secondary")
                    open_favorite_output_button = gr.Button("打开输出目录", variant="secondary")
                    run_favorite_button = gr.Button("开始导出", variant="primary")

                favorite_status = gr.Textbox(label="状态", value="待执行", interactive=False)
                favorite_logs = gr.Textbox(label="运行日志", value="", lines=12, interactive=False)

                browse_favorite_output.click(
                    fn=lambda current: pick_directory(current, "选择输出目录"),
                    inputs=[favorite_output],
                    outputs=[favorite_output],
                )
                browse_favorite_profile.click(
                    fn=lambda current: pick_directory(current, "选择浏览器登录态目录"),
                    inputs=[favorite_profile_dir],
                    outputs=[favorite_profile_dir],
                )
                save_favorite_button.click(
                    fn=save_favorite_settings,
                    inputs=[
                        favorite_output,
                        favorite_profile_dir,
                        favorite_limit,
                        favorite_headless,
                        favorite_channel,
                    ],
                    outputs=[favorite_status],
                )
                open_favorite_output_button.click(
                    fn=open_output_directory,
                    inputs=[favorite_output],
                    outputs=[favorite_status],
                )
                run_favorite_button.click(
                    fn=run_favorite_export_with_live_logs,
                    inputs=[
                        favorite_output,
                        favorite_profile_dir,
                        favorite_limit,
                        favorite_headless,
                        favorite_channel,
                    ],
                    outputs=[favorite_logs, favorite_status],
                )

    return demo


if __name__ == "__main__":
    app = build_demo()
    app.queue()
    app.launch(server_name="127.0.0.1", server_port=7860, inbrowser=True, show_api=False)
