/**
 * Cloudflare Worker: HubSpot real-time days_since_last_visit updater
 *
 * Receives a HubSpot webhook whenever last_visit_date changes on a contact,
 * calculates the number of days since that date, and immediately writes both
 * days_since_last_visit and last_visit_status for that single contact.
 */

const DATE_PROPERTY = "last_visit_date";
const DAYS_PROPERTY = "days_since_last_visit";
const STATUS_PROPERTY = "last_visit_status";
const HUBSPOT_API_BASE = "https://api.hubapi.com";

function parseHubSpotDate(value) {
  if (!value) return null;

  const str = String(value).trim();

  // Numeric ms timestamp
  if (/^\d{13,}$/.test(str)) {
    const d = new Date(parseInt(str));
    return isNaN(d.getTime()) ? null : d;
  }

  // YYYY-MM-DD or ISO string
  const d = new Date(str.length === 10 ? str + "T00:00:00Z" : str);
  return isNaN(d.getTime()) ? null : d;
}

function getStatusFromDays(days) {
  if (!Number.isFinite(days) || days < 0) return null;
  if (days <= 30) return "Recent";
  if (days <= 60) return "Needs follow-up";
  return "Overdue";
}

function calculateDaysSince(visitDate) {
  const todayUTC = Date.UTC(
    new Date().getUTCFullYear(),
    new Date().getUTCMonth(),
    new Date().getUTCDate()
  );
  const visitUTC = Date.UTC(
    visitDate.getUTCFullYear(),
    visitDate.getUTCMonth(),
    visitDate.getUTCDate()
  );
  return Math.floor((todayUTC - visitUTC) / (1000 * 60 * 60 * 24));
}

async function updateContact(contactId, daysSince, status, token) {
  const url = `${HUBSPOT_API_BASE}/crm/v3/objects/contacts/${contactId}`;
  const properties = { [DAYS_PROPERTY]: String(daysSince) };
  if (status) properties[STATUS_PROPERTY] = status;

  const res = await fetch(url, {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${token}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ properties }),
  });

  if (!res.ok) {
    const text = await res.text();
    throw new Error(`HubSpot ${res.status}: ${text}`);
  }
}

export default {
  async fetch(request, env) {
    if (request.method !== "POST") {
      return new Response("Method not allowed", { status: 405 });
    }

    const token = env.HUBSPOT_ACCESS_TOKEN;
    if (!token) {
      console.error("HUBSPOT_ACCESS_TOKEN secret is not set");
      return new Response("Server configuration error", { status: 500 });
    }

    let events;
    try {
      events = await request.json();
      if (!Array.isArray(events)) events = [events];
    } catch {
      return new Response("Invalid JSON body", { status: 400 });
    }

    const results = [];

    for (const event of events) {
      const { objectId, propertyName, propertyValue } = event;

      if (propertyName !== DATE_PROPERTY) continue;

      const contactId = String(objectId);
      const visitDate = parseHubSpotDate(propertyValue);

      if (!visitDate) {
        console.warn(`Contact ${contactId}: unparseable date "${propertyValue}" - skipped`);
        results.push({ contactId, status: "invalid_date" });
        continue;
      }

      const daysSince = calculateDaysSince(visitDate);
      const visitStatus = getStatusFromDays(daysSince);

      try {
        await updateContact(contactId, daysSince, visitStatus, token);
        console.log(`Contact ${contactId}: ${daysSince} days -> ${visitStatus}`);
        results.push({ contactId, status: "updated", daysSince, visitStatus });
      } catch (err) {
        console.error(`Contact ${contactId}: ${err.message}`);
        results.push({ contactId, status: "error", error: err.message });
      }
    }

    return new Response(
      JSON.stringify({ processed: results.length, results }),
      { status: 200, headers: { "Content-Type": "application/json" } }
    );
  },
};
