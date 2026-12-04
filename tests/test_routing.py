import ipaddress
import json
import os
import tempfile
import unittest

from client_config import build_hysteria_client_config
from routing import load_domain_list, parse_domain_list, resolve_domain_list_path
from tun_config import (
    DIRECT_ROUTE_EXCLUSIONS,
    FAKEIP_RANGE,
    build_singbox_config,
    decide_start,
    elevation_was_denied,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAINS = load_domain_list(os.path.join(ROOT, "ai_domains.txt"))

SERVER_SUFFIXES = {
    "openai.com",
    "chatgpt.com",
    "oaistatic.com",
    "oaiusercontent.com",
    "anthropic.com",
    "claude.ai",
    "meta.ai",
    "perplexity.ai",
    "deepseek.com",
    "groq.com",
    "midjourney.com",
    "suno.com",
    "suno.ai",
    "cohere.com",
    "mistral.ai",
    "x.ai",
    "grok.com",
    "huggingface.co",
    "cursor.com",
    "cursor.sh",
}


def _rules(config, outbound):
    return [rule for rule in config["route"]["rules"] if rule.get("outbound") == outbound]


class DomainListTests(unittest.TestCase):
    def test_list_matches_the_server_allowlist(self):
        self.assertEqual(set(DOMAINS.suffixes), SERVER_SUFFIXES)
        self.assertFalse(DOMAINS.uses_proxy("google.com"))
        self.assertFalse(DOMAINS.uses_proxy("github.com"))
        self.assertFalse(DOMAINS.uses_proxy("x.com"))
        self.assertTrue(DOMAINS.uses_proxy("chat.openai.com"))
        self.assertTrue(DOMAINS.uses_proxy("cursor.sh"))
        self.assertFalse(DOMAINS.uses_proxy("notopenai.com"))

    def test_broad_suffix_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_domain_list("google.com\n")
        with self.assertRaises(ValueError):
            parse_domain_list("x.com\n")

    def test_sidecar_overrides_the_bundled_list(self):
        with tempfile.TemporaryDirectory() as runtime, tempfile.TemporaryDirectory() as bundled:
            runtime_list = os.path.join(runtime, "ai_domains.txt")
            bundled_list = os.path.join(bundled, "ai_domains.txt")
            with open(bundled_list, "w", encoding="utf-8") as handle:
                handle.write("example.org\n")
            with open(runtime_list, "w", encoding="utf-8") as handle:
                handle.write("example.net\n")
            self.assertEqual(resolve_domain_list_path(runtime, bundled), runtime_list)


class TunConfigTests(unittest.TestCase):
    def test_only_allowlisted_names_use_the_tunnel(self):
        config = build_singbox_config(DOMAINS)
        encoded = json.dumps(config)
        self.assertEqual(config["route"]["final"], "direct")
        self.assertEqual(config["dns"]["final"], "local-dns")
        self.assertTrue(config["route"]["auto_detect_interface"])
        inbound = config["inbounds"][0]
        self.assertEqual(inbound["type"], "tun")
        self.assertTrue(inbound["auto_route"])
        self.assertEqual(inbound["dns_mode"], "hijack")
        socks = config["outbounds"][0]
        self.assertEqual(socks["type"], "socks")
        self.assertEqual(socks["server"], "127.0.0.1")
        self.assertEqual(socks["server_port"], 10808)
        ai_rules = _rules(config, "ai")
        self.assertEqual(ai_rules[0]["domain_suffix"], list(DOMAINS.suffixes))
        dns_ai = [rule for rule in config["dns"]["rules"] if rule.get("server") == "ai-dns"]
        self.assertEqual(dns_ai[0]["domain_suffix"], list(DOMAINS.suffixes))
        self.assertNotIn("geosite", encoded)
        self.assertNotIn("geoip", encoded)
        self.assertNotIn("tls_fragment", encoded)
        self.assertNotIn("tls_spoof", encoded)
        self.assertNotIn("http_proxy", encoded)
        self.assertNotIn("acl", encoded)
        for prefix in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"):
            self.assertIn(prefix, inbound["route_exclude_address"])
        fakeip = ipaddress.ip_network(FAKEIP_RANGE)
        for item in DIRECT_ROUTE_EXCLUSIONS:
            self.assertFalse(fakeip.subnet_of(ipaddress.ip_network(item)))
        private = [rule for rule in config["route"]["rules"] if rule.get("ip_is_private")]
        self.assertEqual(private[0]["outbound"], "direct")
        self.assertIn("xwarp-core.exe", config["route"]["rules"][0]["process_name"])

    def test_hysteria_config_has_no_tun_and_no_acl(self):
        text = build_hysteria_client_config({
            "server": "127.0.0.1",
            "port": 1,
            "auth": "example-auth",
            "sni": "example.com",
            "insecure": True,
            "obfs": "salamander",
            "obfs_password": "example-obfs",
        }, 10809, 10808)
        self.assertNotIn("\ntun:", text)
        self.assertNotIn("\nacl:", "\n" + text)
        self.assertIn("listen: 127.0.0.1:10808", text)
        self.assertNotIn("hy2://", text)
        self.assertNotIn("XWARP://", text)

    def test_connect_requires_windows_admin_and_never_selects_a_proxy(self):
        self.assertEqual(decide_start("win32", True), ("start", None))
        self.assertEqual(decide_start("win32", False), ("elevate", None))
        action, message = decide_start("linux", True)
        self.assertEqual(action, "error")
        self.assertIn("Windows", message)
        self.assertNotIn("10809", elevation_was_denied())
        self.assertIn("没有改系统代理", elevation_was_denied())

    def test_spec_bundles_the_domain_list(self):
        with open(os.path.join(ROOT, "XWarp.spec"), encoding="utf-8") as handle:
            spec = handle.read()
        self.assertIn("ai_domains.txt", spec)


if __name__ == "__main__":
    unittest.main()
