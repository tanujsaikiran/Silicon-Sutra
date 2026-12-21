"""Multi-platform browser upload helper for Instagram, YouTube, and Rumble.

Supports browser uploads without platform API keys:
- Playwright automation with Chrome and its persistent Studio profile.
- SafariDriver automation with the user's macOS Safari session.
- A manual Chrome handoff when Playwright is unavailable.
"""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import config

SUPPORTED_PLATFORMS = ("instagram", "youtube", "rumble")

PLATFORM_UPLOAD_URLS: dict[str, str] = {
    "instagram": "https://www.instagram.com/",
    "youtube": "https://studio.youtube.com/",
    "rumble": "https://rumble.com/upload.php",
}

PLATFORM_LABELS: dict[str, str] = {
    "instagram": "Instagram",
    "youtube": "YouTube",
    "rumble": "Rumble",
}

BROWSER_APP_NAMES: dict[str, str] = {
    "chrome": "Google Chrome",
    "safari": "Safari",
}


def is_playwright_available() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        return False


def is_safari_automation_available() -> bool:
    if platform.system() != "Darwin" or not shutil.which("safaridriver"):
        return False
    try:
        import selenium  # noqa: F401
        return True
    except ImportError:
        return False


def _is_browser_timeout(exc: Exception) -> bool:
    return exc.__class__.__name__ in {"TimeoutError", "TimeoutException"}


def available_browsers() -> list[dict[str, Any]]:
    browsers: list[dict[str, Any]] = []
    if platform.system() == "Darwin":
        if Path("/Applications/Google Chrome.app").exists():
            browsers.append({"id": "chrome", "label": "Google Chrome", "installed": True})
        if Path("/Applications/Safari.app").exists():
            browsers.append({"id": "safari", "label": "Safari", "installed": True})
    if not browsers:
        browsers.append({"id": "chrome", "label": "Google Chrome", "installed": True})
    return browsers


def normalize_platforms(platforms: list[str] | str | None, fallback: str = "instagram") -> list[str]:
    if isinstance(platforms, str):
        raw = [part.strip().lower() for part in platforms.split(",") if part.strip()]
    elif isinstance(platforms, list):
        raw = [str(part).strip().lower() for part in platforms if str(part).strip()]
    else:
        raw = []
    clean: list[str] = []
    for item in raw:
        if item in SUPPORTED_PLATFORMS and item not in clean:
            clean.append(item)
    if not clean:
        fb = (fallback or "instagram").strip().lower()
        clean = [fb if fb in SUPPORTED_PLATFORMS else "instagram"]
    return clean


def format_caption(description: str, hashtags: list[str]) -> str:
    body = (description or "").strip()
    tags_line = " ".join(tag for tag in hashtags if tag).strip()
    if body and tags_line:
        return f"{body}\n\n{tags_line}"
    return body or tags_line


def write_upload_pack(
    exports_dir: Path,
    *,
    platforms: list[str],
    title: str,
    description: str,
    hashtags: list[str],
    tags: list[str],
    video_path: Path,
    thumb_path: Path | None,
    privacy: str = "private",
) -> Path:
    caption = format_caption(description, hashtags)
    lines = [
        "=== SILICON SUTRA — MULTI-PLATFORM UPLOAD PACK ===",
        f"Platforms : {', '.join(PLATFORM_LABELS.get(p, p) for p in platforms)}",
        f"Privacy   : {privacy}",
        f"Video     : {video_path.name}",
        f"Thumbnail : {thumb_path.name if thumb_path and thumb_path.exists() else 'None'}",
        "",
        "--- TITLE ---",
        title,
        "",
        "--- DESCRIPTION / CAPTION ---",
        caption,
        "",
        "--- TAGS ---",
        ", ".join(tags),
        "",
        "--- UPLOAD LINKS ---",
    ]
    for plat in platforms:
        lines.append(f"{PLATFORM_LABELS.get(plat, plat)}: {PLATFORM_UPLOAD_URLS.get(plat, '')}")
    pack_path = exports_dir / "upload_pack.txt"
    pack_path.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    return pack_path


def _copy_to_clipboard(text: str) -> bool:
    if platform.system() != "Darwin" or not text:
        return False
    try:
        subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True, timeout=5)
        return True
    except Exception:
        return False


def _open_url_in_browser(url: str, browser: str) -> tuple[bool, str]:
    browser_key = (browser or "chrome").strip().lower()
    app_name = BROWSER_APP_NAMES.get(browser_key, "Google Chrome")
    if platform.system() == "Darwin":
        try:
            subprocess.run(["open", "-a", app_name, url], check=True, timeout=10)
            return True, f"Opened in {app_name}"
        except Exception as exc:
            return False, f"Could not open {app_name}: {exc}"
    try:
        import webbrowser
        webbrowser.open(url)
        return True, "Opened in default browser"
    except Exception as exc:
        return False, f"Could not open browser: {exc}"


def _reveal_folder(folder: Path, highlight: Path | None = None) -> bool:
    if platform.system() != "Darwin":
        return False
    try:
        if highlight and highlight.exists():
            subprocess.run(["open", "-R", str(highlight)], check=False, timeout=8)
        else:
            subprocess.run(["open", str(folder)], check=False, timeout=8)
        return True
    except Exception:
        return False


def _playwright_upload_single(
    context: Any,
    plat: str,
    *,
    video_path: Path,
    thumb_path: Path | None,
    title: str,
    caption: str,
    tags: list[str],
    browser_label: str = "Chrome",
    mode: str = "playwright",
) -> dict[str, Any]:
    url = PLATFORM_UPLOAD_URLS[plat]
    page = context.new_page()
    result = {
        "platform": plat,
        "label": PLATFORM_LABELS[plat],
        "mode": mode,
        "url": url,
    }

    def finish(status: str, message: str) -> dict[str, Any]:
        return {**result, "status": status, "message": message}

    def click_first(*locators: Any, timeout: int = 15000) -> bool:
        for locator in locators:
            if locator.count() and locator.first.is_visible():
                locator.first.click(timeout=timeout)
                return True
        return False

    try:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)

        login_url = re.compile(r"accounts\.google\.com|/login|signin|auth", re.IGNORECASE)
        login_buttons = page.get_by_role("button", name=re.compile(r"^(log in|sign in)$", re.IGNORECASE))
        login_links = page.get_by_role("link", name=re.compile(r"^(log in|sign in)$", re.IGNORECASE))
        login_required = bool(login_url.search(page.url)) or any(
            locator.count() and locator.first.is_visible()
            for locator in (login_buttons, login_links)
        )
        if login_required:
            try:
                page.wait_for_function(
                    "() => !/accounts\\.google\\.com|\\/login|signin|auth/i.test(location.href) "
                    "&& !Array.from(document.querySelectorAll('button, a')).some(el => "
                    "/^(log in|sign in)$/i.test((el.innerText || '').trim()))",
                    timeout=300000,
                )
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
            except Exception as exc:
                if not _is_browser_timeout(exc):
                    raise
                return finish(
                    "needs_login",
                    f"Sign in to {PLATFORM_LABELS[plat]} in the opened {browser_label} browser. The upload can be retried after sign-in.",
                )

        if plat == "youtube":
            create_button = page.get_by_role("button", name=re.compile(r"^create$", re.IGNORECASE))
            if create_button.count() and create_button.first.is_visible():
                create_button.first.click()
                upload_option = page.get_by_text("Upload videos", exact=True)
                upload_option.wait_for(state="visible", timeout=15000)
                upload_option.click()
            file_input = page.locator("input[type='file']").first
            file_input.wait_for(state="attached", timeout=30000)
            file_input.set_input_files(str(video_path))
            boxes = page.locator("#textbox[contenteditable='true']")
            boxes.nth(0).wait_for(state="visible", timeout=180000)
            if boxes.count() < 2:
                return finish("failed", "YouTube did not show both title and description fields.")
            boxes.nth(0).fill(title[:100])
            boxes.nth(1).fill(caption[:4900])

            if thumb_path and thumb_path.exists():
                thumb_inputs = page.locator("input[type='file'][accept*='image']")
                if thumb_inputs.count():
                    thumb_inputs.first.set_input_files(str(thumb_path))

            # This studio is a general-audience tech news channel.
            kids_option = page.get_by_text("No, it's not made for kids", exact=True)
            if kids_option.count() and kids_option.first.is_visible():
                kids_option.first.click()

            next_button = page.locator("#next-button")
            for _ in range(3):
                next_button.wait_for(state="visible", timeout=60000)
                if not next_button.is_enabled():
                    page.wait_for_function(
                        "() => { const button = document.querySelector('#next-button'); return button && !button.disabled; }",
                        timeout=180000,
                    )
                next_button.click()

            privacy_name = privacy.capitalize() if privacy in {"private", "unlisted", "public"} else "Private"
            privacy_option = page.get_by_role("radio", name=privacy_name, exact=True)
            if privacy_option.count():
                privacy_option.click()
            else:
                privacy_text = page.get_by_text(privacy_name, exact=True)
                if not privacy_text.count():
                    return finish("failed", f"YouTube did not show the {privacy_name} privacy option.")
                privacy_text.last.click()

            if not click_first(
                page.locator("#done-button"),
                page.get_by_role("button", name="Publish", exact=True),
            ):
                return finish("failed", "YouTube reached the visibility step but its Publish button was not available.")

            confirmation = page.get_by_role("button", name="Publish", exact=True)
            try:
                confirmation.first.wait_for(state="visible", timeout=5000)
                confirmation.first.click()
            except Exception as exc:
                if not _is_browser_timeout(exc):
                    raise
            try:
                page.get_by_text(re.compile(r"video published", re.IGNORECASE)).wait_for(state="visible", timeout=180000)
                return finish("uploaded", f"Published to YouTube with {privacy_name.lower()} visibility.")
            except Exception as exc:
                if not _is_browser_timeout(exc):
                    raise
                return finish("submitted", "YouTube accepted the Publish action, but confirmation was not detected. Check the opened Chrome tab.")

        elif plat == "rumble":
            file_input = page.locator("input[type='file'][accept*='video' i]")
            if not file_input.count():
                file_input = page.locator("input[type='file']").first
            file_input.wait_for(state="attached", timeout=30000)
            file_input.set_input_files(str(video_path))
            title_input = page.locator("input[name='title'], input#title")
            title_input.first.wait_for(state="visible", timeout=180000)
            title_input.first.fill(title[:100])
            desc_input = page.locator("textarea[name='description'], textarea#description")
            if desc_input.count():
                desc_input.first.fill(caption[:4900])
            tags_input = page.locator("input[name='tags'], input#tags")
            if tags_input.count() and tags:
                tags_input.first.fill(", ".join(tags))
            if thumb_path and thumb_path.exists():
                thumb_input = page.locator("input[type='file'][accept*='image' i]")
                if thumb_input.count():
                    thumb_input.first.set_input_files(str(thumb_path))

            upload_button = page.get_by_role("button", name=re.compile(r"^(upload|publish)$", re.IGNORECASE))
            if not click_first(upload_button, page.locator("input[type='submit']"), timeout=180000):
                return finish("failed", "Rumble's upload form is ready, but its Upload button was not available.")
            try:
                page.get_by_text(re.compile(r"(upload complete|video uploaded|video is processing)", re.IGNORECASE)).wait_for(
                    state="visible", timeout=180000
                )
                return finish("uploaded", "Rumble confirmed the video upload.")
            except Exception as exc:
                if not _is_browser_timeout(exc):
                    raise
                return finish("submitted", "The Rumble upload was submitted, but confirmation was not detected. Check the opened Chrome tab.")

        elif plat == "instagram":
            create_btn = page.locator("svg[aria-label='New post'], [aria-label='New post'], a:has-text('Create')")
            if not create_btn.count():
                create_btn = page.get_by_role("button", name=re.compile(r"create", re.IGNORECASE))
            create_btn = create_btn.first
            if create_btn.count() and create_btn.first.is_visible():
                create_btn.click()
            reel_option = page.get_by_text(re.compile(r"^reel$", re.IGNORECASE))
            if reel_option.count() and reel_option.first.is_visible():
                reel_option.first.click()
            file_input = page.locator("input[type='file'][accept*='video' i]")
            if not file_input.count():
                file_input = page.locator("input[type='file']").first
            file_input.wait_for(state="attached", timeout=30000)
            file_input.set_input_files(str(video_path))

            next_button = page.get_by_role("button", name="Next", exact=True)
            for _ in range(2):
                next_button.wait_for(state="visible", timeout=180000)
                next_button.click(timeout=180000)

            caption_box = page.locator(
                "textarea[aria-label*='caption' i], textarea[placeholder*='caption' i], "
                "[contenteditable='true'][aria-label*='caption' i]"
            )
            caption_box.first.wait_for(state="visible", timeout=60000)
            caption_box.first.fill(caption[:2200])
            if thumb_path and thumb_path.exists():
                cover_button = page.get_by_text(re.compile(r"(cover|edit cover)", re.IGNORECASE))
                if cover_button.count() and cover_button.first.is_visible():
                    cover_button.first.click()
                    cover_input = page.locator("input[type='file'][accept*='image' i]")
                    if cover_input.count():
                        cover_input.first.set_input_files(str(thumb_path))

            share_button = page.get_by_role("button", name="Share", exact=True)
            if not click_first(share_button, timeout=180000):
                return finish("failed", "Instagram's Reel form is ready, but its Share button was not available.")
            try:
                page.get_by_text(re.compile(r"(your reel has been shared|your post has been shared)", re.IGNORECASE)).wait_for(
                    state="visible", timeout=180000
                )
                return finish("uploaded", "Instagram confirmed the Reel was shared.")
            except Exception as exc:
                if not _is_browser_timeout(exc):
                    raise
                return finish("submitted", "The Instagram share was submitted, but confirmation was not detected. Check the opened Chrome tab.")

        return finish("failed", f"Unsupported upload platform: {plat}")
    except Exception as exc:
        return finish("failed", f"Could not complete the {PLATFORM_LABELS[plat]} upload: {exc}")


class _SafariLocator:
    def __init__(self, driver: Any, find: Any):
        self.driver = driver
        self._find = find

    def _elements(self) -> list[Any]:
        return self._find()

    @property
    def first(self) -> "_SafariLocator":
        return self.nth(0)

    @property
    def last(self) -> "_SafariLocator":
        return _SafariLocator(self.driver, lambda: self._elements()[-1:])

    def nth(self, index: int) -> "_SafariLocator":
        return _SafariLocator(self.driver, lambda: self._elements()[index:index + 1])

    def count(self) -> int:
        return len(self._elements())

    def is_visible(self) -> bool:
        return bool(self._elements() and self._elements()[0].is_displayed())

    def is_enabled(self) -> bool:
        return bool(self._elements() and self._elements()[0].is_enabled())

    def wait_for(self, *, state: str = "visible", timeout: int = 30000) -> None:
        from selenium.webdriver.support.ui import WebDriverWait

        def ready(_: Any) -> Any:
            elements = self._elements()
            if not elements:
                return False
            element = elements[0]
            if state == "attached" or element.is_displayed():
                return element
            return False

        WebDriverWait(self.driver, timeout / 1000).until(ready)

    def click(self, timeout: int = 15000) -> None:
        self.wait_for(state="visible", timeout=timeout)
        self._elements()[0].click()

    def fill(self, value: str) -> None:
        element = self._elements()[0]
        if element.get_attribute("contenteditable") == "true":
            self.driver.execute_script("arguments[0].textContent = '';", element)
        else:
            element.clear()
        element.send_keys(value)

    def set_input_files(self, path: str) -> None:
        self._elements()[0].send_keys(str(Path(path).resolve()))


class _SafariPage:
    def __init__(self, driver: Any):
        self.driver = driver

    @property
    def url(self) -> str:
        return self.driver.current_url

    def new_page(self) -> "_SafariPage":
        return self

    def goto(self, url: str, *, wait_until: str = "domcontentloaded", timeout: int = 45000) -> None:
        self.driver.set_page_load_timeout(timeout / 1000)
        self.driver.get(url)

    def locator(self, selector: str) -> _SafariLocator:
        from selenium.webdriver.common.by import By

        if ":has-text(" in selector:
            selector = ", ".join(part for part in selector.split(", ") if ":has-text(" not in part)
        return _SafariLocator(self.driver, lambda: self.driver.find_elements(By.CSS_SELECTOR, selector))

    def _named_elements(self, role: str, name: Any, exact: bool) -> list[Any]:
        from selenium.webdriver.common.by import By

        selectors = {
            "button": "button, [role='button'], input[type='submit'], input[type='button']",
            "link": "a, [role='link']",
            "radio": "input[type='radio'], [role='radio']",
        }
        elements = self.driver.find_elements(By.CSS_SELECTOR, selectors.get(role, f"[role='{role}']"))
        matched = []
        for element in elements:
            label = (element.get_attribute("aria-label") or element.text or "").strip()
            if isinstance(name, re.Pattern):
                matches = name.search(label)
            else:
                matches = label == name if exact else name.lower() in label.lower()
            if matches:
                matched.append(element)
        return matched

    def get_by_role(self, role: str, name: Any, exact: bool = False) -> _SafariLocator:
        return _SafariLocator(self.driver, lambda: self._named_elements(role, name, exact))

    def get_by_text(self, text: Any, exact: bool = False) -> _SafariLocator:
        from selenium.webdriver.common.by import By

        def find() -> list[Any]:
            elements = self.driver.find_elements(By.CSS_SELECTOR, "body *")
            matched = []
            for element in elements:
                label = (element.text or "").strip()
                if isinstance(text, re.Pattern):
                    matches = text.search(label)
                else:
                    matches = label == text if exact else text.lower() in label.lower()
                if matches and element.is_displayed():
                    matched.append(element)
            return sorted(matched, key=lambda element: len(element.text or ""))

        return _SafariLocator(self.driver, find)

    def wait_for_function(self, script: str, timeout: int = 30000) -> None:
        from selenium.webdriver.support.ui import WebDriverWait

        WebDriverWait(self.driver, timeout / 1000).until(
            lambda driver: driver.execute_script(f"return ({script})();")
        )


def upload_with_browser(
    platforms: list[str],
    *,
    browser: str = "chrome",
    video_path: Path,
    thumb_path: Path | None,
    title: str,
    description: str,
    hashtags: list[str],
    tags: list[str],
    exports_dir: Path,
    privacy: str = "private",
) -> dict[str, Any]:
    """Prepare an upload pack and submit uploads in the selected browser."""
    targets = normalize_platforms(platforms)
    browser_key = (browser or "chrome").strip().lower()
    if browser_key not in {"chrome", "safari"}:
        browser_key = "chrome"

    caption = format_caption(description, hashtags)
    pack_path = write_upload_pack(
        exports_dir,
        platforms=targets,
        title=title,
        description=description,
        hashtags=hashtags,
        tags=tags,
        video_path=video_path,
        thumb_path=thumb_path,
        privacy=privacy,
    )
    clipboard_copied = False
    folder_revealed = False
    results: list[dict[str, Any]] = []
    mode_used = "handoff"

    if browser_key == "chrome" and is_playwright_available():
        mode_used = "playwright"
        profile_dir = config.DATA / "browser_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as pw:
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=str(profile_dir),
                    channel="chrome",
                    headless=False,
                )
                for plat in targets:
                    results.append(
                        _playwright_upload_single(
                            context,
                            plat,
                            video_path=video_path,
                            thumb_path=thumb_path,
                            title=title,
                            caption=caption,
                            tags=tags,
                        )
                    )
        except Exception as exc:
            results = [
                {
                    "platform": plat,
                    "label": PLATFORM_LABELS[plat],
                    "status": "failed",
                    "mode": "playwright",
                    "url": PLATFORM_UPLOAD_URLS[plat],
                    "message": f"Could not start automated Chrome upload: {exc}",
                }
                for plat in targets
            ]

    if browser_key == "chrome" and not is_playwright_available():
        mode_used = "handoff"
        clipboard_copied = _copy_to_clipboard(caption)
        folder_revealed = _reveal_folder(exports_dir, highlight=video_path)
        for plat in targets:
            url = PLATFORM_UPLOAD_URLS[plat]
            ok, msg = _open_url_in_browser(url, browser_key)
            results.append(
                {
                    "platform": plat,
                    "label": PLATFORM_LABELS[plat],
                    "status": "opened_in_browser" if ok else "failed",
                    "mode": "handoff",
                    "url": url,
                    "message": (
                        f"{msg}. Automated upload requires Playwright; attach {video_path.name} and submit manually."
                        if ok
                        else msg
                    ),
                }
            )
    elif browser_key == "safari" and is_safari_automation_available():
        mode_used = "safaridriver"
        driver = None
        try:
            from selenium import webdriver

            driver = webdriver.Safari()
            page = _SafariPage(driver)
            for plat in targets:
                results.append(
                    _playwright_upload_single(
                        page,
                        plat,
                        video_path=video_path,
                        thumb_path=thumb_path,
                        title=title,
                        caption=caption,
                        tags=tags,
                        browser_label="Safari",
                        mode="safaridriver",
                    )
                )
        except Exception as exc:
            message = (
                "Could not start Safari automation. Run `safaridriver --enable`, "
                "then in Safari enable Develop > "
                f"Allow Remote Automation, then retry. Details: {exc}"
            )
            results.extend(
                {
                    "platform": plat,
                    "label": PLATFORM_LABELS[plat],
                    "status": "failed",
                    "mode": "safaridriver",
                    "url": PLATFORM_UPLOAD_URLS[plat],
                    "message": message,
                }
                for plat in targets[len(results):]
            )
        finally:
            if driver is not None:
                driver.quit()
    elif browser_key == "safari":
        mode_used = "safaridriver"
        setup_message = (
            "Safari upload automation needs macOS Safari, the Python selenium package, "
            "`safaridriver --enable`, and Safari Remote Automation (Safari > Settings > "
            "Advanced > Show features for web developers, then Develop > Allow Remote Automation)."
        )
        results = [
            {
                "platform": plat,
                "label": PLATFORM_LABELS[plat],
                "status": "failed",
                "mode": "safaridriver",
                "url": PLATFORM_UPLOAD_URLS[plat],
                "message": setup_message,
            }
            for plat in targets
        ]

    return {
        "browser": browser_key,
        "mode": mode_used,
        "platforms": targets,
        "clipboard_copied": clipboard_copied,
        "folder_revealed": folder_revealed,
        "upload_pack_file": pack_path.name,
        "results": results,
    }
