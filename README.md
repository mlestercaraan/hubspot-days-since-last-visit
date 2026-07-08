# hubspot-days-since-last-visit

A daily Python automation that reads the `last_visit_date` property from every HubSpot contact that has it, calculates the number of days since that date, and writes both `days_since_last_visit` and `last_visit_status` for each contact.

This automation exists because HubSpot calculation properties are not available on all accounts. It replicates that behavior using a scheduled GitHub Actions workflow and the HubSpot CRM v3 API.

---

## Required HubSpot properties

| Property name | Type | Purpose |
|---|---|---|
| `last_visit_date` | Date picker | Stores the date of the contact's last visit |
| `days_since_last_visit` | Number | Stores the calculated days since that date |
| `last_visit_status` | Dropdown select | Stores the visit status bucket |

If these properties do not yet exist in your portal, see [Creating properties](#creating-properties) below.

---

## Status logic

After calculating `days_since_last_visit`, the script automatically sets `last_visit_status`:

| Days since last visit | Status value | Label |
|---|---|---|
| 0 to 30 days | `recent` | Recent |
| 31 to 60 days | `needs_follow_up` | Needs follow-up |
| 61+ days | `overdue` | Overdue |

`last_visit_status` is updated on the same schedule as `days_since_last_visit`. It is not updated in real time when `last_visit_date` changes (the Cloudflare Worker handles real-time updates for both fields).

---

## Required HubSpot private app scopes

When creating your private app in HubSpot, enable these scopes:

| Scope | Required for |
|---|---|
| `crm.objects.contacts.read` | Searching and reading contacts |
| `crm.objects.contacts.write` | Updating contacts |
| `crm.schemas.contacts.read` | Only needed if you run `create_properties.py` |
| `crm.schemas.contacts.write` | Only needed if you run `create_properties.py` |

---

## Creating properties

If the three properties do not already exist in your HubSpot portal, run the optional helper script once:

```bash
export HUBSPOT_ACCESS_TOKEN=your_private_app_token_here
python create_properties.py
```

This creates all three properties under the **Contact information** group. It is safe to run multiple times - it skips any property that already exists.

---

## Running the script locally

### 1. Install Python 3.11 or later

Download from [python.org](https://www.python.org/downloads/) if needed.

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Set the environment variable

Copy `.env.example` to `.env` and fill in your token:

```bash
cp .env.example .env
# edit .env and paste your HubSpot private app token
```

Then export it before running:

```bash
export HUBSPOT_ACCESS_TOKEN=your_private_app_token_here
```

On Windows (Command Prompt):

```cmd
set HUBSPOT_ACCESS_TOKEN=your_private_app_token_here
```

### 4. Run the script

```bash
python update_days_since_last_visit.py
```

Sample output:

```
2026-07-09 08:00:01  INFO      === HubSpot days_since_last_visit updater starting ===
2026-07-09 08:00:01  INFO      Today: 2026-07-09
2026-07-09 08:00:01  INFO      Fetching contacts with last_visit_date set...
2026-07-09 08:00:02  INFO      Page 1: fetched 100 contact(s) (total so far: 100)
2026-07-09 08:00:03  INFO      Page 2: fetched 47 contact(s) (total so far: 147)
2026-07-09 08:00:03  INFO      Total contacts found: 147
2026-07-09 08:00:03  INFO      Contacts to update:  140
2026-07-09 08:00:03  INFO      Skipped (current):   7
2026-07-09 08:00:03  INFO      Skipped (invalid):   0
2026-07-09 08:00:04  INFO      Batch [0:100]: updated 100 contact(s)
2026-07-09 08:00:05  INFO      Batch [100:140]: updated 40 contact(s)
2026-07-09 08:00:05  INFO      === Done. Updated 140 contact(s). ===
2026-07-09 08:00:05  INFO      Status counts:
2026-07-09 08:00:05  INFO        recent:          60
2026-07-09 08:00:05  INFO        needs_follow_up: 45
2026-07-09 08:00:05  INFO        overdue:         35
```

---

## Deploying to GitHub Actions

### 1. Push this repository to GitHub

```bash
git init
git add .
git commit -m "Add HubSpot days-since-last-visit automation"
git remote add origin https://github.com/your-username/hubspot-days-since-last-visit.git
git push -u origin main
```

### 2. Add the secret to GitHub

1. Open your repository on GitHub.
2. Go to **Settings** > **Secrets and variables** > **Actions**.
3. Click **New repository secret**.
4. Name: `HUBSPOT_ACCESS_TOKEN`
5. Value: your HubSpot private app token.
6. Click **Add secret**.

### 3. Run the workflow manually (first run)

1. Go to the **Actions** tab in your repository.
2. Select **Update HubSpot Days Since Last Visit** from the left sidebar.
3. Click **Run workflow** > **Run workflow**.

After the first manual run succeeds, the workflow will run automatically every day.

---

## Verifying it worked in HubSpot

Open a contact that has `last_visit_date` populated and confirm the following:

- [ ] `days_since_last_visit` contains a number
- [ ] `last_visit_status` shows the correct bucket (Recent / Needs follow-up / Overdue)
- [ ] The bucket matches the days count based on the logic table above
- [ ] Both fields are visible on the contact profile sidebar

To add a field to the contact sidebar if it is not already visible:

1. Open any contact record.
2. Click **Customize** on the sidebar panel.
3. Search for the property name.
4. Drag it into your view and save.

---

## Schedule

The workflow runs automatically at **22:15 UTC every day**, which is **06:15 AM Manila time (UTC+8)**.

To change the schedule, edit the `cron` line in [.github/workflows/daily-update.yml](.github/workflows/daily-update.yml).

---

## Security

- **Never commit your HubSpot private app token** to version control.
- `.env` is listed in `.gitignore` and will not be committed.
- In production, keep the token only in **GitHub Secrets** (for GitHub Actions) or in a local `.env` file (for local runs).
- Rotate the token in HubSpot if you suspect it has been exposed.
