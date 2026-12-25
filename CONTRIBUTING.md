# 维护与发布

## 改功能时从哪里入手

- 主程序、启动配置与单实例：`ai_model_center.py`；简洁视图：`simple_ui.py`；模型中心：`hub_ui.py`；一键配置：`starter.py`。
- 新增可下载模型：在 `recipes.json` 固定来源、修订、文件体积与摘要，同时检查 `recognize.py`、`machine_fit.py`、`engines.py` 和 `model_search.py`。需要新协议时补齐启动、退出、真实接口校验和体验中心适配；检查分类数量断言。不要把普通项目页标作可直下载的权重。
- 模型入库/端口：`inventory.py`；硬件策略：`accel.py`、`dispatch.py`；进程生命周期：`managed.py`；原有服务兼容：`links.py`。
- UI：Tk 控件与图像仅由主线程操作，工作线程经队列返回结果。尤其不要在工作线程中直接访问窗口、执行 Tk 回调或释放 Tcl 对象。新增用户可见功能同步更新 `guide_content.py` 和快速开始。
- 发布：`app_version.py`、`updates.py`、`build.ps1`、`installer.nsi` 和 `release.py`。新增源文件要加到 release.py 的白名单；独立数据文件也要加入 PyInstaller 参数。保留 `.gitattributes`，确保二进制与校验文件不被自动转换换行。

## 模型商店与绘画的模块边界

- `market_index.py` 做搜索、分类、适配和排序。每页只留一份结果，滚动直接定位可见行。新增筛选条件时同步更新缓存键；展开、鼠标悬停和滚动不应触发重新评分。绘制路径不读硬盘或网络。
- `drawing/catalog.py` 校验数据，`graphs.py` 只构建随包工作流。`assets.py` 负责断点续传、文件校验和发布；`comfy.py` 管本机 HTTP 和自建子进程。`service.py` 负责一次生成及保存，不引用 UI。`panel.py` 容纳一个任务、一个进度快照和一个短时计时器；`view.py` 只绘制，不执行推理。不要为每张卡片或每次绘制新建线程。
- 普通模型的来源映射由 download_nodes.py 和 model_feed.py 校验，绘画来源由 drawing/catalog.py 和 drawing/routes.py 管理。镜像需要逐文件匹配版本、大小和摘要。引擎接入、实例选择与 AstrBot 插件放在 toolbox/；官方便携引擎只由 drawing/assets.py 安装。新增外部安装入口不能改动已有目录或自动绑定机器人。
- 新工作流需修改本地代码、校验节点和补测试，不从目录加载 Python、命令或任意工作流。只有端到端实测过的方案才标为已实测。外部 ComfyUI 不属于林枢，不能停止其进程或清空队列。

## 验证一份干净源码

先按照 README 建立虚拟环境与独立的 LINSHU_TEST_ROOT。不要在正式使用的模型目录内进行测试。以下在同一个 PowerShell 会话中执行：

```powershell
New-Item -ItemType Directory -Force -Path .\temp | Out-Null
$env:TEMP = $env:TMP = (Resolve-Path .\temp).Path
$env:PYINSTALLER_CONFIG_DIR = $env:TEMP
python -m unittest test_delivery test_judge test_nodes test_machine_fit test_inventory test_dispatch test_agent test_beta test_manager test_studio test_lab test_components test_drawing test_modules test_market test_comfy_profiles test_art_routes test_download_routes test_atelier test_browser_links test_resources
python test_stress.py
.\build.ps1
python release.py
python test_delivery.py --installer
Get-Content .\dist\SHA256SUMS.txt
```

界面压力测试需要交互式 Windows 桌面。release.py 首次执行会下载并校验固定版 NSIS。安装测试用临时目录与 /SANDBOX，不创建系统快捷方式或写卸载项。发布前核对 dist 下的 Setup、Portable、Source 三个文件以及 SHA256SUMS.txt，不要把整个 dist 或工作目录上传。

## 只发布模型目录（不必重新打包应用）

客户端读取仓库 main 分支根目录的 `model-index.json`。此文件由 `sign_feed.py` 生成。先把上版 payload.entries 另存为仓库外的 JSON 数组，再补充经过核实的条目；格式见 recipes.json。它是内置清单之上的**累计覆盖层**，不是相对上次的差分。每个 repo 只有一个版本。换权重须更换 rev，同一编号不重复签发。

维护者在仓库外保管 32 字节 Ed25519 私钥并单独备份，仓库中只有 model_feed.PUBLIC 公钥。签名前把环境变量 LINSHU_ENTRIES 和 LINSHU_SIGNING_KEY 设为这两个文件的绝对路径，在开发仓库执行：

```powershell
$next = 1 + (Get-Content model-index.json -Encoding UTF8 -Raw | ConvertFrom-Json).payload.version
python sign_feed.py $env:LINSHU_ENTRIES $next --key $env:LINSHU_SIGNING_KEY
python -m unittest test_manager
```

先用隔离数据目录验证「导入目录 → 应用 → 搜索 → 回退」，再单独提交签名后的 model-index.json 到 main。不要把密钥或个人数据加入版本库。分叉仓库需要在首次构建前换成自己的公钥并重新签发随包目录。

扩充已有绘画架构时，在签名命令末增加 `--images $env:LINSHU_IMAGES`，传入仓库外的 UTF-8 JSON 数组。每项按 `drawing/catalog.json` 的 images 条目填写，新增唯一 key，并加 graph 字段指向内置工作流（如 sd15）。固定上游 rev、每个文件的大小和 SHA-256；多文件按扩散模型、文本编码器、VAE 排列。最多 100 条，不覆盖内置 key。每版须带齐仍需保留的扩展项；省略 images 表示本版无额外绘画条目。老版本客户端不识别此字段，会保留原目录。用 `python -m unittest test_drawing test_manager` 验证应用和回退。

## 扩展组件下载渠道

在 component_sources.py 的 PROVIDERS 注册 Source。未来直链适配器使用 kind="download"，提供 fetch(inbox, cancel_event, report)，在工作线程内将文件写入接收目录，限制大小、超时和重定向，响应取消，完成后再将临时文件重命名为独立 ZIP 并返回本地路径。当前不需要下载服务器。不要从远程配置加载代码或安装命令。

分享渠道在 component_sources.py 的 SHARES 表登记 ID、名称、固定域名与 URL 路径格式，share_link 严格验证 HTTPS、域名、路径及 4 位提取码；PROVIDERS/UI、独立本机设置与入站下载队列共享这张表。增加渠道后补上跨域名、恶意 URL、旧 schema 迁移、双配置保存和 UI 测试。网盘下载仍在用户浏览器中进行，不储存网页登录凭据。

所有渠道复用 components.inspect 和 Store.install：先按随包清单校验，再预览、确认、复核和登记。新增版本时独立核验文件来源、清单和程序入口，更新清单摘要并补充测试。源码与发行包不含私人分享链接、提取码或桥接程序。

## 发布下一版本

1. 在独立源码目录更新代码、帮助与版本说明。先运行测试和本地构建，确认没有把用户的配置、模型或密钥放入源码。
2. 将变更提交到自己的 GitHub 仓库。在已验证的提交上打版本标签：Beta 版示例 `v1.11.0-beta.48`，正式版使用 `v1.11.0`，将该标签推送到 origin。创建新标签前核对版本号，避免复用旧版。
3. `v1.11.0-beta.1`、`v1.11.0-beta.2`、`v1.11.0-beta.5` 至 `v1.11.0-beta.14` 和 `v1.11.0-beta.47` 使用本地测试包，工作流跳过这些标签。后续带 `-beta.N` 的标签自动标为 GitHub 预发布。标签工作流在临时目录中使用标签版本与当前仓库名构建，执行测试后将安装包、ZIP、源码和校验文件放入 Releases。需要仓库允许 Actions 和写入 Release。
4. 检查正式版四个附件与 SHA-256，并在独立测试安装中验证更新。未绑定版本在设置中手动填写仓库；标签构建版本会绑定实际构建仓库。
