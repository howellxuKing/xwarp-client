"""Windows TUN config for sing-box in front of the official Hysteria core.

sing-box creates the virtual NIC and routes by domain. Allowlisted names go
to the local Hysteria SOCKS inbound. Everything else, including private
addresses, is direct and is not sent into the tunnel.

Official Hysteria TUN cannot do this: it only has IP CIDR routes, and the
official client has no ACL. A default route into that TUN would deliver
non-AI traffic to the server, which rejects it.
"""

from constants import LOCAL_PROXY_HOST, LOCAL_SOCKS_PORT

TUN_INTERFACE = "xwarp"
# Outside RFC1918 so LAN prefixes can be kept off the virtual NIC.
TUN_ADDRESS = "198.18.0.1/30"
# Only allowlisted DNS names are answered from this range. It is not a
# general bypass list. 198.18.0.0/30 is the NIC itself and is not included.
FAKEIP_RANGE = "198.18.4.0/22"
AI_OUTBOUND = "ai"
DIRECT_OUTBOUND = "direct"

# Kept on the physical NIC. 198.18.4.0/22 is intentionally absent.
DIRECT_ROUTE_EXCLUSIONS = (
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "127.0.0.0/8",
    "224.0.0.0/4",
    "255.255.255.255/32",
)

CORE_PROCESS_NAMES = ("xwarp-core.exe", "sing-box.exe")


def decide_start(platform, is_admin):
    """Return what connect is allowed to do. Never selects a system proxy."""
    if platform != "win32":
        return "error", "TUN 仅支持 Windows，专线未开启"
    if not is_admin:
        return "elevate", None
    return "start", None


def elevation_was_denied():
    return "需要管理员权限才能创建 TUN。提权已取消，专线未开启，也没有改系统代理。"


def build_singbox_config(domains, socks_host=LOCAL_PROXY_HOST, socks_port=LOCAL_SOCKS_PORT):
    if socks_host != "127.0.0.1":
        raise ValueError("SOCKS inbound must stay on loopback")
    if isinstance(socks_port, bool) or not isinstance(socks_port, int):
        raise ValueError("socks port")
    if not 1 <= socks_port <= 65535:
        raise ValueError("socks port")
    suffixes = list(domains.suffixes)
    exact = list(domains.exact)
    dns_rules = []
    route_rules = [
        {
            "process_name": list(CORE_PROCESS_NAMES),
            "action": "route",
            "outbound": DIRECT_OUTBOUND,
        },
        {
            "ip_is_private": True,
            "action": "route",
            "outbound": DIRECT_OUTBOUND,
        },
        {"port": 53, "action": "hijack-dns"},
        {
            "action": "sniff",
            "sniffer": ["tls", "http", "quic"],
            "timeout": "300ms",
        },
    ]
    if suffixes:
        dns_rules.append({
            "domain_suffix": suffixes,
            "action": "route",
            "server": "ai-dns",
        })
        route_rules.append({
            "domain_suffix": suffixes,
            "action": "route",
            "outbound": AI_OUTBOUND,
        })
    if exact:
        dns_rules.append({
            "domain": exact,
            "action": "route",
            "server": "ai-dns",
        })
        route_rules.append({
            "domain": exact,
            "action": "route",
            "outbound": AI_OUTBOUND,
        })
    return {
        "log": {"level": "warn", "timestamp": True},
        "dns": {
            "servers": [
                {"type": "fakeip", "tag": "ai-dns", "inet4_range": FAKEIP_RANGE},
                {"type": "local", "tag": "local-dns"},
            ],
            "rules": dns_rules,
            "final": "local-dns",
        },
        "inbounds": [
            {
                "type": "tun",
                "tag": "tun-in",
                "interface_name": TUN_INTERFACE,
                "address": [TUN_ADDRESS],
                "mtu": 1500,
                "auto_route": True,
                "strict_route": True,
                "dns_mode": "hijack",
                "route_exclude_address": list(DIRECT_ROUTE_EXCLUSIONS),
            }
        ],
        "outbounds": [
            {
                "type": "socks",
                "tag": AI_OUTBOUND,
                "server": socks_host,
                "server_port": socks_port,
                "version": "5",
            },
            {"type": "direct", "tag": DIRECT_OUTBOUND},
        ],
        "route": {
            "auto_detect_interface": True,
            "final": DIRECT_OUTBOUND,
            "rules": route_rules,
        },
    }
