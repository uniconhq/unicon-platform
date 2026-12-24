"""Forgejo's own pages that people meet on the way into the app, on the
running compose stack, from the browser.

"Back to Unicon" on the consent page leads to the app's home: a person is
signed in at Forgejo by then but not yet in the app, so the app's Account
page would send them through sign-in and back to the same page.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from playwright.sync_api import Browser, expect

from tests.e2e.stack import APP, create_account, needs_stack, open_page, sign_in

SHIPPED_APP = "a4792ccc-144e-407e-86c9-5e7d8d9c3269"
"""git-credential-oauth, one of the three sign-in apps every Forgejo has."""
SHIPPED_APP_RETURN = "http://127.0.0.1:7777/"


@needs_stack
def test_back_to_unicon_on_the_consent_page_leads_to_the_apps_home(
    browser: Browser,
) -> None:
    username = f"consent-{secrets.token_hex(4)}"
    password = create_account(username)
    page = browser.new_context().new_page()

    open_page(page, f"{APP}/login?next=%2F")
    page.get_by_role("main").get_by_role(
        "link", name=re.compile("sign in", re.I)
    ).first.click()
    page.wait_for_url(re.compile(r"/user/login"))
    page.locator('input[name="user_name"]').fill(username)
    page.locator('input[name="password"]').fill(password)
    page.locator("form button.primary, form button[type=submit]").first.click()
    page.wait_for_url(re.compile(r"/user/settings/change_password"))
    fresh = f"Pw-{secrets.token_hex(8)}"
    page.locator('input[name="password"]').fill(fresh)
    page.locator('input[name="retype"]').fill(fresh)
    page.locator("form button.primary, form button[type=submit]").first.click()
    page.wait_for_url(re.compile(r"/login/oauth/"))
    expect(page.get_by_text("Unicon asks for this once")).to_be_visible()

    page.get_by_role("navigation", name="Unicon").get_by_role(
        "link", name="Back to Unicon"
    ).click()

    page.wait_for_url(f"{APP}/")
    expect(page.get_by_role("main")).to_be_visible()
    assert "/login/oauth/" not in page.url


@needs_stack
def test_a_sign_in_app_forgejo_ships_gets_no_token_for_a_person(
    browser: Browser,
) -> None:
    username = f"shipped-{secrets.token_hex(4)}"
    page = browser.new_context().new_page()
    sign_in(page, username, create_account(username))
    forgejo = httpx.get(f"{APP}/api/v1/auth/forgejo-url").json()["url"]
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())

    asked = {
        "client_id": SHIPPED_APP,
        "redirect_uri": SHIPPED_APP_RETURN,
        "response_type": "code",
        "code_challenge": challenge.decode().rstrip("="),
        "code_challenge_method": "S256",
    }
    open_page(page, f"{forgejo}/login/oauth/authorize?{urlencode(asked)}")
    with page.expect_request(f"{SHIPPED_APP_RETURN}**") as returned:
        page.locator(
            'button[name="granted"][value="true"], #authorize-app'
        ).first.click()
    [code] = parse_qs(urlsplit(returned.value.url).query)["code"]

    exchanged = httpx.post(
        f"{APP}/login/oauth/access_token",
        headers={"Host": urlsplit(forgejo).netloc},
        data={
            "grant_type": "authorization_code",
            "client_id": SHIPPED_APP,
            "code": code,
            "redirect_uri": SHIPPED_APP_RETURN,
            "code_verifier": verifier,
        },
    )
    assert exchanged.status_code == 404
