import json
import os
import shutil
import subprocess
import tempfile
import unittest

from routing import build_pac, load_domain_list, parse_domain_list, resolve_domain_list_path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAINS = load_domain_list(os.path.join(ROOT, "ai_domains.txt"))

PROXY_CASES = [
    "chatgpt.com",
    "chat.openai.com",
    "openai.com",
    "api.openai.com",
    "cdn.oaistatic.com",
    "files.oaiusercontent.com",
    "claude.ai",
    "www.anthropic.com",
    "www.perplexity.ai",
    "midjourney.com",
    "suno.com",
    "grok.com",
    "api.x.ai",
    "grok.x.com",
]

DIRECT_CASES = [
    "google.com",
    "www.google.com",
    "gemini.google.com",
    "github.com",
    "www.github.com",
    "baidu.com",
    "qq.com",
    "taobao.com",
    "jd.com",
    "bilibili.com",
    "example.com",
    "notopenai.com",
    "openai.com.evil.example",
    "evilchatgpt.com",
    "x.com",
    "twitter.com",
    "localhost",
    "127.0.0.1",
    "::1",
    "8.8.8.8",
    "",
]


class DomainListTests(unittest.TestCase):
    def test_advertised_ai_sites_use_the_proxy(self):
        for host in PROXY_CASES:
            self.assertTrue(DOMAINS.uses_proxy(host), host)

    def test_other_sites_stay_direct(self):
        for host in DIRECT_CASES:
            self.assertFalse(DOMAINS.uses_proxy(host), host)

    def test_suffix_does_not_match_a_longer_label(self):
        domains = parse_domain_list("openai.com\n")
        self.assertFalse(domains.uses_proxy("notopenai.com"))
        self.assertFalse(domains.uses_proxy("openai.com.evil.example"))
        self.assertTrue(domains.uses_proxy("openai.com"))
        self.assertTrue(domains.uses_proxy("a.b.openai.com"))

    def test_exact_host_does_not_include_the_parent_site(self):
        domains = parse_domain_list("=grok.x.com\n")
        self.assertTrue(domains.uses_proxy("grok.x.com"))
        self.assertFalse(domains.uses_proxy("x.com"))
        self.assertFalse(domains.uses_proxy("www.x.com"))
        self.assertFalse(domains.uses_proxy("other.grok.x.com"))

    def test_broad_suffix_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_domain_list("google.com\n")
        with self.assertRaises(ValueError):
            parse_domain_list("x.com\n")

    def test_empty_list_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_domain_list("# only a comment\n\n")

    def test_sidecar_overrides_the_bundled_list(self):
        with tempfile.TemporaryDirectory() as runtime, tempfile.TemporaryDirectory() as bundled:
            runtime_list = os.path.join(runtime, "ai_domains.txt")
            bundled_list = os.path.join(bundled, "ai_domains.txt")
            with open(bundled_list, "w", encoding="utf-8") as handle:
                handle.write("example.org\n")
            with open(runtime_list, "w", encoding="utf-8") as handle:
                handle.write("example.net\n")
            self.assertEqual(resolve_domain_list_path(runtime, bundled), runtime_list)
            os.remove(runtime_list)
            self.assertEqual(resolve_domain_list_path(runtime, bundled), bundled_list)

    def test_pac_sends_only_ai_hosts_to_the_local_proxy(self):
        script = build_pac(DOMAINS)
        self.assertNotIn("dnsResolve", script)
        self.assertTrue(script.isascii())
        self.assertIn('return "DIRECT";', script)
        self.assertIn("PROXY 127.0.0.1:10809", script)
        node = shutil.which("node")
        if node is None:
            self.skipTest("node is not installed")
        hosts = PROXY_CASES + DIRECT_CASES
        with tempfile.TemporaryDirectory() as directory:
            pac_path = os.path.join(directory, "proxy.pac")
            with open(pac_path, "w", encoding="ascii") as handle:
                handle.write(script)
            program = (
                "const fs = require('fs');"
                "const pac = fs.readFileSync(process.argv[1], 'utf8');"
                "const hosts = JSON.parse(process.argv[2]);"
                "const find = new Function(pac + '\\nreturn FindProxyForURL;')();"
                "const out = hosts.map((host) => [host, find('https://' + host + '/', host)]);"
                "process.stdout.write(JSON.stringify(out));"
            )
            completed = subprocess.run(
                [node, "-e", program, pac_path, json.dumps(hosts)],
                check=True,
                capture_output=True,
                text=True,
            )
        results = dict(json.loads(completed.stdout))
        for host in PROXY_CASES:
            self.assertEqual(results[host], "PROXY 127.0.0.1:10809", host)
        for host in DIRECT_CASES:
            self.assertEqual(results[host], "DIRECT", host)

    def test_pac_rejects_a_non_ip_proxy_host(self):
        with self.assertRaises(ValueError):
            build_pac(DOMAINS, "proxy.example", 10809)


class PackageTests(unittest.TestCase):
    def test_spec_bundles_the_domain_list(self):
        with open(os.path.join(ROOT, "XWarp.spec"), encoding="utf-8") as handle:
            spec = handle.read()
        self.assertIn("ai_domains.txt", spec)


if __name__ == "__main__":
    unittest.main()
