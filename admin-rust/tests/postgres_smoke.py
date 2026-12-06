"""Exercise the installed admin and runner protocol on the disposable CI PostgreSQL service."""

import base64
import http.cookiejar
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

APP = Path(__file__).resolve().parents[1]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self, origin):
        self.origin = origin
        self.cookies = http.cookiejar.CookieJar()
        self.client = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, path, *, status=200, data=None, headers=None):
        headers = dict(headers or {})
        if data is not None:
            data = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
            headers["Origin"] = self.origin
            headers["Sec-Fetch-Site"] = "same-origin"
            for cookie in self.cookies:
                if cookie.name == "XSRF-TOKEN":
                    headers["X-XSRF-TOKEN"] = urllib.parse.unquote(cookie.value)
        request = urllib.request.Request(self.origin + path, data=data, headers=headers)
        try:
            response = self.client.open(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            if response.status != status:
                raise RuntimeError(f"{request.get_method()} {path}: expected HTTP {status}, received {response.status}")
            return response.read()


@contextmanager
def serve(binary, directory, env):
    with (directory / "server.log").open("a") as log:
        process = subprocess.Popen([binary], cwd=directory, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError(f"Web server exited with status {process.returncode}")
                try:
                    with urllib.request.urlopen(env["APP_URL"] + "/up", timeout=1) as response:
                        if response.status == 200:
                            break
                except urllib.error.URLError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("The readiness endpoint did not become available")
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def main():
    dsn = os.environ["DATABASE_URL"]
    pg = urllib.parse.urlsplit(dsn)
    if pg.hostname not in {"127.0.0.1", "localhost", "::1"} or pg.path != "/simulhausen_test":
        raise RuntimeError("Point DATABASE_URL at the disposable loopback simulhausen_test database")
    target = Path(os.environ.get("CARGO_TARGET_DIR", APP / "target")).resolve()
    binary = target / "debug/simulhausen-admin"
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp)
        for name in ("public", "resources"):
            (directory / name).symlink_to(APP / name, target_is_directory=True)
        with socket.socket() as port:
            port.bind(("127.0.0.1", 0))
            port_number = port.getsockname()[1]
        browser = Browser(f"http://127.0.0.1:{port_number}")
        api = Browser(browser.origin)
        project = "smoke-" + uuid4().hex[:12]
        email, password = project + "@example.test", secrets.token_urlsafe(24)
        env = {
            "APP_BASE_PATH": str(directory),
            "APP_ENV": "testing",
            "OTEL_SDK_DISABLED": "true",
            "APP_KEY": "base64:" + base64.b64encode(secrets.token_bytes(32)).decode(),
            "APP_URL": browser.origin,
            "DATABASE_URL": dsn,
            "DB_CONNECTION": "pgsql",
            "SESSION_DRIVER": "database",
            "CACHE_STORE": "database",
            "SERVER_HOST": "127.0.0.1",
            "SERVER_PORT": str(port_number),
            "BCRYPT_ROUNDS": "4",
            "ADMIN_PROJECT_SLUG": project,
            "ADMIN_EMAIL": email,
            "ADMIN_PASSWORD": password,
        }
        subprocess.run([binary, "initialize"], cwd=directory, env=env, check=True, timeout=60)
        with serve(binary, directory, env):
            login = browser.request("/login").decode()
            page = re.search(r'<script data-page="app" type="application/json">(.*?)</script>', login, re.S)
            assert page and json.loads(page[1])["component"] == "Auth/Login"
            inertia = {"X-Inertia": "true", "X-Inertia-Version": json.loads(page[1]).get("version") or ""}
            browser.request("/login", data={"email": email, "password": password}, status=303)
            base = f"/projects/{project}/settings"
            browser.request(
                base + "/environments", data={"name": "CI", "slug": "ci", "authors_can_run": False}, status=303
            )
            issued = browser.request(base + "/runners", data={"name": "CI runner", "environment": "ci"}, status=201)
            runner = {"Authorization": "Bearer " + json.loads(issued)["runnerToken"]}
            api.request("/api/runner/heartbeat", data={}, status=401)
            api.request("/api/runner/heartbeat", data={}, headers=runner, status=204)
        with serve(binary, directory, env):
            directory_page = json.loads(browser.request("/projects", headers=inertia))
            assert directory_page["component"] == "Projects/Index"
            assert any(row["slug"] == project for row in directory_page["props"]["projects"])
            api.request("/api/runner/claim", headers=runner, data={"request_id": str(uuid4())}, status=204)
    print("PostgreSQL: bootstrap, session login, runner registration, authenticated claim and server restart passed.")


if __name__ == "__main__":
    main()
