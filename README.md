# XWarp AI 专线

XWarp Connect 是面向 Windows 的 XWarp 客户端。输入服务端提供的 `XWARP://EXAMPLE_NOT_A_REAL_KEY` 后，用一个开关连接专线：创建 TUN 虚拟网卡，只让允许的 AI 域名进入 Hysteria 隧道，其他流量直连。

深色界面突出 AI 专线：圆形电源开关、清晰的启停状态，以及 ChatGPT、Claude、Perplexity 等 AI 服务卡片。支持粘贴激活码和回车激活。

![XWarp AI 专线客户端界面](docs/client-ready.png)

## 下载与使用

在 [Releases](https://github.com/howellxuKing/xwarp-client/releases) 下载 Windows x64 ZIP，解压到可写目录，运行 `XWarp.exe`，粘贴 KEY 后开启专线。创建 TUN 需要管理员权限。若 UAC 被拒绝，客户端保持未连接，也不会改成全局系统代理。

请保留同目录中的 `xwarp-core.exe`、`sing-box.exe`（及其官方 Windows 包里的 `wintun.dll`）、`_internal` 和其他文件。当前版本是免安装的目录式应用，不是单文件程序。

`xwarp-core.exe` 是官方 Hysteria 2 客户端，只负责用现有的 `XWARP://` / `hy2://` KEY 建立隧道，并在 `127.0.0.1:10808`（SOCKS5）和 `127.0.0.1:10809`（HTTP）监听。官方客户端没有客户端 ACL，TUN 也只能按 IP 段收进或排除流量，不能按域名分流。因此不要给它写 `acl:`，也不要让它把 `0.0.0.0/0` 收进隧道，否则非 AI 网站会被送进服务器再被拒绝。

域名分流由旁边的 sing-box 完成。它创建名为 `xwarp` 的 TUN。`ai_domains.txt` 里的域名经本地 SOCKS 进入 Hysteria；其余流量，包括局域网，从物理网卡直连，不进入隧道。允许列表里的域名先被解析成仅供分类用的地址，这样隧道看到的是域名而不是裸 IP。这个地址段不是绕过规则，也不包含 `geosite:cn`。系统 DNS 仍回答其他域名。

`ai_domains.txt` 需要和服务端允许列表一起维护。普通一行匹配该域名和全部子域名；以 `=` 开头只匹配一个主机。源码运行时改完文件再重新开启即可。打包后的程序优先读取 `XWarp.exe` 同目录的 `ai_domains.txt`，没有则使用安装包里的副本。不要把 `google.com`、`x.com` 这类后缀写进去。

当前只接管 IPv4。IPv6 不进入这块虚拟网卡，因此保持直连，只走 IPv6 的 AI 访问也不会进隧道。不带域名的裸 IP 连接，以及不经过系统 DNS、只按 IP 直连的程序，同样直连。和别人共用 CDN 地址的网站不会因为那个 IP 被送进隧道。

关闭窗口会关掉 TUN 并结束本次启动的 `xwarp-core.exe` 和 `sing-box.exe`。窗口进程被结束后，随连接启动的恢复进程也会结束这两个进程。若恢复进程一起被结束，下次启动会根据同目录的 `proxy_backup.json` 再清理一次。更早的版本如果留下了指向 `127.0.0.1:10809` 的系统代理或本程序的 PAC，启动时会清掉，避免流量被送进隧道。

KEY 和节点配置保存在本地。请勿公开或上传自己的 `config.json`、`xwarp_client.yaml` 或 KEY。

## 从源码运行

需要 Windows、管理员权限和 Python 3.12。安装依赖：

```powershell
python -m pip install -r requirements.txt
```

将官方 Windows x64 Hysteria 2 核心命名为 `xwarp-core.exe`，将 sing-box 1.14 或更新的 Windows x64 官方构建（含 `wintun.dll`）命名为 `sing-box.exe`，放在源码目录，然后运行：

```powershell
python main.py
```

Hysteria 核心来自 [apernet/hysteria](https://github.com/apernet/hysteria)。sing-box 来自 [SagerNet/sing-box](https://github.com/SagerNet/sing-box)，许可证是 GPL-3.0-or-later，并且禁止衍生作品在未获同意时使用其名称或暗示关联。本仓库不附带 sing-box 二进制。程序只是启动它并写入不含 KEY 的 JSON 配置，没有和它静态链接。若你自行分发 `sing-box.exe`，需要同时履行 GPL-3.0 对 sing-box 源码的义务。`wintun.dll` 随 sing-box 官方 Windows 包提供，遵循该包中的许可证。

## 打包

```powershell
python -m pip install -r requirements-build.txt
python -m PyInstaller --noconfirm XWarp.spec
Copy-Item xwarp-core.exe dist/XWarp/xwarp-core.exe
Copy-Item sing-box.exe dist/XWarp/sing-box.exe
Copy-Item wintun.dll dist/XWarp/wintun.dll
```

发布时将 `dist/XWarp` 的完整内容压缩为 ZIP。不要加入激活后生成的配置文件，也不要加入 `proxy_backup.json`。`ai_domains.txt` 会打进安装包。

## 项目结构

- `main.py`：界面、KEY 解析、核心进程和 TUN 生命周期。
- `client_ui.py`：AI 专线界面和状态展示。
- `ai_domains.txt`：进入隧道的 AI 域名。
- `tun_config.py`：生成 sing-box 的 TUN 配置。
- `client_config.py`：生成不含 ACL、不含 TUN 的 Hysteria 客户端配置。
- `XWarp.spec`：PyInstaller 打包配置。
- `logo.png`：客户端 Logo。

服务端独立部署和维护，通过 KEY 与客户端衔接。该公开仓库仅包含客户端代码和客户端发布包。

## English

XWarp Connect is the Windows client. After you paste the server KEY (`XWARP://EXAMPLE_NOT_A_REAL_KEY` is only a fake example) and turn the switch on, the app creates a TUN virtual adapter. Only the domains in `ai_domains.txt` enter the Hysteria tunnel. Every other flow, including apps that ignore the WinINET proxy, goes direct.

TUN needs Administrator. If elevation is cancelled, the client stays disconnected and does not install a catch-all system proxy.

`xwarp-core.exe` is the official Hysteria 2 client. It only carries the existing KEY, certificate, and auth, and listens on `127.0.0.1:10808` (SOCKS5) and `127.0.0.1:10809` (HTTP). That client has no ACL, and its own TUN can only include or exclude IP ranges, so this app does not put an `acl:` block in its config and does not give it `0.0.0.0/0`.

sing-box 1.14 or newer is the TUN frontend. Allowlisted names are sent to the local SOCKS port. Private and other traffic is direct. A file named `ai_domains.txt` next to `XWarp.exe` overrides the bundled list. Keep that file aligned with the server allowlist. Do not add broad suffixes such as `google.com` or `x.com`.

Only IPv4 is captured. IPv6 stays direct, so an AI site that connects only over IPv6 does not enter the tunnel. Connections that never present a domain, including raw IP literals and apps that skip system DNS, also stay direct. A shared CDN address is not pulled into the tunnel just because some other site uses it.

Closing the window, or the restore process after the window is killed, stops only the `xwarp-core.exe` and `sing-box.exe` started by this run and removes the TUN. The next launch cleans a leftover session if that restore process was killed too.

sing-box is GPL-3.0-or-later. This repository does not vendor the binary. Shipping `sing-box.exe` yourself also means shipping sing-box's license obligations. The program execs sing-box; it does not link it. `wintun.dll` comes from the official sing-box Windows archive.

Do not publish `config.json`, `xwarp_client.yaml`, or a real KEY.
