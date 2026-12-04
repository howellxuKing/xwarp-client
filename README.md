# XWarp AI 专线

XWarp Connect 是面向 Windows 的 XWarp 客户端。输入服务端提供的 `XWARP://...` KEY 后，用一个开关连接专线：AI 网站走本地代理，其他网站直连。

深色界面突出 AI 专线：圆形电源开关、清晰的启停状态，以及 ChatGPT、Claude、Perplexity 等 AI 服务卡片。支持粘贴激活码和回车激活。

![XWarp AI 专线客户端界面](docs/client-ready.png)

## 下载与使用

在 [Releases](https://github.com/howellxuKing/xwarp-client/releases) 下载 Windows x64 ZIP，解压到可写目录，运行 `XWarp.exe`，粘贴 KEY 后开启专线。

请保留同目录中的 `xwarp-core.exe`、`_internal` 和其他文件。当前版本是免安装的目录式应用，不是单文件程序。

客户端使用 Hysteria 2 核心，监听本机 HTTP 代理 `127.0.0.1:10809` 和 SOCKS5 代理 `127.0.0.1:10808`。开启专线后，Windows 当前用户的自动配置脚本（PAC）只让 `ai_domains.txt` 中的 AI 域名走 `127.0.0.1:10809`，其余网站返回 `DIRECT`，由系统直接连接，不进入隧道。手动代理保持关闭，避免不读取 PAC 的程序把所有流量送进隧道。

这份域名表是客户端分流的依据，需要和服务端允许的 AI 域名一起维护。普通一行匹配该域名和全部子域名；以 `=` 开头只匹配一个主机。源码运行时改完文件再重新开启即可。打包后的程序优先读取 `XWarp.exe` 同目录的 `ai_domains.txt`，没有则使用安装包里的副本。

使用 Windows 系统代理设置的程序（包括 Edge、Chrome 以及其他走 WinINET 的程序）会遵守这份 PAC。不读取自动配置脚本、或者自己指定了 `127.0.0.1:10808` / `10809` 的程序不会按这个列表分流：手动代理是关闭的，所以前者直接连接；后者仍把所有目标送进隧道。官方 Hysteria 2 客户端没有客户端 ACL，因此不能在核心里再做一层「AI 走代理、其他直连」。服务端若拒绝某个目标，这个目标即使被送进隧道也会失败。

关闭窗口会恢复开启前的 `ProxyEnable`、`ProxyServer`、`ProxyOverride` 和 `AutoConfigURL`。界面进程被结束时，随连接启动的恢复进程会在父进程退出后写回这些值，并只结束本次启动的 `xwarp-core.exe`。若恢复进程也被一起结束，下次启动会根据同目录的 `proxy_backup.json` 恢复。更早的版本在异常退出时只把 `ProxyEnable` 设为 0，没有留下可恢复的旧设置；本版本从这次连接开始保存。

KEY 和节点配置保存在本地。请勿公开或上传自己的 `config.json`、`xwarp_client.yaml`、`proxy_backup.json` 或 KEY。

## 从源码运行

需要 Windows 和 Python 3.12。安装依赖：

```powershell
python -m pip install -r requirements.txt
```

将兼容的 Windows x64 Hysteria 2 核心放在源码目录中并命名为 `xwarp-core.exe`，然后运行：

```powershell
python main.py
```

Hysteria 核心来自 [apernet/hysteria](https://github.com/apernet/hysteria)，第三方组件遵循各自的许可证。

## 打包

```powershell
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm XWarp.spec
Copy-Item xwarp-core.exe dist/XWarp/xwarp-core.exe
```

发布时将 `dist/XWarp` 的完整内容压缩为 ZIP。不要加入激活后生成的配置文件，也不要加入 `proxy_backup.json`。`ai_domains.txt` 会打进安装包。

## 项目结构

- `main.py`：界面、KEY 解析、核心进程和系统代理控制。
- `client_ui.py`：AI 专线界面和状态展示。
- `ai_domains.txt`：走本地代理的 AI 域名。
- `routing.py`：域名匹配和 PAC。
- `system_proxy.py`：保存并恢复 Windows 系统代理。
- `XWarp.spec`：PyInstaller 打包配置。
- `logo.png`：客户端 Logo。

服务端独立部署和维护，通过 KEY 与客户端衔接。该公开仓库仅包含客户端代码和客户端发布包。
