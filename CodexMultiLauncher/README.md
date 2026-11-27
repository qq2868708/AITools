# Codex TokenAPI 多实例控制台

这是一个独立的 Windows 本地小工具，用浏览器配置并启动 Codex 桌面客户端。导入配置的开关直接控制原配置及其现有进程；新建实例拥有独立的 `CODEX_HOME`、`APPDATA`、`LOCALAPPDATA`，并通过 `TOKENAPI_API_KEY` 注入自己的 TokenAPI。

## 使用

1. 双击 `start.bat`，或在 PowerShell 执行 `.\start.ps1`。
2. 浏览器打开后点击“导入本机配置”。工具会读取 `.codex-sub2api` 的隔离配置和 `.codex` 的默认配置，导入成两张实例卡片；API 信息按文件中选中的 Provider 读取。
3. 需要新增配置时点击“新建实例”，填写实例名称、工作区、TokenAPI 地址、Token 和模型。
4. 点击“保存”；卡片标题区的 Toggle 直接负责启动或关闭该实例，顶部“同时启动全部”可以一次启动所有配置。
5. 展开卡片，在“任务栏图标”中选择 Codex 原版、蓝、绿、橙、紫、粉六种预设；新实例默认原版。已有实例的选择立即保存，运行中约 2～4 秒应用，无需重启 Codex。新建草稿随配置一起保存。
6. 展开配置区后可以点击“设为默认”，默认配置会显示“默认配置（现有配置）”标记；导入的 `.codex` 实例首次会作为默认配置。
7. 配置卡片默认折叠，可用工具栏的“全部展开/全部折叠”统一切换。

配置和 DPAPI 加密后的 Token 默认存放在 `%LOCALAPPDATA%\CodexMultiLauncher`。Token 不会通过 `/api/state` 返回浏览器。如果系统不是 Microsoft Store 安装的 Codex，可以在每个实例中填写 `ChatGPT.exe` 的完整路径；留空时工具会自动从 Codex AppX 包中查找最新版本。

实例状态会同时检查启动器进程和 Codex 的实际 `ChatGPT.exe` 进程。导入的现有 `.codex` / `.codex-sub2api` 配置也会按其应用数据目录识别已经运行的客户端，即使客户端不是由本工具启动的。

导入卡片的开关关闭时，会停止该原配置下的全部 Codex 窗口；再次打开时使用同一个原配置目录，不另建副本。已运行的配置再次收到启动请求会保持运行。每次刷新都会读取实例实际目录下的 `config.toml`，显示当前选中的 Provider、API 地址、模型、推理强度、协议、上下文设置和认证来源，不会返回 Token 明文。若文件无法读取或解析，卡片明确报错，不回退显示导入时的旧值。这些信息代表文件当前值，不代表已经核验运行中会话的请求配置。

导入实例的 API 配置在界面上只读，修改时直接编辑卡片注明的原始 `config.toml`；保存按钮只保存实例名称、工作区和客户端路径等启动器信息。新建实例仍可在界面配置 API 并保存到其独立目录。

## 运行要求

- Windows 10/11
- Python 3.11 或更高版本（使用标准库 `tomllib` 解析真实配置）
- 已安装 Codex 桌面版；Microsoft Store 版本使用与参考快捷方式相同的 `Invoke-CommandInDesktopPackage` 隔离启动方式

服务只绑定 `127.0.0.1`。`start.bat` / `start.ps1` 通过 WMI 启动独立的隐藏后台服务，启动窗口或 Codex 关闭后控制台仍可使用；重复启动会复用现有服务。日志保存在配置目录的 `server.log`。需要停止控制台服务时，可结束 `/api/health` 返回的服务 PID；这不会停止已经运行的 Codex 实例。直接执行 `python server.py` 仍可前台运行，前台模式不保证独立于调用方的进程树。

任务栏分组由后台服务的 `taskbar-watch.ps1` / `TaskbarIdentity.cs` 管理：每个配置拥有稳定且独立的窗口 AppUserModelID，即使选用同一图标也不会归到另一配置的组里。同一配置的多个窗口仍属于同一组。服务按真实 Codex 进程识别已有窗口，并持续接管新建窗口；Codex 自己继续更新完成数量 overlay，启动器不读取或替换完成数字。不修改 Store 安装包、系统任务栏合并设置或 Codex API 配置。

卡片会显示“任务栏图标已应用”或失败状态；失败详情在实例目录的 `taskbar-status-<PID>.json` 和 `taskbar-watcher-<PID>.log`。控制台服务需要保持运行以接管后续窗口。旧版服务已运行时，需要先重启控制台服务再刷新页面，`start.ps1` 本身只复用现有服务。

`icons/` 来自当前已安装 Codex 的 `app/resources/chatgpt-tray-light.ico`，默认 ICO 保留原文件，变色版本仅修改线条颜色并保留透明度；提供多种尺寸供任务栏缩放。更新图案时可运行 `python generate_icon_presets.py --resources <Codex安装目录/app/resources>`（仅生成工具需要 Pillow，控制台运行时不需要）。旧版字母预设会按颜色迁移，实例任务栏身份不变。

## 验证

在仓库根目录运行 `python -m unittest discover -s CodexMultiLauncher -p test_server.py` 和 `node --test CodexMultiLauncher/test_app.mjs`。

Windows 完整启动链测试：设置 `$env:CODEX_LAUNCHER_INTEGRATION = '1'`，再运行 `python -m unittest discover -s CodexMultiLauncher -p test_windows_launcher.py`。测试编译临时探针程序并通过真实包启动、进程发现和停止流程验证，不启动真实 Codex，也不调用 API。

任务栏跨进程测试：同样设置 `CODEX_LAUNCHER_INTEGRATION=1`，运行 `python -m unittest discover -s CodexMultiLauncher -p test_taskbar_windows.py`。它仅创建并关闭专用测试窗口，验证不同进程的 AUMID/图标读回、运行中更换图标、同一进程新窗口接管，不操作已有 Codex 窗口。
