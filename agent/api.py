"""Minimal HTTP client for the Space Race API (standard library only).

Adapted from `ground.py` by Anudeep Gumpula (branch `anudeep/recorder`): same
bearer-token calls, plus a hard refusal of the metered snapshot endpoints.
"""
import gzip
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

try:  # use the operating system's trust store (works behind TLS-inspecting networks)
    import truststore
    SSL_CONTEXT = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # fall back to Python's default CA handling
    SSL_CONTEXT = ssl.create_default_context()

FORBIDDEN_PREFIXES = ("/v1/company/telemetry", "/v1/company/state")


class ApiError(RuntimeError):
    def __init__(self, status, path, body):
        super().__init__(f"{status} {path}: {body[:400]}")
        self.status = status
        self.path = path
        self.body = body


class SpaceRaceApi:
    def __init__(self, base_url=None, token=None, timeout=15):
        self.base_url = (base_url or os.environ.get("SPACERACE_API_URL", "")).rstrip("/")
        self.token = token or os.environ.get("SPACERACE_API_TOKEN", "")
        self.timeout = timeout

    def request(self, method, path, params=None, body=None, auth=True, timeout=None):
        if any(path.startswith(p) for p in FORBIDDEN_PREFIXES):
            raise PermissionError(f"{path} is a metered snapshot endpoint; this agent never calls it")
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Accept": "application/json", "Accept-Encoding": "gzip", "User-Agent": "fable-agent/1.0"}
        if auth:
            headers["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout, context=SSL_CONTEXT) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            if e.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            raise ApiError(e.code, path, raw.decode("utf-8", "replace")) from None

    def get(self, path, params=None, auth=True):
        return self.request("GET", path, params=params, auth=auth)

    def post(self, path, body, timeout=None):
        return self.request("POST", path, body=body, timeout=timeout)
