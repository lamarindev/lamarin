"""CAPTCHA handling, opt in.

Default is `none`, which keeps the old behaviour: the agent stops and tells you.
With `captcha.solver = "2captcha"` or `"capsolver"` and an API key in the named
environment variable, a reCAPTCHA / hCaptcha challenge is handed to that service
and the returned token is put in the form's response field. Image captchas on a
login page are read with local tesseract when it is installed.

Nothing is guessed. A missing key, an unsupported widget or a rejected token
returns False so the agent still stops instead of clicking submit.
"""

from __future__ import annotations

import base64
import re
import time

from .config import Config, secret

WIDGETS = (
    (
        "recaptcha",
        r'data-sitekey="([^"]+)"[^>]*class="[^"]*g-recaptcha|g-recaptcha[^>]*data-sitekey="([^"]+)"',
    ),
    (
        "hcaptcha",
        r'data-sitekey="([^"]+)"[^>]*class="[^"]*h-captcha|h-captcha[^>]*data-sitekey="([^"]+)"',
    ),
)

TOKEN_FIELD = {
    "recaptcha": "g-recaptcha-response",
    "hcaptcha": "h-captcha-response",
}

SUBMIT_URL = {
    "2captcha": "https://2captcha.com/in.php",
    "capsolver": "https://api.capsolver.com/createTask",
}
RESULT_URL = {
    "2captcha": "https://2captcha.com/res.php",
    "capsolver": "https://api.capsolver.com/getTaskResult",
}


def site_key(html: str) -> tuple[str, str]:
    for kind, pattern in WIDGETS:
        match = re.search(pattern, html or "", re.S)
        if match:
            return kind, match.group(1) or match.group(2)
    if "cf-turnstile" in (html or ""):
        return "turnstile", ""
    return "", ""


def _post(client, url: str, data: dict) -> dict:
    response = client.post(url, data=data)
    response.raise_for_status()
    return response.json()


def request_token(cfg: Config, kind: str, key: str, page_url: str, timeout: float = 120.0) -> str:
    """Ask the configured service for a token. Empty string when not configured."""
    solver = (cfg.captcha.solver or "none").lower()
    api_key = secret(cfg.captcha.api_key_env)
    if solver not in SUBMIT_URL or not api_key or not key:
        return ""
    import httpx

    poll = max(2.0, float(cfg.captcha.poll_seconds or 8.0))
    deadline = time.monotonic() + timeout
    with httpx.Client(timeout=30.0) as client:
        if solver == "2captcha":
            method = "userrecaptcha" if kind == "recaptcha" else "hcaptcha"
            payload = {
                "key": api_key,
                "method": method,
                "googlekey" if kind == "recaptcha" else "sitekey": key,
                "pageurl": page_url,
                "json": 1,
            }
            answer = _post(client, SUBMIT_URL[solver], payload)
            if answer.get("status") != 1:
                return ""
            task_id = str(answer.get("request") or "")
            while time.monotonic() < deadline and task_id:
                time.sleep(poll)
                result = client.get(
                    RESULT_URL[solver],
                    params={"key": api_key, "action": "get", "id": task_id, "json": 1},
                ).json()
                if result.get("status") == 1:
                    return str(result.get("request") or "")
                if result.get("request") != "CAPCHA_NOT_READY":
                    return ""
            return ""
        task_type = "ReCaptchaV2TaskProxyLess" if kind == "recaptcha" else "HCaptchaTaskProxyLess"
        task = {
            "type": task_type,
            "websiteURL": page_url,
            ("websiteKey" if kind == "recaptcha" else "websiteKey"): key,
        }
        created = _post(client, SUBMIT_URL[solver], {"clientKey": api_key, "task": task})
        task_id = str(created.get("taskId") or "")
        while time.monotonic() < deadline and task_id:
            time.sleep(poll)
            result = _post(client, RESULT_URL[solver], {"clientKey": api_key, "taskId": task_id})
            if result.get("status") == "ready":
                return str((result.get("solution") or {}).get("gRecaptchaResponse") or "")
            if result.get("status") == "failed":
                return ""
        return ""


def inject(page, kind: str, token: str) -> bool:
    field = TOKEN_FIELD.get(kind)
    if not field or not token:
        return False
    script = """
    ([name, token]) => {
      let input = document.querySelector(`textarea[name="${name}"], input[name="${name}"]`);
      if (!input) {
        input = document.createElement('textarea');
        input.name = name;
        input.style.display = 'none';
        document.body.appendChild(input);
      }
      input.value = token;
      input.dispatchEvent(new Event('input', {bubbles: true}));
      input.dispatchEvent(new Event('change', {bubbles: true}));
      return true;
    }
    """
    return bool(page.evaluate(script, [field, token]))


def solve_page(cfg: Config, page, note=None) -> bool:
    """Solve what is on the page. False means the agent must stop."""
    if (cfg.captcha.solver or "none").lower() == "none":
        return False
    try:
        html = page.content()
        url = page.url or ""
    except Exception:  # noqa: BLE001 - page may be gone
        return False
    kind, key = site_key(html)
    if not kind:
        return False
    token = request_token(cfg, kind, key, url)
    if not token:
        if note:
            note(f"captcha: {kind} found, solver returned no token")
        return False
    ok = inject(page, kind, token)
    if ok and note:
        note(f"captcha: {kind} token injected")
    return ok


def read_image(path: str) -> str:
    """Small login captcha image through tesseract. Empty when unavailable."""
    import shutil
    import subprocess

    binary = shutil.which("tesseract")
    if not binary:
        return ""
    try:
        result = subprocess.run(
            [binary, path, "stdout", "--psm", "7"], capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = re.sub(r"[^A-Za-z0-9]", "", result.stdout or "")
    return text if 3 <= len(text) <= 12 else ""


# 2captcha image captcha uses the same submit endpoint with method=base64
def solve_image(cfg: Config, path: str) -> str:
    solver = (cfg.captcha.solver or "none").lower()
    if solver != "2captcha":
        return read_image(path)
    api_key = secret(cfg.captcha.api_key_env)
    if not api_key:
        return read_image(path)
    import httpx

    from .config import secret as _secret

    del _secret
    try:
        encoded = base64.b64encode(open(path, "rb").read()).decode()
        with httpx.Client(timeout=30.0) as client:
            answer = client.post(
                SUBMIT_URL["2captcha"],
                data={
                    "key": api_key,
                    "method": "base64",
                    "body": encoded,
                    "json": 1,
                },
            ).json()
            task_id = str(answer.get("request") or "")
            if answer.get("status") != 1 or not task_id:
                return read_image(path)
            for _ in range(10):
                time.sleep(max(2.0, cfg.captcha.poll_seconds))
                result = client.get(
                    RESULT_URL["2captcha"],
                    params={"key": api_key, "action": "get", "id": task_id, "json": 1},
                ).json()
                if result.get("status") == 1:
                    return str(result.get("request") or "")
                if result.get("request") != "CAPCHA_NOT_READY":
                    break
    except Exception:  # noqa: BLE001 - fall back to local OCR
        pass
    return read_image(path)
