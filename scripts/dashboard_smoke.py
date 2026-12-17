"""Exercise the live offline demo and capture real dashboard screenshots."""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


PAGES = (
    ("Portfolio overview", "portfolio", "Portfolio performance"),
    ("Backtesting", "backtesting", "Strategy equity"),
    ("Strategy reliability", "reliability", "Walk-forward returns"),
    ("Risk attribution", "attribution", "Return correlations"),
    ("Historical stress", "historical-stress", "Scenario equity"),
    ("Factor modeling", "factors", "Factor correlations"),
    ("Reverse stress", "reverse-stress", "Vulnerability frontier"),
    ("ETF exposure", "etf", "Direct and fund-held exposure"),
    ("Data & methodology", "methodology", "Backend version"),
)


def assert_healthy(page):
    expect(page.get_by_test_id("stException")).to_have_count(0)
    expect(page.get_by_test_id("stAlert").filter(has_text="The backend")).to_have_count(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--chromium", help="Optional path to a system Chromium executable")
    parser.add_argument("--screenshots", type=Path, required=True, help="New screenshot directory")
    args = parser.parse_args()
    args.screenshots.mkdir(parents=True, exist_ok=False)
    url = f"http://127.0.0.1:{args.port}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 1050}, device_scale_factor=1)
        page.set_default_timeout(20_000)
        page.goto(url)
        sidebar = page.get_by_test_id("stSidebar")
        for title, name, result_label in PAGES:
            if name != "portfolio":
                sidebar.get_by_text(title, exact=True).click()
            expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()
            if name not in {"portfolio", "methodology"}:
                page.get_by_role("button", name="Run synthetic demo", exact=True).click()
            expect(page.get_by_text(result_label, exact=True)).to_be_visible(timeout=20_000)
            if name != "methodology":
                expect(page.get_by_text("Synthetic demo · bundled input", exact=True)).to_be_visible()
                chart = page.get_by_test_id("stPlotlyChart").first
                expect(chart.locator(".main-svg").first).to_be_visible()
                expect(page.get_by_text("Running analysis…", exact=True)).to_have_count(0)
                expect(page.get_by_text("Run the bundled demo to explore", exact=False)).to_have_count(0)
            assert_healthy(page)
            page.get_by_test_id("stMain").evaluate("(main) => main.scrollTo(0, 0)")
            page.screenshot(path=args.screenshots / f"{name}.png", animations="disabled")

            if name == "reliability":
                page.get_by_role("button", name="Score demo holdout", exact=True).click()
                result = page.get_by_text("Holdout strategy return", exact=True)
                expect(result).to_be_visible()
                result.scroll_into_view_if_needed()
                page.screenshot(path=args.screenshots / "holdout.png", animations="disabled")
                assert_healthy(page)
        phone = browser.new_page(viewport={"width": 412, "height": 860}, is_mobile=True, has_touch=True,
                                 device_scale_factor=1)
        phone.goto(url)
        title = phone.get_by_role("heading", name="Portfolio overview", exact=True)
        expect(title).to_be_visible(timeout=20_000)
        expect(phone.get_by_test_id("stMetric").first).to_be_visible(timeout=20_000)
        header = phone.get_by_test_id("stHeader").bounding_box()
        assert title.bounding_box()["y"] >= header["y"] + header["height"]
        assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2")
        phone.screenshot(path=args.screenshots / "portfolio-mobile.png", animations="disabled")
        browser.close()


if __name__ == "__main__":
    main()
