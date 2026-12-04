"""Hysteria 2 client config for the local core.

The official Hysteria 2 client does not implement ACL, and its TUN can only
include or exclude IP ranges. This file is only the tunnel. Domain split is
done by the separate TUN frontend, which sends allowlisted names to the
SOCKS port below and leaves every other flow on the physical NIC.
"""


def build_hysteria_client_config(node, http_port, socks_port):
    insecure = str(node["insecure"]).lower()
    obfs = node["obfs"]
    return f"""server: {node['server']}:{node['port']}
auth: {node['auth']}
tls:
  sni: {node['sni']}
  insecure: {insecure}
obfs:
  type: {obfs}
  {obfs}:
    password: {node['obfs_password']}
http:
  listen: 127.0.0.1:{http_port}
socks5:
  listen: 127.0.0.1:{socks_port}
bandwidth:
  up: 50 mbps
  down: 200 mbps
"""
