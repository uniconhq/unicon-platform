from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, sync_playwright

from tests.e2e.standard import ASKED, Machine, standard_machine


@pytest.fixture(scope="session", autouse=True)
def grading_machine() -> Iterator[Machine | None]:
    """The Standard machine that grades, or none where the dev runner does."""
    if not ASKED:
        yield None
        return
    with standard_machine() as machine:
        yield machine


@pytest.fixture
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        launched = playwright.chromium.launch()
        try:
            yield launched
        finally:
            launched.close()
