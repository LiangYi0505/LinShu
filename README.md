<p align="center"><img src="./docs/linshu.png" width="84" alt="林枢图标"></p>
<h1 align="center">林枢 LinShu</h1>
<p align="center">在 Windows 上管理本地 AI 模型、画图，或为 AstrBot 接入知识库。</p>
<p align="center">
  <a href="https://github.com/LiangYi0505/LinShu/releases/download/v1.0.0/LinShu-Setup-1.0.0-x64.exe"><strong>下载安装版</strong></a> ·
  <a href="https://github.com/LiangYi0505/LinShu/releases/download/v1.0.0/LinShu-Portable-1.0.0-x64.zip"><strong>下载免安装 ZIP</strong></a> ·
  <a href="https://github.com/LiangYi0505/LinShu/releases/latest">更新说明与校验</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="https://github.com/LiangYi0505/LinShu/issues">反馈问题</a>
</p>

**1.0.0 正式版 · Windows 10 / 11 x64**　不用安装 Python 或 Git。安装包不含模型权重，按需要下载，也可以直接使用已有模型。

> **从旧 Beta 升级？** 正式版重新从 1.0.0 编号，旧版不一定能自动识别。请从系统托盘彻底退出林枢，手动下载安装版，选择原安装目录。模型和配置保留在 Data 中。免安装版请完整解压到新目录，保留 `public.edition`，双击 `林枢.exe`。

![林枢简洁模式：查看模型分类、搜索模型、启动和管理服务](docs/console.png)

## 快速上手

第一次打开，先选你想做的事。已有模型、绘画引擎或机器人时，可以先到「使用已有模型 → 检查本机资源」。

| 想做什么 | 第一步 |
| --- | --- |
| 在电脑上聊天 | 点「聊天 → 查看方案」，按硬件推荐选一个版本。检索、排序和语音都可选。 |
| 在本机画图 | 点「画一张图」，选新手模板，确认安装清单后再生成。无需提前安装 ComfyUI。 |
| 给 AstrBot 接知识库 | 选「让 AstrBot 查资料」。用云端对话时，本机只装向量检索模型也可以。 |
| 用已有的绘世或 ComfyUI | 选「接入设置」，按目录和端口选择引擎。给机器人画图时，再单独选择实例并同步。 |

- **模型管理**：导入本机模型、比较量化版本、评估内存和显存，按需启动服务。
- **AI 绘图**：14 套独立方案、62 项资源、8 套工作流。独立模式与外部引擎分开管理。
- **按需调度**：本机绘画需要显存时，可释放空闲的按需聊天权重。外部服务不受影响。

[完整指南](docs/guide.md) · [接入 AstrBot](docs/guide.md#接入-astrbot) · [从 Beta 迁移](docs/release-1.0.0.md) · [历史版本](https://github.com/LiangYi0505/LinShu/releases)

## 源码导航

| 位置 | 内容 |
| --- | --- |
| [main.py](main.py) · [src/](src/) | 启动入口、界面、模型管理与调度 |
| [drawing](src/drawing/) · [toolbox](src/toolbox/) · [runners](src/runners/) | 绘画、引擎接入和服务运行 |
| [tests/](tests/) | 离线测试和窗口回归 |
| [scripts/](scripts/) | 构建、安装器、发布清单和目录签名 |
| [docs/](docs/) | 快速开始、使用指南和版本说明 |

根目录的 `model-index.json` 是客户端读取的签名模型目录，保留原地址以兼容旧版本。

## 开发与许可

使用 [源码压缩包](https://github.com/LiangYi0505/LinShu/releases) 和 Python 3.11 x64（含 Tcl/Tk）。在独立源码目录打开 PowerShell：

```powershell
py -3.11 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
$env:PYTHONUTF8 = '1'
python -m pip install -r requirements.txt
$env:LINSHU_TEST_ROOT = "$PWD\temp\dev-library"
New-Item -ItemType Directory -Force -Path $env:LINSHU_TEST_ROOT | Out-Null
python main.py
```

构建、测试与版本发布见 [贡献说明](CONTRIBUTING.md)。项目自有代码使用 [MIT 许可](LICENSE)。内置运行时、第三方组件及模型遵循各自许可。请勿在问题反馈中附带 API 密钥、账号令牌或完整个人配置。
