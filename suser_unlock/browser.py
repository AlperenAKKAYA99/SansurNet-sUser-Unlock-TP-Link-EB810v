"""Router control session facade for TP-Link EB810v.

Uses the pure-Python HTTP/GDPR client (:class:`~suser_unlock.http_router.TpLinkHttpRouter`)
by default so no Edge, Chrome, Chromium, or Playwright installation is needed.
When ``settings.headless`` is ``False`` (``--show-browser``), lazily imports
Playwright as an optional debugging backend.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from .config import Settings
from .http_router import DmResult, LoginResult, TpLinkHttpRouter

if TYPE_CHECKING:
    from playwright.sync_api import Browser, BrowserContext, Page, Playwright


_DM_GET_JS = """
(args) => new Promise((resolve) => {
  const timer = setTimeout(() => resolve({ok: false, timeout: true}), 12000);
  try {
    $.dm.get({
      oid: args.oid,
      data: args.data || {},
      callback: {
        success: (data) => { clearTimeout(timer); resolve({ok: true, data: data}); },
        fail: (err) => { clearTimeout(timer); resolve({ok: false, error: String(err)}); },
      },
    });
  } catch (err) {
    clearTimeout(timer);
    resolve({ok: false, exception: String(err)});
  }
})
"""

_DM_SET_JS = """
(args) => new Promise((resolve) => {
  const timer = setTimeout(() => resolve({ok: false, timeout: true}), 15000);
  try {
    $.dm.set({
      oid: args.oid,
      data: args.data || {},
      callback: {
        success: (data) => { clearTimeout(timer); resolve({ok: true, data: data}); },
        fail: (err) => { clearTimeout(timer); resolve({ok: false, error: String(err)}); },
      },
    });
  } catch (err) {
    clearTimeout(timer);
    resolve({ok: false, exception: String(err)});
  }
})
"""

_USER_TYPE_JS = """
() => (typeof $.userType !== 'undefined') ? $.userType : null
"""

_PAGE_STATUS_JS = """
async (names) => {
  const out = {};
  for (const name of names) {
    try {
      const response = await fetch('/main/' + name, {headers: {'X-Requested-With': 'XMLHttpRequest'}});
      out[name] = response.status;
    } catch (err) {
      out[name] = String(err);
    }
  }
  return out;
}
"""

_LOGOUT_JS = """
() => { try { $.dm.cgi({oid: '/cgi/logout', ajax: {async: false}}); } catch (err) {} }
"""


class RouterWeb:
    """Router session manager using pure-Python HTTP/GDPR by default.

    Falls back to Playwright only when ``settings.headless`` is ``False``.
    """

    def __init__(self, settings: Settings, logger: logging.Logger) -> None:
        self.settings = settings
        self.logger = logger
        self._http: TpLinkHttpRouter | None = (
            TpLinkHttpRouter(settings, logger) if settings.headless else None
        )
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._contexts: list[BrowserContext] = []

    # ------------------------------------------------------------------ lifecycle
    def __enter__(self) -> RouterWeb:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        if self._http is not None:
            self._http.start()
            return

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Görünür tarayıcı (--show-browser) için opsiyonel 'playwright' paketi gerekir: "
                "pip install playwright"
            ) from exc

        self._pw = sync_playwright().start()
        launch_args = ["--ignore-certificate-errors"]
        try:
            self._browser = self._pw.chromium.launch(
                channel=self.settings.browser_channel,
                headless=self.settings.headless,
                args=launch_args,
            )
        except Exception as exc:
            self.logger.warning(
                "browser channel %r unavailable (%s); falling back to bundled Chromium",
                self.settings.browser_channel,
                exc,
            )
            try:
                self._browser = self._pw.chromium.launch(
                    headless=self.settings.headless,
                    args=launch_args,
                )
            except Exception:
                try:
                    self._pw.stop()
                finally:
                    self._pw = None
                raise

    def close(self) -> None:
        if self._http is not None:
            self._http.close()
            return
        for context in reversed(self._contexts):
            try:
                context.close()
            except Exception:
                pass
        self._contexts.clear()
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    def new_session(self) -> Any:
        if self._http is not None:
            return self._http.new_session()
        if self._browser is None:
            raise RuntimeError("RouterWeb.start() must be called first")
        context = self._browser.new_context(
            ignore_https_errors=True,
            viewport={"width": 1440, "height": 900},
        )
        self._contexts.append(context)
        page = context.new_page()
        page.set_default_timeout(15000)
        return page

    # ------------------------------------------------------------------ login
    def _base_url(self) -> str:
        return f"https://{self.settings.router}/"

    def login(self, user: str, password: str, page: Any) -> LoginResult:
        """Log in and dismiss the firmware overlays.

        A failed login is attempted exactly once.  The EB810v locks the account
        for ten minutes after five failures, so callers must not loop here.
        """
        if self._http is not None:
            return self._http.login(user, password, page)

        try:
            page.goto(self._base_url(), wait_until="domcontentloaded", timeout=45000)
            page.wait_for_selector("#pc-login-user", timeout=20000)
        except Exception as exc:
            return LoginResult(False, message=f"login page did not load: {exc}")

        try:
            page.fill("#pc-login-user", user)
            page.fill("#pc-login-password", password)
            page.click("#pc-login-btn")
        except Exception as exc:
            return LoginResult(False, message=f"could not submit login form: {exc}")

        deadline = time.time() + self.settings.login_timeout
        while time.time() < deadline:
            page.wait_for_timeout(1000)
            try:
                if page.locator("#confirm-yes").is_visible():
                    # "This account is logged in elsewhere" -> force login.
                    page.click("#confirm-yes")
                    page.wait_for_timeout(2000)
                    continue

                if page.locator("#t_skip").is_visible():
                    # Default-password warning overlay.
                    page.click("#t_skip")
                    page.wait_for_timeout(500)
                    if page.locator("button.btn-msg-ok").is_visible():
                        page.click("button.btn-msg-ok")
                        page.wait_for_timeout(1500)
                    continue

                advanced = page.locator("#advanced")
                if advanced.count() > 0 and advanced.is_visible():
                    return LoginResult(True, self.user_type(page), "ok")
            except Exception:
                # Navigation can invalidate a locator for a moment; retry.
                continue

        message = "login did not complete"
        try:
            for selector in ("#pc-login-tip", ".msg-error", "#login-error"):
                locator = page.locator(selector)
                if locator.count() > 0 and locator.is_visible():
                    text = locator.inner_text().strip()
                    if text:
                        message = text
                        break
            else:
                message = page.inner_text("body")[:300].replace("\n", " ").strip() or message
        except Exception:
            pass
        return LoginResult(False, message=message)

    def user_type(self, page: Any) -> str | None:
        if self._http is not None:
            return self._http.user_type(page)
        try:
            return page.evaluate(_USER_TYPE_JS)
        except Exception:
            return None

    def logout(self, page: Any) -> None:
        if self._http is not None:
            self._http.logout(page)
            return
        try:
            page.evaluate(_LOGOUT_JS)
            page.wait_for_timeout(500)
        except Exception:
            pass

    # ------------------------------------------------------------------ dm API
    def dm_get(self, page: Any, oid: str, data: dict[str, Any] | None = None) -> DmResult:
        if self._http is not None:
            return self._http.dm_get(page, oid, data)
        try:
            raw = page.evaluate(_DM_GET_JS, {"oid": oid, "data": data or {}})
        except Exception as exc:
            return DmResult(False, error=str(exc))
        return DmResult.from_raw(raw)

    def dm_set(self, page: Any, oid: str, data: dict[str, Any]) -> DmResult:
        if self._http is not None:
            return self._http.dm_set(page, oid, data)
        try:
            raw = page.evaluate(_DM_SET_JS, {"oid": oid, "data": data})
        except Exception as exc:
            return DmResult(False, error=str(exc))
        return DmResult.from_raw(raw)

    def dm_op(self, page: Any, oid: str) -> DmResult:
        if self._http is not None:
            return self._http.dm_op(page, oid)
        try:
            raw = page.evaluate(
                """
                (oid) => new Promise((resolve) => {
                  const timer = setTimeout(() => resolve({ok: false, timeout: true}), 10000);
                  try {
                    $.dm.op({oid: oid, callback: {
                      success: (data) => { clearTimeout(timer); resolve({ok: true, data: data}); },
                      fail: (err) => { clearTimeout(timer); resolve({ok: false, error: String(err)}); },
                    }});
                  } catch (err) {
                    clearTimeout(timer);
                    resolve({ok: false, exception: String(err)});
                  }
                })
                """,
                oid,
            )
        except Exception as exc:
            return DmResult(False, error=str(exc))
        return DmResult.from_raw(raw)

    # ------------------------------------------------------------------ router data
    def user_cfg(self, page: Page) -> DmResult:
        return self.dm_get(page, "DEV2_USER_CFG")

    def ssh_cfg(self, page: Page) -> DmResult:
        return self.dm_get(page, "DEV2_SSH_CFG")

    def set_ssh_cfg(self, page: Page, enabled: bool, port: int = 22) -> DmResult:
        return self.dm_set(
            page,
            "DEV2_SSH_CFG",
            {
                "localEnabled": "1" if enabled else "0",
                "localPort": str(port),
            },
        )

    def telnet_cfg(self, page: Page) -> DmResult:
        return self.dm_get(page, "DEV2_TELNET_CFG")

    def set_telnet_cfg(self, page: Page, enabled: bool, port: int = 2323) -> DmResult:
        return self.dm_set(
            page,
            "DEV2_TELNET_CFG",
            {
                "telnetLocalEnabled": "1" if enabled else "0",
                "telnetLocalPort": str(port),
            },
        )

    def management_server(self, page: Page) -> DmResult:
        return self.dm_get(
            page,
            "DEV2_MANAGEMENT_SERVER",
            {
                "URL": "",
                "periodicInformEnable": "",
                "periodicInformInterval": "",
                "X_TP_UrlSetByManual": "",
            },
        )

    def management_server_full(self, page: Page) -> DmResult:
        """Read all exposed fields from DEV2_MANAGEMENT_SERVER."""
        return self.dm_get(page, "DEV2_MANAGEMENT_SERVER")

    def set_management_server_data(self, page: Page, data: dict[str, Any]) -> DmResult:
        """Update specific DEV2_MANAGEMENT_SERVER fields."""
        return self.dm_set(page, "DEV2_MANAGEMENT_SERVER", data)

    def set_management_server(
        self,
        page: Page,
        url: str,
        interval: int,
        manual: bool = True,
        enabled: bool = True,
    ) -> DmResult:
        data: dict[str, Any] = {
            "URL": url,
            "periodicInformEnable": "1" if enabled else "0",
            "periodicInformInterval": str(interval),
        }
        if manual:
            data["X_TP_UrlSetByManual"] = "1"
        return self.dm_set(page, "DEV2_MANAGEMENT_SERVER", data)

    def restore_management(self, page: Page, previous: dict[str, Any]) -> bool:
        """Put the management server settings captured before the unlock back."""

        url = previous.get("URL")
        if not url:
            self.logger.warning("previous management server has no URL; nothing to restore")
            return False

        data: dict[str, Any] = {
            "URL": str(url),
            "periodicInformInterval": str(previous.get("periodicInformInterval") or "3600"),
        }
        if previous.get("periodicInformEnable") is not None:
            data["periodicInformEnable"] = str(previous["periodicInformEnable"])
        if previous.get("X_TP_UrlSetByManual") is not None:
            data["X_TP_UrlSetByManual"] = str(previous["X_TP_UrlSetByManual"])

        result = self.dm_set(page, "DEV2_MANAGEMENT_SERVER", data)
        if not result.ok:
            self.logger.warning("management server restore failed: %s", result.error)
            return False
        return True

    def page_statuses(self, page: Any, names: list[str]) -> dict[str, Any]:
        if self._http is not None:
            return self._http.page_statuses(page, names)
        try:
            return page.evaluate(_PAGE_STATUS_JS, names)
        except Exception as exc:
            return {"error": str(exc)}
