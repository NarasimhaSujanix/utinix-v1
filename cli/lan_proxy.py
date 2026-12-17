"""Dev-only HTTPS proxy so people on the office LAN reach the web apps, the API and sign-in.

    cli/utinix lan up       start utinix-lan-proxy (Caddy) on the Spark's LAN address
    cli/utinix lan down     stop and remove it
    cli/utinix lan status   is it up; the URLs to share

Why HTTPS: Keystone's cookies are `Secure` (`__Host-` prefix) and so are Keycloak's. A browser
drops them on plain http to a LAN address, so sign-in would fail. Caddy's own local CA signs a
certificate for the Spark's IP. Each person installs that CA once (served at the CA URL below)
or accepts the browser warning; service workers (the admin console's mocks) need the CA.

What is exposed: the chat and admin UIs, the API and Keycloak. Not exposed: the databases, the
model servers and the ops console (it can start and stop services and has no sign-in).
Each UI's origin also carries the API's `/api`, `/auth` (and, for admin, `/admin/v1`) paths, so
the session cookie and sign-in callback stay on the page's own origin.
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import ssl
import subprocess
import sys
import time
from pathlib import Path

CONTAINER = "utinix-lan-proxy"
IMAGE = "caddy:2-alpine"
HOME = Path(
    os.environ.get("UTINIX_LAN_PROXY_HOME", str(Path.home() / ".local/share/utinix/lan-proxy"))
)
CA_NAME = "utinix-dev-ca.crt"

API_PORT, KEYCLOAK_PORT, CHAT_PORT, ADMIN_PORT, CA_PORT = 8443, 18443, 5443, 5444, 18889


def lan_host() -> str:
    """The Spark's LAN address: UTINIX_LAN_HOST, or the source address of the default route."""
    configured = os.environ.get("UTINIX_LAN_HOST")
    if configured:
        return configured
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("10.255.255.255", 1))  # UDP connect sends nothing; it only picks a route
        return str(probe.getsockname()[0])


HOST = lan_host()
API_URL = f"https://{HOST}:{API_PORT}"
KEYCLOAK_URL = f"https://{HOST}:{KEYCLOAK_PORT}"
CHAT_URL = f"https://{HOST}:{CHAT_PORT}"
ADMIN_URL = f"https://{HOST}:{ADMIN_PORT}"
CA_URL = f"http://{HOST}:{CA_PORT}/{CA_NAME}"
# Every origin the API answers sign-ins on through this proxy (Keycloak must allow each).
CALLBACKS = tuple(f"{origin}/auth/callback" for origin in (API_URL, CHAT_URL, ADMIN_URL))


def ca_file() -> Path:
    """Caddy's local root certificate (public; its key stays in the data folder, mode 600)."""
    return HOME / "data/caddy/pki/authorities/local/root.crt"


def ssl_context() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=str(ca_file()))


def caddyfile() -> str:
    def ui(port: int, upstream: int, api_paths: str) -> str:
        return f"""
https://{HOST}:{port} {{
\ttls internal
\t@api path {api_paths}
\thandle @api {{
\t\treverse_proxy 127.0.0.1:8000
\t}}
\thandle {{
\t\treverse_proxy 127.0.0.1:{upstream} {{
\t\t\theader_up Host 127.0.0.1:{upstream}
\t\t}}
\t}}
}}
"""

    return f"""{{
\tadmin off
\tauto_https disable_redirects
\tskip_install_trust
\tdefault_sni {HOST}
\tdefault_bind {HOST}
\tservers {{
\t\t# Keep X-Forwarded-Host from a developer's own Vite proxy on the LAN, so sign-in returns
\t\t# to their localhost (Keystone only picks among its configured callbacks).
\t\ttrusted_proxies static private_ranges
\t}}
}}

https://{HOST}:{API_PORT} {{
\ttls internal
\treverse_proxy 127.0.0.1:8000
}}

https://{HOST}:{KEYCLOAK_PORT} {{
\ttls internal
\treverse_proxy 127.0.0.1:18080
}}
{ui(CHAT_PORT, 5173, "/api/* /auth/*")}{ui(ADMIN_PORT, 5174, "/admin/v1/* /api/* /auth/*")}
http://{HOST}:{CA_PORT} {{
\troot * /srv/public
\tfile_server
}}
"""


def _docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], check=check, capture_output=True, text=True)  # noqa: S603, S607 - fixed argv


def is_up() -> bool:
    try:
        context = ssl_context()
        with (
            socket.create_connection((HOST, API_PORT), timeout=3) as raw,
            context.wrap_socket(raw, server_hostname=HOST),
        ):
            return True
    except (OSError, ssl.SSLError):
        return False


def cmd_up() -> None:
    (HOME / "data").mkdir(parents=True, exist_ok=True, mode=0o700)
    (HOME / "config").mkdir(parents=True, exist_ok=True, mode=0o700)
    (HOME / "public").mkdir(parents=True, exist_ok=True, mode=0o755)
    config = HOME / "Caddyfile"
    changed = not config.exists() or config.read_text() != caddyfile()
    config.write_text(caddyfile())
    running = _docker("inspect", "-f", "{{.State.Running}}", CONTAINER, check=False)
    if running.returncode == 0 and (changed or running.stdout.strip() != "true"):
        _docker("rm", "-f", CONTAINER)
        running = _docker("inspect", CONTAINER, check=False)
    if running.returncode != 0:
        _docker(
            "run", "-d", "--name", CONTAINER, "--restart", "unless-stopped", "--network", "host",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", f"{config}:/etc/caddy/Caddyfile:ro",
            "-v", f"{HOME / 'data'}:/data", "-v", f"{HOME / 'config'}:/config",
            "-v", f"{HOME / 'public'}:/srv/public:ro",
            IMAGE,
        )  # fmt: skip
    for _ in range(60):
        if ca_file().exists() and is_up():
            break
        time.sleep(0.5)
    else:
        sys.exit(f"{CONTAINER} did not come up; see `docker logs {CONTAINER}`")
    shutil.copyfile(ca_file(), HOME / "public" / CA_NAME)
    cmd_status()


def cmd_down() -> None:
    _docker("rm", "-f", CONTAINER, check=False)
    sys.stdout.write(f"{CONTAINER} removed\n")


def cmd_status() -> None:
    state = "up" if is_up() else "down"
    sys.stdout.write(
        f"lan proxy {state} on {HOST}\n"
        f"  chat UI     {CHAT_URL}\n"
        f"  admin UI    {ADMIN_URL}\n"
        f"  API         {API_URL}\n"
        f"  sign-in     {KEYCLOAK_URL}  (Keycloak)\n"
        f"  CA to trust {CA_URL}\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Dev-only HTTPS proxy for the office LAN")
    parser.add_argument("cmd", choices=("up", "down", "status"))
    {"up": cmd_up, "down": cmd_down, "status": cmd_status}[parser.parse_args().cmd]()


if __name__ == "__main__":
    main()
