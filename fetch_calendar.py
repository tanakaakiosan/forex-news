#!/usr/bin/env python3
"""
fetch_calendar.py

Fetches the Forex Factory economic calendar from Forex Factory's own free
weekly XML feed (https://nfs.faireconomy.media/ff_calendar_thisweek.xml)
and writes the current week's events to a JSON file.

Why XML instead of scraping the HTML calendar page:
    Forex Factory blocks requests from GitHub Actions runners with
    403 Forbidden on https://www.forexfactory.com/calendar, so the old
    cloudscraper-based HTML scrape failed 6 times in a row (2026-12-03
    to 2026-12-06). The XML feed is published by Forex Factory itself,
    needs no key, and is the same data the EAs consume.

Output format is kept identical to the old HTML scraper so existing
consumers of calendar_data.json keep working:
    {
      "updated_at": "2026-12-06 21:55:00 JST",
      "source_timezone_note": "...",
      "events": [
        {"date": "Mon Dec 7", "time": "12:35am", "currency": "AUD",
         "event": "ANZ Job Advertisements m/m", "impact": "Low"},
        ...
      ]
    }

Notes on timezone:
    Times in the XML feed are US Eastern Time (America/New_York), the
    same as the calendar page's site default. This script stores them
    exactly as published; it does NOT convert them. Only "updated_at"
    is recorded in JST, as a run-timestamp for your own reference.

Usage:
    python fetch_calendar.py [-o OUTPUT_PATH] [--retries N] [--timeout SECONDS]

Environment variables:
    FF_OUTPUT_PATH   Overrides the default output path (calendar_data.json)

Requirements:
    Python 3.8+ standard library only (no third-party packages).
"""

import argparse
import json
import logging
import os
import sys
import time
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from typing import Optional

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
JST = timezone(timedelta(hours=9))

# Impact values in the XML feed: High / Medium / Low / Holiday.
# Map Holiday to the old scraper's vocabulary ("Non-Economic").
IMPACT_MAP = {
    "high": "High",
    "medium": "Medium",
    "low": "Low",
    "holiday": "Non-Economic",
}


def fetch_xml(timeout: int = 15, retries: int = 3, backoff: float = 2.0) -> Optional[bytes]:
    """Fetch the XML feed, retrying with backoff on failure."""
    last_error: Optional[Exception] = None

    for attempt in range(1, retries + 1):
        try:
            logger.info("Fetching %s (attempt %d/%d)", URL, attempt, retries)
            request = urllib.request.Request(
                URL,
                headers={"User-Agent": "Mozilla/5.0 (compatible; forex-news calendar fetcher)"},
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()
        except Exception as exc:  # noqa: BLE001 - want to retry on anything network-related
            last_error = exc
            logger.warning("Attempt %d failed: %s", attempt, exc)
            if attempt < retries:
                sleep_for = backoff ** attempt
                logger.info("Retrying in %.1fs...", sleep_for)
                time.sleep(sleep_for)

    logger.error("All %d attempts failed. Last error: %s", retries, last_error)
    return None


def format_date(date_str: str) -> str:
    """Convert XML date "12-07-2026" (MM-DD-YYYY) to old format "Mon Dec 7"."""
    try:
        dt = datetime.strptime(date_str.strip(), "%m-%d-%Y")
        return dt.strftime("%a %b ") + str(dt.day)
    except (ValueError, AttributeError):
        return date_str.strip()


def parse_calendar(xml_bytes: bytes) -> Optional[dict]:
    """Parse the XML feed and return a dict with events, or None on failure."""
    try:
        text = xml_bytes.decode("windows-1252")
    except (UnicodeDecodeError, LookupError):
        text = xml_bytes.decode("utf-8", errors="replace")

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        logger.error("Failed to parse XML: %s", exc)
        return None

    now_jst = datetime.now(JST)

    result: dict = {
        "updated_at": now_jst.strftime("%Y-%m-%d %H:%M:%S JST"),
        "source_timezone_note": (
            "date/time fields are exactly as published in the Forex Factory "
            "weekly XML feed (US Eastern Time, America/New_York)"
        ),
        "events": [],
    }

    for event_el in root.findall("event"):
        title = (event_el.findtext("title") or "").strip()
        currency = (event_el.findtext("country") or "").strip()
        date_raw = (event_el.findtext("date") or "").strip()
        time_raw = (event_el.findtext("time") or "").strip()
        impact_raw = (event_el.findtext("impact") or "").strip()

        impact = IMPACT_MAP.get(impact_raw.lower(), "Unknown")

        # Keep only rows that have both a currency and an event title.
        if currency and title:
            result["events"].append(
                {
                    "date": format_date(date_raw),
                    "time": time_raw,
                    "currency": currency,
                    "event": title,
                    "impact": impact,
                }
            )

    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Fetch the Forex Factory economic calendar (XML feed).")
    parser.add_argument(
        "-o",
        "--output",
        default=os.environ.get("FF_OUTPUT_PATH", "calendar_data.json"),
        help="Output JSON file path (default: calendar_data.json, or $FF_OUTPUT_PATH)",
    )
    parser.add_argument("--timeout", type=int, default=15, help="Request timeout in seconds")
    parser.add_argument("--retries", type=int, default=3, help="Number of fetch retries")
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    xml_bytes = fetch_xml(timeout=args.timeout, retries=args.retries)
    if xml_bytes is None:
        logger.error("Failed to retrieve data. No output file written.")
        return 1

    data = parse_calendar(xml_bytes)

    if not data or not data["events"]:
        logger.error("Failed to retrieve data. No output file written.")
        return 1

    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

    logger.info("%s successfully written. (%d events extracted)", args.output, len(data["events"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
