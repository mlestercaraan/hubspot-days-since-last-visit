"""
create_properties.py  (optional helper)

Creates the two HubSpot contact properties used by this automation
if they do not already exist.

Required private app scopes:
  crm.schemas.contacts.read
  crm.schemas.contacts.write

Run once before using update_days_since_last_visit.py if your HubSpot
portal does not already have these properties.
"""

import os
import sys
import logging

import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

HUBSPOT_API_BASE = "https://api.hubapi.com"
PROPERTIES_URL = f"{HUBSPOT_API_BASE}/crm/v3/properties/contacts"

PROPERTIES_TO_CREATE = [
    {
        "name": "last_visit_date",
        "label": "Date of Last Visit",
        "type": "date",
        "fieldType": "date",
        "groupName": "contactinformation",
        "description": "The date the contact last visited.",
    },
    {
        "name": "days_since_last_visit",
        "label": "Days Since Last Visit",
        "type": "number",
        "fieldType": "number",
        "groupName": "contactinformation",
        "description": "Calculated number of days since the contact last visited.",
    },
    {
        "name": "last_visit_status",
        "label": "Last Visit Status",
        "type": "enumeration",
        "fieldType": "select",
        "groupName": "contactinformation",
        "description": "Calculated visit status based on days_since_last_visit.",
        "options": [
            {"label": "Recent", "value": "Recent", "displayOrder": 0, "hidden": False},
            {"label": "Needs follow-up", "value": "Needs follow-up", "displayOrder": 1, "hidden": False},
            {"label": "Overdue", "value": "Overdue", "displayOrder": 2, "hidden": False},
        ],
    },
]


def get_access_token() -> str:
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN", "").strip()
    if not token:
        log.error("HUBSPOT_ACCESS_TOKEN is not set.")
        sys.exit(1)
    return token


def _auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def property_exists(name: str, token: str) -> bool:
    url = f"{PROPERTIES_URL}/{name}"
    response = requests.get(url, headers=_auth_headers(token), timeout=15)
    return response.status_code == 200


def create_property(prop: dict, token: str) -> None:
    name = prop["name"]

    if property_exists(name, token):
        log.info("Property '%s' already exists - skipping.", name)
        return

    response = requests.post(
        PROPERTIES_URL,
        json=prop,
        headers=_auth_headers(token),
        timeout=15,
    )

    if response.status_code in (200, 201):
        log.info("Created property '%s' successfully.", name)
    elif response.status_code == 409:
        log.info("Property '%s' already exists (confirmed by 409) - skipping.", name)
    else:
        log.error(
            "Failed to create property '%s': HTTP %d - %s",
            name,
            response.status_code,
            response.text,
        )


def main() -> None:
    log.info("=== HubSpot property setup ===")
    token = get_access_token()

    for prop in PROPERTIES_TO_CREATE:
        create_property(prop, token)

    log.info("=== Property setup complete. ===")


if __name__ == "__main__":
    main()
