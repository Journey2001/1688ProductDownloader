# 1688 下载器 MVP

这是一个最小可验证版本，目标是先确认两件事：

1. 能否复用登录态稳定打开 1688 商品页
2. 能否从 Excel 批量任务中拿到主图、详情图、SKU 图、视频和商品信息

## Excel 格式

- 第一行是表头
- A 列：商品名
- B 列：商品链接

## 安装

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m playwright install chromium
```

如果本机已经安装 Chrome，也可以运行时追加 `--channel chrome`。

## 图形界面

推荐直接启动图形界面：

```powershell
.venv\Scripts\python gui.py
```

或者直接双击 `run.bat`。

图形界面支持：

- 调用 Windows 原生文件选择框选择 Excel
- 调用 Windows 原生目录选择框选择输出目录和登录态目录
- 在 UI 中暴露全部常用参数
- 把参数保存到本地 `gui_settings.json`
- 下次打开自动读取上次配置
- 在页面中实时查看运行日志
- 遇到登录或验证码时弹出 Windows 原生确认框

## 命令行

```powershell
.venv\Scripts\python main.py --excel D:\path\products.xlsx
```

常用参数：

- `--output D:\path\output`
- `--profile-dir D:\path\chrome_profile`
- `--limit 3`
- `--max-batch 30`
- `--channel chrome`
- `--headless`
- `--min-delay-ms 2500`
- `--max-delay-ms 6500`
- `--force`
- `--retry-failed`
- `--start-from 20`
- `--no-skip-existing`

## 断点续跑规则

- 默认会读取 `output\task_report.csv`
- 如果任务上次已经成功，且输出目录里的核心文件仍然存在，则本次自动跳过
- 如果使用 `--retry-failed`，则只会重跑历史失败项
- 如果使用 `--force`，则不会跳过已有结果
- 商品目录默认优先使用 Excel 行号命名，便于中断后继续

## 输出

每个商品都会创建独立目录，目录中包含：

- `page.html`
- `page.png`
- `metadata.json`
- `商品信息.md`
- `主图\`
- `详情图\`
- `sku图\`
- `视频\`

整批任务会生成：

- `task_report.csv`
- `run.log`

`task_report.csv` 当前会记录：

- 行号、商品名、商品链接、商品 ID
- 标题、状态、执行动作
- 失败分类、错误消息
- 尝试次数、重试次数
- 输出目录、文档路径、元数据路径、截图路径
- 主图数、详情图数、SKU 图数、视频数

## 风险控制

为了尽量降低账号风控风险，脚本当前默认做了这些保护：

- 单线程顺序处理，不并发抓取
- 单批次默认最多处理 30 条
- 商品之间随机等待
- 检测到登录页或验证码时暂停，等待手动处理

仍然建议：

- 优先使用有界面模式，不要长期无头跑
- 分批执行，不要一次跑太多
- 遇到验证码时人工处理后再继续

## 说明

这个版本优先保证可验证，不追求一次性覆盖所有 1688 页面变体。如果某个页面被验证码、登录失效或反爬策略拦住，脚本会尽量保留页面证据，方便下一轮针对性增强。
