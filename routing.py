"""Decide which hosts use the local proxy, and render the Windows PAC script."""

import ipaddress
import json
import os
import re

from constants import LOCAL_HTTP_PORT, LOCAL_PROXY_HOST

_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN_RE = re.compile(rf"^(?:{_LABEL}\.)+[a-z]{{2,63}}$")

# A suffix entry for any of these would send ordinary websites into the tunnel.
FORBIDDEN_SUFFIXES = frozenset({
    "google.com",
    "googleapis.com",
    "gstatic.com",
    "googleusercontent.com",
    "github.com",
    "githubusercontent.com",
    "microsoft.com",
    "windows.com",
    "windows.net",
    "live.com",
    "office.com",
    "azure.com",
    "azureedge.net",
    "blob.core.windows.net",
    "cloudflare.com",
    "amazonaws.com",
    "cloudfront.net",
    "akamai.net",
    "akamaized.net",
    "imgix.net",
    "cloudinary.com",
    "livekit.cloud",
    "x.com",
    "twitter.com",
    "t.co",
    "twimg.com",
    "facebook.com",
    "apple.com",
    "icloud.com",
    "baidu.com",
    "qq.com",
    "taobao.com",
    "jd.com",
    "bilibili.com",
    "aliyun.com",
    "tencent.com",
    "microsoftonline.com",
})

_PAC_TEMPLATE = """function FindProxyForURL(url, host) {
  host = String(host || "").toLowerCase().replace(/\\.+$/, "");
  if (!host || host === "localhost" || host === "127.0.0.1" || host === "::1") return "DIRECT";
  if (host.indexOf(":") >= 0 || host.indexOf(".") < 0) return "DIRECT";
  if (/^(?:\\d{1,3}\\.){3}\\d{1,3}$/.test(host)) return "DIRECT";
  var exact = __EXACT__;
  var suffixes = __SUFFIXES__;
  var i;
  for (i = 0; i < exact.length; i++) {
    if (host === exact[i]) return "__PROXY__";
  }
  for (i = 0; i < suffixes.length; i++) {
    var suffix = suffixes[i];
    if (host === suffix) return "__PROXY__";
    if (host.length > suffix.length + 1 &&
        host.substring(host.length - suffix.length - 1) === "." + suffix) {
      return "__PROXY__";
    }
  }
  return "DIRECT";
}
"""


class DomainList:
    def __init__(self, suffixes, exact):
        self.suffixes = tuple(suffixes)
        self.exact = tuple(exact)

    def uses_proxy(self, host):
        normalized = normalize_host(host)
        if not normalized or is_direct_host(normalized):
            return False
        if normalized in self.exact:
            return True
        for suffix in self.suffixes:
            if normalized == suffix or normalized.endswith("." + suffix):
                return True
        return False


def normalize_host(host):
    if host is None:
        return ""
    value = str(host).strip().lower().rstrip(".")
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    if "%" in value:
        value = value.split("%", 1)[0]
    return value


def is_direct_host(host):
    """Local names and IP literals never go through the AI proxy."""
    if host in {"localhost", "127.0.0.1", "::1"}:
        return True
    if ":" in host or "." not in host:
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def parse_domain_list(text):
    suffixes = []
    exact = []
    seen = set()
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip().lower()
        if not line:
            continue
        is_exact = line.startswith("=")
        domain = line[1:].strip() if is_exact else line
        if not _DOMAIN_RE.fullmatch(domain):
            raise ValueError(f"ai_domains.txt:{line_no}: invalid domain")
        if not is_exact and domain in FORBIDDEN_SUFFIXES:
            raise ValueError(f"ai_domains.txt:{line_no}: suffix is too broad")
        if domain in seen:
            continue
        seen.add(domain)
        if is_exact:
            exact.append(domain)
        else:
            suffixes.append(domain)
    if not suffixes and not exact:
        raise ValueError("ai_domains.txt is empty")
    return DomainList(suffixes, exact)


def load_domain_list(path):
    with open(path, "r", encoding="utf-8") as handle:
        return parse_domain_list(handle.read())


def resolve_domain_list_path(runtime_dir, resource_dir):
    """Prefer a sidecar next to the exe so the list can be updated without a rebuild."""
    sidecar = os.path.join(runtime_dir, "ai_domains.txt")
    if os.path.isfile(sidecar):
        return sidecar
    return os.path.join(resource_dir, "ai_domains.txt")


def build_pac(domains, proxy_host=LOCAL_PROXY_HOST, proxy_port=LOCAL_HTTP_PORT):
    if isinstance(proxy_port, bool) or not isinstance(proxy_port, int):
        raise ValueError("proxy port")
    if not 1 <= proxy_port <= 65535:
        raise ValueError("proxy port")
    try:
        ipaddress.IPv4Address(proxy_host)
    except ipaddress.AddressValueError as exc:
        raise ValueError("proxy host must be an IPv4 address") from exc
    proxy = f"PROXY {proxy_host}:{proxy_port}"
    script = (
        _PAC_TEMPLATE
        .replace("__EXACT__", json.dumps(list(domains.exact), ensure_ascii=True))
        .replace("__SUFFIXES__", json.dumps(list(domains.suffixes), ensure_ascii=True))
        .replace("__PROXY__", proxy)
    )
    if "dnsResolve" in script or "DIRECT" not in script or proxy not in script:
        raise ValueError("generated PAC is incomplete")
    return script
