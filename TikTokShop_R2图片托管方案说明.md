# TikTok Shop 图片托管与自动填链方案

## 1. 目标

当前商品图片保存在本地，手工上传到 TikTok Shop Media Center 再复制链接的流程较慢。  
本方案的目标是：

- 本地图片自动上传到 Cloudflare R2
- 上传完成后自动生成可公网访问的图片直链
- 将图片直链自动写入 TikTok Shop 导入表格，或进一步自动填入页面
- 整个方案不依赖自建 VPS 服务器，尽量降低成本和维护复杂度

## 2. 方案结论

推荐采用：

- `本地程序`
- `Cloudflare R2 对象存储`
- `自定义域名（推荐）`

不推荐一开始购买传统服务器。  
对本项目来说，真正需要在线的是“图片文件”，不是“整套程序”。程序可以继续在本地电脑运行。

## 3. 为什么选 Cloudflare R2

优点：

- 可通过 S3 兼容接口上传，开发成熟
- 成本低，适合图片托管
- 上传后可以通过公开域名访问图片
- 不需要维护 Linux 服务器、Nginx、证书和运维环境

费用预估：

- 小规模可从免费额度开始
- 长期使用通常主要成本是域名
- 如果图片总量不大，整体成本通常明显低于购买 VPS

备注：

- `r2.dev` 公共地址适合测试，不建议作为长期生产图片域名
- 正式使用建议绑定自定义域名，例如 `https://img.example.com`

## 4. 总体架构

```text
本地图片目录
    ->
本地上传程序
    ->
Cloudflare R2 Bucket
    ->
公开图片域名
    ->
TikTok Shop 图片 URL
```

## 5. 业务流程

推荐流程如下：

1. 本地程序扫描指定图片目录
2. 根据文件名、SKU 或约定规则生成对象路径（Key）
3. 上传图片到 Cloudflare R2
4. 上传成功后，根据“公开域名 + Key”拼接图片直链
5. 将图片直链输出到 CSV/Excel 映射表
6. 再由人工导入 TikTok Shop，或由自动化脚本继续填表/填网页

示例：

- 本地文件：`D:\images\A1001-main.jpg`
- 上传 Key：`products/A1001/main.jpg`
- 公开域名：`https://img.example.com`
- 最终 URL：`https://img.example.com/products/A1001/main.jpg`

## 6. TikTok Shop 可用链接要求

开发时必须确保输出的图片链接满足以下条件：

- 必须是公网可访问的 `HTTPS` 链接
- 打开链接后应直接返回图片文件，而不是网页预览页
- 链接应长期稳定，不应频繁变更
- 链接不能依赖登录权限
- 链接不能是会过期的临时签名链接
- 建议文件扩展名清晰，例如 `.jpg`、`.jpeg`、`.png`

特别注意：

- 不要将 `presigned URL` 作为 TikTok Shop 商品图链接使用
- `presigned URL` 适合临时授权，不适合长期商品图片引用

## 7. Cloudflare R2 侧需要准备的内容

开发前需完成以下准备：

1. 创建 Cloudflare 账号
2. 创建一个 R2 Bucket
3. 创建 R2 API Token 或 Access Key / Secret Key
4. 配置一个公开访问域名
5. 建议绑定自定义域名，例如 `img.example.com`

建议的目录组织：

- Bucket：`product-images`
- Key 规范：
  - `products/{sku}/main.jpg`
  - `products/{sku}/1.jpg`
  - `products/{sku}/2.jpg`
  - `variants/{sku}/{color}.jpg`

## 8. 程序实现范围建议

第一阶段建议只做最稳的核心能力，不要一开始就做浏览器自动操作。

### 第一阶段

- 读取本地图片
- 上传到 R2
- 自动生成公开图片链接
- 输出 CSV 或 Excel 映射结果

建议输出字段：

- `sku`
- `local_file`
- `r2_key`
- `image_url`
- `status`
- `error_message`

### 第二阶段

在第一阶段稳定后，再考虑：

- 自动匹配 TikTok Shop 模板列
- 自动写入商品导入表
- 自动打开后台页面并粘贴链接

## 9. 推荐的技术实现

推荐使用 Python 实现，原因：

- 本地批量文件处理方便
- 调用 S3 兼容接口成熟
- 可方便生成 CSV / Excel
- 后续如需网页自动化，可接 Playwright

建议依赖：

- `boto3` 或兼容 S3 的 SDK
- `pandas` 或 `openpyxl`
- `pathlib`
- `mimetypes`
- 如需自动填网页，可选 `playwright`

## 10. 程序核心逻辑

### 10.1 上传逻辑

程序需要完成：

- 遍历本地图片目录
- 按文件名或规则提取 SKU
- 生成统一的对象 Key
- 设置正确的 `Content-Type`
- 上传到 R2
- 上传后生成最终公开 URL

### 10.2 URL 生成逻辑

R2 上传成功后，程序不一定会直接返回可长期使用的公开链接。  
推荐做法是：

- 先拿到上传成功的对象 Key
- 再按固定规则拼接 URL

规则：

```text
final_url = public_base_url + "/" + key
```

示例：

```text
public_base_url = https://img.example.com
key = products/A1001/main.jpg
final_url = https://img.example.com/products/A1001/main.jpg
```

### 10.3 幂等与覆盖策略

建议明确以下策略：

- 如果同名文件已存在，是否覆盖
- 如果本地文件重复上传，是否跳过
- 是否按文件内容哈希去重
- 是否记录上传日志，避免重复处理

推荐初版策略：

- 同 Key 默认覆盖
- 输出上传日志
- 保留失败记录，便于重试

## 11. 文件命名和映射建议

如果本地图片和商品存在固定关系，建议提前约定命名规则。

推荐示例：

- `A1001-main.jpg`
- `A1001-1.jpg`
- `A1001-2.jpg`
- `A1001-red.jpg`

程序可据此解析：

- `sku`
- 主图
- 附图
- 变体图

如果命名规则不稳定，建议增加一个映射表输入，例如：

- `sku`
- `local_file`
- `image_type`
- `variant`

## 12. 异常处理要求

开发时应覆盖以下异常：

- 本地文件不存在
- 文件不是合法图片
- 上传失败
- 凭证错误
- Bucket 不可访问
- 域名未配置或访问异常
- 生成的 URL 打开后不是图片

建议程序输出：

- 成功数量
- 失败数量
- 失败原因明细
- 可重试列表

## 13. 安全与稳定性要求

必须注意以下几点：

- 不要在代码中明文写死 Access Key 和 Secret Key
- 凭证应通过配置文件或环境变量读取
- 不要使用临时 presigned URL 作为商品图最终链接
- 自定义域名应保持长期稳定
- 公开访问的 bucket 只用于商品图片，不建议混放敏感文件

## 14. 最低可交付版本

开发的最小可用版本建议为：

1. 选择本地图片目录
2. 读取配置中的 R2 参数
3. 上传图片到指定 bucket
4. 自动生成图片直链
5. 导出 `CSV`
6. 在结果中标记成功和失败

该版本即可先替代“手工上传再复制链接”的流程。

## 15. 后续可扩展方向

- 支持 Excel 批量映射导入
- 支持按 SKU 自动归类图片
- 支持断点续传
- 支持失败重试
- 支持图片压缩与格式转换
- 支持图片尺寸校验
- 支持网页自动填 TikTok Shop 后台
- 支持 GUI 界面

## 16. 给开发人员的明确要求

开发时请按以下原则实现：

- 使用 Cloudflare R2 作为图片对象存储
- 不购买或依赖 VPS 服务器
- 程序默认在本地 Windows 环境运行
- 输出必须是 TikTok Shop 可直接使用的公网图片直链
- 直链必须基于固定公开域名生成，而不是临时签名链接
- 第一阶段优先完成“上传 + 生成链接 + 导出结果”
- 第二阶段再考虑网页自动填充

## 17. 实施建议

建议按以下顺序实施：

1. 先完成 R2 Bucket 和自定义域名配置
2. 先写最小上传脚本，验证 URL 能否在浏览器直接打开图片
3. 再补 CSV/Excel 导出
4. 用少量 SKU 做端到端测试
5. 确认 TikTok Shop 可接受该链接后，再做批量化和自动化

## 18. 参考资料

- Cloudflare R2 Pricing: https://developers.cloudflare.com/r2/pricing/
- Cloudflare R2 Public Buckets: https://developers.cloudflare.com/r2/buckets/public-buckets/
- Cloudflare R2 Presigned URLs: https://developers.cloudflare.com/r2/api/s3/presigned-urls/
- Cloudflare R2 Upload objects: https://developers.cloudflare.com/r2/objects/upload-objects/

