"""Exercise the live offline dashboard, optionally including a Compose API restart."""

import argparse
import csv
import io
import json
from pathlib import Path
import re
import subprocess

from playwright.sync_api import expect, sync_playwright


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
RESULT_TIMEOUT_MS = 35_000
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
    expect(page.get_by_test_id("stAlert").filter(has_text="Request ID:")).to_have_count(0)


def navigate(page, title):
    page.get_by_test_id("stSidebar").get_by_text(title, exact=True).click()
    expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible()


def run_demo(page):
    page.get_by_role("button", name="Run synthetic demo", exact=True).click()


def screenshot(page, directory, name):
    if directory is not None:
        page.screenshot(path=directory / f"{name}.png", animations="disabled")


def download(page, label):
    with page.expect_download() as event:
        page.get_by_text(label, exact=True).click()
    result = event.value
    assert result.failure() is None
    assert result.url.startswith("blob:"), "A report download used a shared server media URL."
    body = result.path().read_bytes()
    assert not re.search(rb"\b[0-9a-f]{64}\.[0-9a-f]{64}\b", body), "A signed freeze was present in a download."
    return body, result.url


def portfolio_downloads(page):
    page.get_by_text("Export and provenance", exact=True).click()
    contents, report_url = download(page, "Download report JSON")
    report = json.loads(contents)
    table, _ = download(page, "Download table CSV")
    rows = list(csv.DictReader(io.StringIO(table.decode("utf-8"))))
    assert rows and float(rows[-1]["cumulative_return"]) == report["results"]["cumulative_return"]
    return report, report_url


def score_holdout(page):
    page.get_by_role("button", name="Score demo holdout", exact=True).click()
    result = page.get_by_text("Holdout strategy return", exact=True)
    expect(result).to_be_visible(timeout=RESULT_TIMEOUT_MS)
    return result


def all_pages(page, directory):
    for title, name, result_label in PAGES:
        if name != "portfolio":
            navigate(page, title)
        if name not in {"portfolio", "methodology"}:
            run_demo(page)
        expect(page.get_by_text(result_label, exact=True)).to_be_visible(timeout=RESULT_TIMEOUT_MS)
        if name != "methodology":
            expect(page.get_by_text("Synthetic demo · bundled input", exact=True)).to_be_visible()
            expect(page.get_by_test_id("stPlotlyChart").first.locator(".main-svg").first).to_be_visible()
            expect(page.get_by_text("Running analysis…", exact=True)).to_have_count(0)
            expect(page.get_by_text("Run the bundled demo to explore", exact=False)).to_have_count(0)
        assert_healthy(page)
        page.get_by_test_id("stMain").evaluate("(main) => main.scrollTo(0, 0)")
        screenshot(page, directory, name)

        if name == "portfolio":
            original, _ = portfolio_downloads(page)
        elif name == "reliability":
            score_holdout(page).scroll_into_view_if_needed()
            screenshot(page, directory, "holdout")
            report = json.loads(download(page, "Download holdout JSON")[0])
            assert "development_result_sha256" in report["results"]
            page.get_by_text("Export and provenance", exact=True).click()
            report = json.loads(download(page, "Download report JSON")[0])
            assert "freeze_token" not in report["results"]
            assert_healthy(page)
        print(f"Verified {title}", flush=True)
    return original


def upload_private_portfolio(page, original):
    navigate(page, "Portfolio overview")
    page.get_by_text("Inputs and parameters", exact=True).click()
    page.get_by_text("Local uploads", exact=True).click()
    page.get_by_role("tab", name="Data inputs", exact=True).click()
    uploader = page.get_by_test_id("stFileUploader").filter(has_text="Price observations")
    file_input = uploader.locator("input[type=file]")
    file_input.set_input_files({
        "name": "oversized.csv", "mimeType": "text/csv", "buffer": b"a" * (1024 * 1024 + 1),
    })
    expect(uploader.get_by_role("alert")).to_contain_text(re.compile(r"File must be 1(?:\.0)?\s*(MiB|MB)"))
    uploader.get_by_role("button", name="Remove oversized.csv", exact=True).click()
    rows = list(csv.reader(io.StringIO((FIXTURES / "dashboard_portfolio_v1.csv").read_text())))
    rows[-1][1] = str(float(rows[-1][1]) * 1.015)
    updated = io.StringIO()
    csv.writer(updated).writerows(rows)
    file_input.set_input_files({
        "name": "private-portfolio-smoke.csv", "mimeType": "text/csv", "buffer": updated.getvalue().encode(),
    })
    expect(uploader.get_by_role("button", name="Remove private-portfolio-smoke.csv", exact=True)).to_be_visible()
    expect(page.get_by_text("67 observations · first 6 displayed", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Download as CSV", exact=True)).to_have_count(0)
    page.get_by_role("tab", name="Parameters", exact=True).click()
    page.get_by_role("button", name="Run with current inputs", exact=True).click()
    expect(page.get_by_text("User-provided data · unverified provenance", exact=True)).to_be_visible(
        timeout=RESULT_TIMEOUT_MS,
    )
    report, report_url = portfolio_downloads(page)
    assert report["results"]["cumulative_return"] != original["results"]["cumulative_return"]
    assert report["reproducibility"]["snapshot_sha256"] != original["reproducibility"]["snapshot_sha256"]
    return report_url


def restart_api(args, page, second):
    command = ["docker", "compose", "--project-name", args.compose_project]
    for compose_file in args.compose_file:
        command.extend(["--file", str(compose_file)])
    run_demo(second)
    expect(second.get_by_role("button", name="Score demo holdout", exact=True)).to_be_visible(timeout=RESULT_TIMEOUT_MS)
    navigate(page, "Backtesting")
    subprocess.run([*command, "stop", "api"], check=True, timeout=60)
    try:
        run_demo(page)
        expect(page.get_by_text("The portfolio backend is unavailable.", exact=True)).to_be_visible()
        expect(page.get_by_text("Showing the last completed report.", exact=True)).to_be_visible()
        expect(page.get_by_text("Strategy equity", exact=True)).to_be_visible()
    finally:
        subprocess.run([*command, "up", "-d", "--wait", "--wait-timeout", "60", "api"], check=True, timeout=90)
    sidebar = page.get_by_test_id("stSidebar")
    sidebar.get_by_role("button", name="Check backend", exact=True).click()
    expect(sidebar.get_by_text("● Backend connected", exact=True)).to_be_visible()
    run_demo(page)
    expect(page.get_by_text("Showing the last completed report.", exact=True)).to_have_count(0)
    if not args.persistent_freeze:
        second.get_by_role("button", name="Score demo holdout", exact=True).click()
        expect(second.get_by_text(re.compile(r"The holdout freeze is no longer valid\."))).to_be_visible(
            timeout=RESULT_TIMEOUT_MS,
        )
        run_demo(second)
        expect(second.get_by_role("button", name="Score demo holdout", exact=True)).to_be_visible(
            timeout=RESULT_TIMEOUT_MS,
        )
    score_holdout(second)
    assert_healthy(page)
    assert_healthy(second)
    print("Verified API stop, safe failure, explicit recovery and holdout scoring after restart", flush=True)


def mobile_overview(browser, url, directory):
    phone = browser.new_page(viewport={"width": 412, "height": 860}, is_mobile=True, has_touch=True,
                             device_scale_factor=1)
    phone.goto(url)
    title = phone.get_by_role("heading", name="Portfolio overview", exact=True)
    expect(title).to_be_visible(timeout=RESULT_TIMEOUT_MS)
    expect(phone.get_by_test_id("stMetric").first).to_be_visible(timeout=RESULT_TIMEOUT_MS)
    header = phone.get_by_test_id("stHeader").bounding_box()
    assert title.bounding_box()["y"] >= header["y"] + header["height"]
    assert phone.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2")
    screenshot(phone, directory, "portfolio-mobile")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8501)
    parser.add_argument("--chromium", help="Optional path to a system Chromium executable")
    parser.add_argument("--screenshots", type=Path, help="Optional new screenshot directory")
    parser.add_argument("--compose-project", help="Local demo Compose project whose API will be stopped and restarted")
    parser.add_argument("--compose-file", type=Path, action="append", default=[], help="Compose file override, repeatable")
    parser.add_argument("--persistent-freeze", action="store_true", help="Require a pre-restart freeze to remain valid")
    args = parser.parse_args()
    if (args.compose_file or args.persistent_freeze) and not args.compose_project:
        parser.error("Compose overrides and restart assertions require --compose-project.")
    if args.screenshots is not None:
        args.screenshots.mkdir(parents=True, exist_ok=False)
    url = f"http://127.0.0.1:{args.port}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 1050}, device_scale_factor=1)
        page.set_default_timeout(RESULT_TIMEOUT_MS)
        page.goto(url)
        original = all_pages(page, args.screenshots)
        private_report_url = upload_private_portfolio(page, original)
        second = browser.new_page(viewport={"width": 1440, "height": 1050})
        second.set_default_timeout(RESULT_TIMEOUT_MS)
        second.goto(url)
        expect(second.get_by_text("Portfolio performance", exact=True)).to_be_visible(timeout=RESULT_TIMEOUT_MS)
        assert portfolio_downloads(second)[0]["results"] == original["results"]
        accessible = second.evaluate("url => fetch(url).then(response => response.ok, () => false)", private_report_url)
        assert not accessible, "A report from the first browser session was accessible from the second session."
        expect(second.get_by_role("button", name="Remove private-portfolio-smoke.csv", exact=True)).to_have_count(0)
        navigate(second, "Strategy reliability")
        expect(second.get_by_text("Run the bundled demo to explore", exact=False)).to_be_visible()
        expect(second.get_by_role("button", name="Score demo holdout", exact=True)).to_have_count(0)
        print("Verified report downloads, upload limit and browser session isolation", flush=True)
        if args.compose_project:
            restart_api(args, page, second)
        mobile_overview(browser, url, args.screenshots)
        print("Verified mobile portfolio overview", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
