from __future__ import annotations

import argparse
import asyncio

from mvp1688.favorites_exporter import FavoriteExportOptions, export_favorites_to_excel


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="导出 1688 收藏商品链接到 Excel")
    parser.add_argument("--limit", type=int, default=0, help="提取前 N 条，0 表示全部")
    parser.add_argument("--output", default="output", help="输出 Excel 路径或输出目录")
    parser.add_argument("--profile-dir", default="chrome_profile", help="浏览器登录态目录")
    parser.add_argument("--channel", default="chrome", help="浏览器通道，默认 chrome")
    parser.add_argument("--headless", action="store_true", help="无头模式运行")
    return parser


async def main() -> None:
    args = build_parser().parse_args()
    result = await export_favorites_to_excel(
        FavoriteExportOptions(
            profile_dir=args.profile_dir,
            output=args.output,
            limit=args.limit,
            headless=args.headless,
            channel=args.channel,
        )
    )
    print(f"已导出 {result.count} 条收藏商品到: {result.output_path}")


if __name__ == "__main__":
    asyncio.run(main())
