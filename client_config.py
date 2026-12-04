"""Hysteria 2 client config for the local core.

The official Hysteria 2 client does not implement ACL. Upstream has said it
will not add client-side routing, and an unknown ``acl`` field can stop the
core from starting. AI-only routing is done by the Windows PAC instead.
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
