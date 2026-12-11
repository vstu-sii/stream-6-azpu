"""Verify that the Lab 4 demo renders the API's text fields as text."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[2]
DEMO_URL = "http://azpu-test.invalid/"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to a local Chromium executable")
    args = parser.parse_args()
    demo = (ROOT / "backend/static/index.html").read_text(encoding="utf-8")
    quote = "Подготовил <em>учебный отчёт</em>."
    question = "Как использовали обозначение <код>?"
    card = {
        "state": "evidence_ready",
        "assessment_id": "lab4-ui-check",
        "findings": [
            {"status": "evidenced", "evidence": {"quote": quote}},
            {"status": "needs_review", "question": question},
        ],
    }

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        try:
            page = browser.new_page()
            page.route(DEMO_URL, lambda route: route.fulfill(
                status=200, content_type="text/html; charset=utf-8", body=demo,
            ))
            page.route(f"{DEMO_URL}v1/ai/assessments", lambda route: route.fulfill(
                status=200, json=card,
            ))
            page.goto(DEMO_URL)
            page.get_by_role("button", name="Проверить пример").click()
            rows = page.locator("#findings > li")
            expect(rows).to_have_text([quote, question])
            expect(rows.locator("*")).to_have_count(0)
            print(f"Chromium {browser.version}: quote and question rendered as text (2/2).")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
