<p align="center"><img src="./docs/linshu.png" width="84" alt="林枢图标"></p>
<h1 align="center">林枢 LinShu</h1>
<p align="center">在 Windows 上用本地模型聊天、画图，或跟着向导搭建自己的 QQ 陪伴机器人。</p>
<p align="center">
  <a href="https://github.com/LiangYi0505/LinShu/releases/download/v1.0.4/LinShu-Setup-1.0.4-x64.exe"><strong>下载安装版</strong></a> ·
  <a href="https://github.com/LiangYi0505/LinShu/releases/download/v1.0.4/LinShu-Portable-1.0.4-x64.zip"><strong>下载免安装 ZIP</strong></a> ·
  <a href="https://github.com/LiangYi0505/LinShu/releases/tag/v1.0.4">更新说明与校验</a> ·
  <a href="docs/guide.md">使用指南</a> ·
  <a href="https://github.com/LiangYi0505/LinShu/issues">反馈问题</a>
</p>

**1.0.4 正式版 · Windows 10 / 11 x64**　第一次使用，推荐下载安装版。不用提前装 Python、Git 或 ComfyUI。模型权重按需下载，已有的模型和服务也能接着用。

## 你想先做什么？

| 用途 | 从这里开始 |
| --- | --- |
| 在电脑上聊天 | 首页 → 在电脑上聊天 → 查看方案。林枢会根据内存和显存推荐模型。只想聊天，先装一个主模型就好。 |
| 画第一张图 | 首页 → 画一张图 → 选择模板。进入创作页再看缺少哪些资源。已有 ComfyUI 或绘世可以直接接入。 |
| 和机器人在 QQ 聊天 | 机器人 → 搭建 QQ 陪伴机器人。选择 AstrBot 实例，检查 QQ 连接，再按需添加陪伴和记忆插件。 |
| 让机器人查自己的资料 | 首页 → 连接机器人 → 让 AstrBot 查资料。先接入向量检索，资料多了再考虑重排序。 |

![林枢简洁模式：查看模型分类、搜索模型、启动和管理服务](docs/console.png)

## 1.0.4：从 GitHub 下载 QQ 消息桥接

使用 OneBot 接 QQ？在 **机器人 → 收发 QQ 消息** 里先看已有版本。还没安装时，点 **GitHub 下载**，选择 SnowLuma 2.4.4（推荐）或 2.4.3。林枢从 [JosephTian876/SnowLuma](https://github.com/JosephTian876/SnowLuma/releases) 获取 Windows x64 完整版，校验通过后再让你确认安装。

点「检查更新」可查看作者最新正式版。不同版本独立安装，原有配置保留在旧目录，不自动切换版本或迁移登录。使用官方 QQ 接入的用户不需要安装 SnowLuma。[详细步骤](docs/guide.md#组件中心--snowluma)

## 跟着向导搭建 QQ 陪伴机器人

1. **选机器人。** 已有 AstrBot 就选原来的实例；没安装可以从向导打开官方下载页。连接测试会区分「面板能打开」和「QQ 桥接已连上」。
2. **选插件。** 先用陪伴小屋和记忆面板，想增加场景互动、一起看视频，再勾选陪伴地图和「我会陪你刷视频」。向导只补装勾选的缺项，不覆盖旧版插件。
3. **试一次私聊。** 复制示例到 QQ，确认角色能回复、记住偏好。向导不代发消息。插件设置可以按实例备份，备份不含聊天记录和记忆数据库。

![林枢 QQ 陪伴部署向导示例：已有两个插件，选择补装陪伴地图](docs/companion.png)

林枢负责引导和检查，机器人仍由 AstrBot 运行。已有云端聊天模型也可以用，单纯收发 QQ 消息不需要下载本地模型。第三方插件由 AstrBot 从作者仓库安装，不随林枢打包。[查看接入条件、手动安装和备份说明](docs/guide.md#qq-陪伴机器人)

## 让已有的电脑跑得动

- **挑模型**：比较量化版本和预计资源占用，也可以搜索中文角色扮演、情绪识别、决策或重排序模型。
- **省显存**：按需加载模型。绘画需要显存时，可释放由林枢管理的空闲聊天权重，不会关闭外部服务。
- **少装一份**：在「使用已有模型 → 检查本机资源」查找已登记的模型、SnowLuma 和 ComfyUI。

## 安装与升级

- **安装版升级**：从系统托盘彻底退出林枢，再选择原安装目录。模型和配置保留在 Data 中，上一版程序保存在 Rollback 中。早期 Beta 用户请手动下载安装版。
- **免安装版**：完整解压到新目录，保留 `public.edition`，双击 `林枢.exe`。GitHub 自动生成的 Source code 是源码，不是免安装版。

[完整指南](docs/guide.md) · [从 Beta 迁移](docs/release-1.0.0.md) · [历史版本](https://github.com/LiangYi0505/LinShu/releases)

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
