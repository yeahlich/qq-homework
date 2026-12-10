#!/usr/bin/env python3
"""Read-only QQ homework authentication probe; Python standard library only."""

import argparse
import ast
import http.cookiejar
import json
import os
from pathlib import Path
import random
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request


APP = "715030901"
DAID = "73"
HOME = "https://qun.qq.com/"
LOGIN = "https://xui.ptlogin2.qq.com/cgi-bin/xlogin"
AUTH = "https://xui.ptlogin2.qq.com/ssl/"
STATE = Path(__file__).resolve().parents[1] / "outputs/qq-homework-http-verification/private"


def hash33(value, seed=0):
    for char in value:
        seed = (seed * 33 + ord(char)) & 0xFFFFFFFF
    return seed & 0x7FFFFFFF


def callback(text, name="ptuiCB"):
    match = re.fullmatch(re.escape(name) + r"\((.*)\);?\s*", text.strip(), re.S)
    if not match:
        raise ValueError("Unexpected authentication response")
    values = ast.literal_eval("(" + match[1] + ",)")
    if not isinstance(values, tuple) or not values or not all(isinstance(v, str) for v in values):
        raise ValueError("Unexpected authentication fields")
    return values


def trusted_url(url):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
            or not (parsed.hostname == "qq.com" or parsed.hostname.endswith(".qq.com"))):
        raise ValueError("Authentication left the expected HTTPS domain")
    return url


class QQRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, trusted_url(newurl))


class Session:
    def __init__(self, directory, filename="cookies.txt"):
        self.directory = directory
        self.path = directory / filename
        self.jar = http.cookiejar.MozillaCookieJar(str(self.path))
        if self.path.exists():
            self.jar.load(ignore_discard=True, ignore_expires=True)
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar), QQRedirect()
        )
        browser_meta = directory / "browser.json"
        agent = (json.loads(browser_meta.read_text())["user_agent"] if browser_meta.exists() else
                 "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36")
        self.opener.addheaders = [
            ("User-Agent", agent),
            ("Referer", HOME),
        ]

    def request(self, url, params=None, form=None):
        trusted_url(url)
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = None if form is None else urllib.parse.urlencode(form).encode()
        with self.opener.open(urllib.request.Request(url, data=data), timeout=20) as response:
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise ValueError("Unexpectedly large response")
        return body

    def cookie(self, name):
        return next((c.value for c in self.jar if c.name == name), "")

    def save(self, filename=None):
        destination = self.directory / filename if filename else self.path
        fd, temporary = tempfile.mkstemp(prefix=".cookies-", dir=self.directory)
        os.close(fd)
        try:
            self.jar.save(temporary, ignore_discard=True, ignore_expires=True)
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def start_login(directory):
    session = Session(directory, "pending-cookies.txt")
    session.jar.clear()
    page = session.request(LOGIN, {
        "pt_disable_pwd": "1", "appid": APP, "daid": DAID,
        "pt_no_auth": "1", "s_url": HOME,
    }).decode("utf-8", "replace")
    version = re.search(r'ptui_version:encodeURIComponent\("(\d+)"\)', page)
    if not version:
        raise ValueError("Login page version missing")
    image = session.request(AUTH + "ptqrshow", {
        "appid": APP, "e": "2", "l": "M", "s": "8", "d": "72", "v": "4",
        "t": str(random.random()), "daid": DAID, "pt_3rd_aid": "0", "u1": HOME,
    })
    if not image.startswith(b"\x89PNG\r\n\x1a\n") or not session.cookie("qrsig"):
        raise ValueError("QR image or session missing")
    (directory / "login-qr.png").write_bytes(image)
    (directory / "login.json").write_text(json.dumps({
        "version": version[1], "started": int(time.time() * 1000),
    }))
    session.save()
    return {"stage": "qr_ready", "image": str(directory / "login-qr.png"),
            "browser_used": False, "password_used": False}


def poll_login(directory):
    session = Session(directory, "pending-cookies.txt")
    meta = json.loads((directory / "login.json").read_text())
    if not session.cookie("qrsig"):
        raise ValueError("Pending login session missing")
    values = callback(session.request("https://ssl.ptlogin2.qq.com/ptqrlogin", {
        "u1": HOME, "ptqrtoken": str(hash33(session.cookie("qrsig"))),
        "ptredirect": "0", "h": "1", "t": "1", "g": "1", "from_ui": "1",
        "ptlang": "2052", "action": "0-0-" + str(int(time.time() * 1000)),
        "js_ver": meta["version"], "js_type": "1", "login_sig": session.cookie("pt_login_sig"),
        "pt_uistyle": "40", "aid": APP, "daid": DAID, "pt_3rd_aid": "0",
    }).decode("utf-8", "replace"))
    code = values[0]
    if code == "0":
        session.request(trusted_url(values[2]))
        session.save("cookies.txt")
    session.save()
    return {"stage": {"0": "login_callback_success", "65": "qr_expired", "66": "waiting_scan",
                      "67": "waiting_phone_confirmation"}.get(code, "authentication_stopped"),
            "code": code, "group_credential_present": bool(session.cookie("p_skey"))}

