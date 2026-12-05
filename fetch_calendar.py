
#!/usr/bin/env python3
"""
Forex Factory Economic Calendar Fetcher

取得元:
https://nfs.faireconomy.media/ff_calendar_thisweek.json

出力:
calendar_data.json

既存のJSON構造を維持:
updated_at
source_timezone_note
events:
    date
    time
    currency
    event
    impact
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from typing import Optional

import requests


# --------------------------------------------------
# Settings
# --------------------------------------------------

URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

JST = timezone(timedelta(hours=9))

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

logger = logging.getLogger(__name__)


# --------------------------------------------------
# Fetch JSON
# --------------------------------------------------

def fetch_calendar(
    timeout: int = 20,
    retries: int = 3,
) -> Optional[list]:

    last_error = None

    for attempt in range(1, retries + 1):

        try:
            logger.info(
                "Fetching %s (attempt %d/%d)",
                URL,
                attempt,
                retries,
            )

            response = requests.get(
                URL,
                headers=HEADERS,
                timeout=timeout,
            )

            response.raise_for_status()

            data = response.json()

            if not isinstance(data, list):
                raise ValueError("Invalid JSON format")

            if not data:
                raise ValueError("Empty calendar response")

            logger.info(
                "Successfully fetched %d events",
                len(data),
            )

            return data

        except requests.exceptions.HTTPError as exc:

            last_error = exc

            status = (
                exc.response.status_code
                if exc.response is not None
                else None
            )

            logger.error("HTTP error: %s", exc)

            # Retry only temporary server errors and rate limits.
            if status not in (429, 500, 502, 503, 504):
                break

        except (
            requests.exceptions.RequestException,
            ValueError,
        ) as exc:

            last_error = exc

            logger.warning(
                "Attempt %d failed: %s",
                attempt,
                exc,
            )

        if attempt < retries:

            wait = 2 ** attempt

            logger.info("Retrying in %d seconds...", wait)

            time.sleep(wait)

    logger.error(
        "All attempts failed. Last error: %s",
        last_error,
    )

    return None


# --------------------------------------------------
# Date / Time
# --------------------------------------------------

def parse_event_datetime(value: str) -> tuple[str, str]:

    if not value:
        return "", ""

    try:

        dt = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        # Preserve the wall-clock time supplied by the feed.
        # Do not convert timezone here.
        event_date = dt.strftime("%a %b %-d")

        event_time = dt.strftime("%I:%M%p").lstrip("0").lower()

        return event_date, event_time

    except (ValueError, TypeError):

        logger.warning(
            "Invalid event date: %s",
            value,
        )

        return "", ""


# --------------------------------------------------
# Impact
# --------------------------------------------------

def classify_impact(value: str) -> str:

    impact = str(value or "").strip().lower()

    mapping = {
        "high": "High",
        "medium": "Medium",
        "low": "Low",
        "holiday": "Non-Economic",
        "non-economic": "Non-Economic",
        "non economic": "Non-Economic",
    }

    return mapping.get(impact, "Unknown")


# --------------------------------------------------
# Process Events
# --------------------------------------------------

def scrape_forex_factory_calendar(
    timeout: int = 20,
    retries: int = 3,
) -> Optional[dict]:

    raw_events = fetch_calendar(
        timeout=timeout,
        retries=retries,
    )

    if raw_events is None:
        return None

    now_jst = datetime.now(JST)

    result = {
        "updated_at": now_jst.strftime(
            "%Y-%m-%d %H:%M:%S JST"
        ),

        "source_timezone_note": (
            "Event date/time are preserved from the "
            "Forex Factory weekly JSON feed without "
            "timezone conversion."
        ),

        "events": [],
    }

    for item in raw_events:

        if not isinstance(item, dict):
            continue

        currency = str(
            item.get("country") or ""
        ).strip()

        event_title = str(
            item.get("title") or ""
        ).strip()

        event_datetime = str(
            item.get("date") or ""
        ).strip()

        impact = classify_impact(
            item.get("impact")
        )

        if not currency or not event_title:
            continue

        event_date, event_time = parse_event_datetime(
            event_datetime
        )

        if not event_date:
            logger.warning(
                "Skipping invalid event: %s",
                event_title,
            )
            continue

        result["events"].append(
            {
                "date": event_date,
                "time": event_time,
                "currency": currency,
                "event": event_title,
                "impact": impact,
            }
        )

    if not result["events"]:

        logger.error("No valid events found")

        return None

    logger.info(
        "Processed %d events",
        len(result["events"]),
    )

    return result


# --------------------------------------------------
# Arguments
# --------------------------------------------------

def parse_args():

    parser = argparse.ArgumentParser(
        description="Fetch Forex Factory economic calendar"
    )

    parser.add_argument(
        "-o",
        "--output",
        default=os.environ.get(
            "FF_OUTPUT_PATH",
            "calendar_data.json",
        ),
    )

    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
    )

    parser.add_argument(
        "--retries",
        type=int,
        default=3,
    )

    return parser.parse_args()


# --------------------------------------------------
# Main
# --------------------------------------------------

def main():

    args = parse_args()

    data = scrape_forex_factory_calendar(
        timeout=args.timeout,
        retries=args.retries,
    )

    if data is None:

        logger.error(
            "Failed to retrieve data. "
            "Existing output file preserved."
        )

        return 1

    temp_path = args.output + ".tmp"

    try:

        with open(
            temp_path,
            "w",
            encoding="utf-8",
        ) as f:

            json.dump(
                data,
                f,
                ensure_ascii=False,
                indent=4,
            )

        os.replace(
            temp_path,
            args.output,
        )

    except OSError as exc:

        logger.error(
            "Failed to write output: %s",
            exc,
        )

        if os.path.exists(temp_path):
            os.remove(temp_path)

        return 1

    logger.info(
        "%s successfully written (%d events)",
        args.output,
        len(data["events"]),
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
