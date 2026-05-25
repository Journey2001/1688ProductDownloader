from __future__ import annotations

import argparse
import asyncio

from mvp1688.runner import DEFAULT_MAX_BATCH, RunOptions, run_download


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="1688 Excel downloader MVP")
    parser.add_argument("--excel", required=True, help="Excel 文件路径")
    parser.add_argument("--pricing-template", default="", help="精算模板路径")
    parser.add_argument("--output", default="output", help="输出目录")
    parser.add_argument("--profile-dir", default="chrome_profile", help="浏览器登录态目录")
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条，0 表示全部")
    parser.add_argument("--max-batch", type=int, default=DEFAULT_MAX_BATCH, help="单批次最多处理多少条，0 表示不限制，默认 30")
    parser.add_argument("--headless", action="store_true", help="启用无头模式")
    parser.add_argument("--channel", default="", help="浏览器通道，例如 chrome")
    parser.add_argument("--wait-ms", type=int, default=2500, help="进入商品页后的基础等待时间")
    parser.add_argument("--min-delay-ms", type=int, default=2500, help="商品之间最短随机等待时间")
    parser.add_argument("--max-delay-ms", type=int, default=6500, help="商品之间最长随机等待时间")
    parser.add_argument("--force", action="store_true", help="忽略已有结果，强制重跑选中的任务")
    parser.add_argument("--retry-failed", action="store_true", help="只处理历史报告中状态为 failed 的任务")
    parser.add_argument(
        "--start-from",
        type=int,
        default=0,
        help="从 Excel 第几行开始处理；0 表示从头开始。表头是第 1 行，第一条数据通常是第 2 行",
    )
    parser.add_argument("--skip-existing", dest="skip_existing", action="store_true", default=True, help="跳过已完成任务（默认开启）")
    parser.add_argument("--no-skip-existing", dest="skip_existing", action="store_false", help="不跳过已完成任务")
    return parser


async def process() -> None:
    args = build_parser().parse_args()
    options = RunOptions(
        excel=args.excel,
        pricing_template=args.pricing_template,
        output=args.output,
        profile_dir=args.profile_dir,
        limit=args.limit,
        max_batch=args.max_batch,
        headless=args.headless,
        channel=args.channel,
        wait_ms=args.wait_ms,
        min_delay_ms=args.min_delay_ms,
        max_delay_ms=args.max_delay_ms,
        force=args.force,
        retry_failed=args.retry_failed,
        start_from=args.start_from,
        skip_existing=args.skip_existing,
    )
    await run_download(options)


if __name__ == "__main__":
    asyncio.run(process())
