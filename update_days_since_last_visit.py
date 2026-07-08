"""
update_days_since_last_visit.py

Reads the `last_visit_date` property from every HubSpot contact that has it,
calculates the number of days since that date (relative to today), and writes
both `days_since_last_visit` and `last_visit_status` for that contact.

Status buckets:
  0-30 days  -> recent
  31-60 days -> needs_follow_up
  61+ days   -> overdue

Contacts are processed in pages of 100 and updated via the CRM v3 batch endpoint.
"""

import os
import sys
import logging
from datetime import date, datetime, timezone

import requests

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
DATE_PROPERTY = "last_visit_date"
DAYS_PROPERTY = "days_since_last_visit"
STATUS_PROPERTY = "last_visit_status"

HUBSPOT_API_BASE = "https://api.hubapi.com"
SEARCH_URL = f"{HUBSPOT_API_BASE}/crm/v3/objects/contacts/search"
BATCH_UPDATE_URL = f"{HUBSPOT_API_BASE}/crm/v3/objects/contacts/batch/update"

PAGE_LIMIT = 100   # max contacts per search page (HubSpot cap)
BATCH_SIZE = 100   # max records per batch update call

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def get_access_token() -> str:
    """Return the HubSpot private app token from the environment."""
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN", "").strip()
    if not token:
        log.error(
            "HUBSPOT_ACCESS_TOKEN is not set. "
            "Export it as an environment variable before running this script."
        )
        sys.exit(1)
    return token


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def parse_hubspot_date(value: str | int | None) -> date | None:
    """
    Parse the various formats HubSpot can return for a date picker property.

    Accepted formats:
      - YYYY-MM-DD              (most common for date pickers)
      - Unix timestamp in ms    (HubSpot stores dates as midnight UTC ms)
      - ISO datetime string     (e.g. 2024-06-15T00:00:00Z)

    Returns a datetime.date object, or None if parsing fails.
    """
    if value is None:
        return None

    # Numeric timestamp in milliseconds
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).date()
        except (OSError, OverflowError, ValueError):
            log.warning("Could not parse numeric timestamp: %s", value)
            return None

    value_str = str(value).strip()

    # Try YYYY-MM-DD first
    try:
        return date.fromisoformat(value_str[:10])
    except ValueError:
        pass

    # Try full ISO datetime (with or without Z / offset)
    for fmt in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(value_str, fmt).date()
        except ValueError:
            continue

    # Numeric string (ms timestamp)
    if value_str.isdigit():
        try:
            return datetime.fromtimestamp(int(value_str) / 1000, tz=timezone.utc).date()
        except (OSError, OverflowError, ValueError):
            pass

    log.warning("Unrecognised date format: %r", value_str)
    return None


def calculate_days_since(last_visit_date: date) -> int:
    """Return the number of whole days between today and last_visit_date."""
    delta = date.today() - last_visit_date
    return delta.days


def get_status_from_days(days: int) -> str | None:
    """Map a days count to the appropriate last_visit_status bucket."""
    if days is None or days < 0:
        return None
    if days <= 30:
        return "Recent"
    if days <= 60:
        return "Needs follow-up"
    return "Overdue"


# ---------------------------------------------------------------------------
# HubSpot search
# ---------------------------------------------------------------------------

def search_contacts_with_last_visit(token: str) -> list[dict]:
    """
    Page through all contacts that have a value in DATE_PROPERTY.
    Returns a flat list of contact dicts, each containing 'id' and 'properties'.
    """
    headers = _auth_headers(token)
    contacts: list[dict] = []
    after: str | None = None
    page = 0

    while True:
        page += 1
        payload: dict = {
            "filterGroups": [
                {
                    "filters": [
                        {
                            "propertyName": DATE_PROPERTY,
                            "operator": "HAS_PROPERTY",
                        }
                    ]
                }
            ],
            "properties": [DATE_PROPERTY, DAYS_PROPERTY, STATUS_PROPERTY],
            "limit": PAGE_LIMIT,
        }
        if after:
            payload["after"] = after

        try:
            response = requests.post(SEARCH_URL, json=payload, headers=headers, timeout=30)
            response.raise_for_status()
        except requests.HTTPError as exc:
            log.error("Search request failed (page %d): %s", page, exc)
            log.error("Response body: %s", response.text)
            sys.exit(1)
        except requests.RequestException as exc:
            log.error("Network error during search (page %d): %s", page, exc)
            sys.exit(1)

        data = response.json()
        results = data.get("results", [])
        contacts.extend(results)

        paging = data.get("paging", {})
        next_page = paging.get("next", {})
        after = next_page.get("after")

        log.info("Page %d: fetched %d contact(s) (total so far: %d)", page, len(results), len(contacts))

        if not after:
            break

    return contacts


# ---------------------------------------------------------------------------
# Build update list
# ---------------------------------------------------------------------------

def build_updates(contacts: list[dict]) -> tuple[list[dict], int, int, dict]:
    """
    Inspect each contact and decide whether an update is needed.

    Returns:
        updates        - list of {"id": ..., "properties": {...}}
        skipped_count  - contacts whose values are already current
        invalid_count  - contacts with unparseable or negative-day dates
        status_counts  - breakdown of updated contacts by status bucket
    """
    updates: list[dict] = []
    skipped = 0
    invalid = 0
    status_counts: dict[str, int] = {"Recent": 0, "Needs follow-up": 0, "Overdue": 0}

    for contact in contacts:
        contact_id = contact.get("id")
        props = contact.get("properties", {})
        raw_date = props.get(DATE_PROPERTY)
        raw_days = props.get(DAYS_PROPERTY)
        raw_status = props.get(STATUS_PROPERTY)

        last_visit = parse_hubspot_date(raw_date)
        if last_visit is None:
            log.warning("Contact %s: could not parse date value %r - skipping", contact_id, raw_date)
            invalid += 1
            continue

        new_days = calculate_days_since(last_visit)

        if new_days < 0:
            log.warning("Contact %s: date is in the future (%d days) - skipping", contact_id, new_days)
            invalid += 1
            continue

        new_status = get_status_from_days(new_days)

        # Check if both stored values are already correct
        days_current = False
        if raw_days is not None:
            try:
                days_current = int(float(str(raw_days))) == new_days
            except ValueError:
                pass

        status_current = raw_status == new_status

        if days_current and status_current:
            skipped += 1
            continue

        update_props = {DAYS_PROPERTY: str(new_days)}
        if new_status:
            update_props[STATUS_PROPERTY] = new_status
            status_counts[new_status] += 1

        updates.append({"id": contact_id, "properties": update_props})

    return updates, skipped, invalid, status_counts


# ---------------------------------------------------------------------------
# Batch update
# ---------------------------------------------------------------------------

def batch_update_contacts(updates: list[dict], token: str) -> int:
    """
    Send updates to HubSpot in batches of BATCH_SIZE.
    Returns the total number of contacts successfully updated.
    """
    if not updates:
        return 0

    headers = _auth_headers(token)
    total_updated = 0

    for start in range(0, len(updates), BATCH_SIZE):
        chunk = updates[start : start + BATCH_SIZE]
        payload = {"inputs": chunk}

        try:
            response = requests.post(BATCH_UPDATE_URL, json=payload, headers=headers, timeout=30)

            if response.status_code == 429:
                log.error(
                    "Rate limit hit on batch starting at index %d. "
                    "Wait a moment and re-run, or reduce BATCH_SIZE.",
                    start,
                )
                continue

            response.raise_for_status()
        except requests.HTTPError as exc:
            log.error(
                "Batch update failed for chunk [%d:%d]: %s",
                start,
                start + len(chunk),
                exc,
            )
            log.error("Response body: %s", response.text)
            continue
        except requests.RequestException as exc:
            log.error(
                "Network error for batch [%d:%d]: %s",
                start,
                start + len(chunk),
                exc,
            )
            continue

        result = response.json()
        updated_in_batch = len(result.get("results", chunk))
        total_updated += updated_in_batch
        log.info(
            "Batch [%d:%d]: updated %d contact(s)",
            start,
            start + len(chunk),
            updated_in_batch,
        )

    return total_updated


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    log.info("=== HubSpot days_since_last_visit updater starting ===")
    log.info("Today: %s", date.today().isoformat())

    token = get_access_token()

    log.info("Fetching contacts with %s set...", DATE_PROPERTY)
    contacts = search_contacts_with_last_visit(token)
    log.info("Total contacts found: %d", len(contacts))

    if not contacts:
        log.info("No contacts to process. Exiting.")
        return

    updates, skipped, invalid, status_counts = build_updates(contacts)
    log.info("Contacts to update:  %d", len(updates))
    log.info("Skipped (current):   %d", skipped)
    log.info("Skipped (invalid):   %d", invalid)

    if not updates:
        log.info("Nothing to update. All values are already current.")
        return

    total_updated = batch_update_contacts(updates, token)

    log.info("=== Done. Updated %d contact(s). ===", total_updated)
    log.info("Status counts:")
    log.info("  Recent:          %d", status_counts["Recent"])
    log.info("  Needs follow-up: %d", status_counts["Needs follow-up"])
    log.info("  Overdue:         %d", status_counts["Overdue"])


if __name__ == "__main__":
    main()
