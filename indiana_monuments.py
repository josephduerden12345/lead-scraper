"""
Find all monument/headstone/memorial companies across Indiana.
Scrapes emails from their websites and exports full details to CSV.
"""

import csv
import logging
import os
import re
import sys
import time
from urllib.parse import urljoin, urlparse

import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("GOOGLE_API_KEY")
TEXTSEARCH_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

# Search queries to cover all variations of monument/headstone businesses
SEARCH_QUERIES = [
    "monument company",
    "headstone company",
    "memorial monuments",
    "gravestone company",
    "tombstone company",
    "cemetery monuments",
    "memorial headstones",
    "granite monuments",
    "monument engraving",
]

# Grid of center points across Indiana for full state coverage
# Indiana: ~39.0-41.8 lat, ~-88.1 to -84.8 lng
INDIANA_GRID = [
    # Northern Indiana
    (41.6, -87.3, "Gary/NW Indiana"),
    (41.6, -86.2, "South Bend"),
    (41.6, -85.1, "Fort Wayne North"),
    (41.1, -87.3, "NW Central"),
    (41.1, -86.2, "Logansport area"),
    (41.1, -85.1, "Fort Wayne"),
    (41.1, -84.9, "NE Indiana"),
    # Central Indiana
    (40.5, -87.3, "Lafayette/W Central"),
    (40.5, -86.2, "Kokomo area"),
    (40.5, -85.1, "Muncie area"),
    (40.5, -84.9, "E Central"),
    (39.9, -87.3, "Terre Haute"),
    (39.9, -86.2, "Indianapolis"),
    (39.9, -85.1, "Rushville area"),
    (39.9, -84.9, "Richmond area"),
    # Southern Indiana
    (39.3, -87.3, "SW Indiana"),
    (39.3, -86.2, "Bloomington"),
    (39.3, -85.1, "Columbus area"),
    (39.3, -84.9, "SE Indiana"),
    (38.7, -87.5, "Evansville"),
    (38.7, -86.5, "Bedford area"),
    (38.7, -85.5, "New Albany area"),
    (38.3, -87.5, "SW Corner"),
    (38.3, -86.5, "S Central"),
    (38.3, -85.8, "Louisville border"),
]

# 30 mile radius per grid point (in meters)
SEARCH_RADIUS = 48280

# Email scraping
EMAIL_PATTERN = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
JUNK_DOMAINS = {
    "example.com", "sentry.io", "wixpress.com", "googleapis.com",
    "squarespace.com", "wordpress.com", "wpengine.com", "godaddy.com",
    "cloudflare.com", "w3.org", "schema.org", "gravatar.com",
    "facebook.com", "twitter.com", "instagram.com",
}
JUNK_PREFIXES = {
    "noreply", "no-reply", "donotreply", "mailer-daemon", "postmaster",
    "webmaster", "hostmaster", "abuse",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("monument-scraper")


def is_junk_email(email):
    email_lower = email.lower()
    prefix = email_lower.split("@")[0]
    domain = email_lower.split("@")[1]
    if domain in JUNK_DOMAINS:
        return True
    if prefix in JUNK_PREFIXES:
        return True
    if any(email_lower.endswith(ext) for ext in [".png", ".jpg", ".gif", ".svg", ".webp", ".css", ".js"]):
        return True
    return False


def scrape_emails_from_url(url):
    """Visit a URL and extract email addresses."""
    emails = set()
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }
        resp = requests.get(url, headers=headers, timeout=10, allow_redirects=True)
        if resp.status_code != 200:
            return emails

        html = resp.text
        found = EMAIL_PATTERN.findall(html)
        for email in found:
            if not is_junk_email(email):
                emails.add(email.lower())

        # Check contact/about pages
        parsed = urlparse(resp.url)  # use final URL after redirects
        if parsed.path in ("", "/", "/index.html", "/index.php", "/home"):
            for path in ["/contact", "/contact-us", "/about", "/about-us", "/contactus"]:
                try:
                    contact_url = f"{parsed.scheme}://{parsed.netloc}{path}"
                    cresp = requests.get(contact_url, headers=headers, timeout=8, allow_redirects=True)
                    if cresp.status_code == 200:
                        for email in EMAIL_PATTERN.findall(cresp.text):
                            if not is_junk_email(email):
                                emails.add(email.lower())
                except Exception:
                    continue
                time.sleep(0.2)

    except Exception as e:
        log.debug(f"    Error scraping {url}: {e}")

    return emails


def text_search(query, lat, lng, radius):
    """Search for businesses using text query + location bias."""
    results = []
    params = {
        "query": f"{query} Indiana",
        "location": f"{lat},{lng}",
        "radius": radius,
        "key": API_KEY,
    }

    while True:
        resp = requests.get(TEXTSEARCH_URL, params=params)
        data = resp.json()

        if data["status"] not in ("OK", "ZERO_RESULTS"):
            log.warning(f"    Text search error: {data['status']}")
            if "error_message" in data:
                log.warning(f"      {data['error_message']}")
            break

        results.extend(data.get("results", []))

        next_token = data.get("next_page_token")
        if not next_token:
            break

        time.sleep(2)
        params = {"pagetoken": next_token, "key": API_KEY}

    return results


def get_place_details(place_id):
    resp = requests.get(DETAILS_URL, params={
        "place_id": place_id,
        "fields": "name,formatted_address,formatted_phone_number,website,url,rating,user_ratings_total,types,business_status,opening_hours",
        "key": API_KEY,
    })
    data = resp.json()
    if data["status"] != "OK":
        return None
    return data.get("result")


def is_in_indiana(address):
    """Check if an address is in Indiana."""
    if not address:
        return False
    addr_upper = address.upper()
    return ", IN " in addr_upper or addr_upper.endswith(", IN") or "INDIANA" in addr_upper


def main():
    if not API_KEY or API_KEY == "your_api_key_here":
        log.error("No API key found. Set GOOGLE_API_KEY in .env")
        sys.exit(1)

    print(f"\n{'=' * 60}")
    print(f"  Monument Company Finder — Indiana")
    print(f"{'=' * 60}")
    print(f"  Searching all of Indiana for monument/headstone companies")
    print(f"  Grid points: {len(INDIANA_GRID)}")
    print(f"  Search queries: {len(SEARCH_QUERIES)}")
    print(f"{'=' * 60}\n")

    # Step 1: Search across all grid points with all queries
    log.info("[1/4] Searching for monument companies across Indiana...")
    all_places = {}  # place_id -> basic result

    total_searches = len(INDIANA_GRID) * len(SEARCH_QUERIES)
    search_num = 0

    for lat, lng, area_name in INDIANA_GRID:
        for query in SEARCH_QUERIES:
            search_num += 1
            results = text_search(query, lat, lng, SEARCH_RADIUS)

            new_count = 0
            for place in results:
                pid = place["place_id"]
                if pid not in all_places:
                    # Quick check: is it in Indiana based on formatted_address?
                    addr = place.get("formatted_address", "")
                    if is_in_indiana(addr):
                        all_places[pid] = place
                        new_count += 1

            if new_count > 0:
                log.info(f"  [{search_num}/{total_searches}] {area_name} — \"{query}\": +{new_count} new (total: {len(all_places)})")

            time.sleep(0.15)

    log.info(f"  Total unique Indiana businesses found: {len(all_places)}")

    if not all_places:
        log.warning("No businesses found.")
        return

    # Step 2: Get full details for each business
    log.info(f"\n[2/4] Getting details for {len(all_places)} businesses...")
    businesses = []
    checked = 0
    total = len(all_places)

    for place_id, basic_info in all_places.items():
        checked += 1
        if checked % 10 == 0 or checked == total:
            log.info(f"  Progress: {checked}/{total}")

        details = get_place_details(place_id)
        if details is None:
            continue

        if details.get("business_status") == "CLOSED_PERMANENTLY":
            log.debug(f"    Skipping closed: {details.get('name')}")
            continue

        # Double-check Indiana
        addr = details.get("formatted_address", "")
        if not is_in_indiana(addr):
            continue

        businesses.append(details)
        time.sleep(0.1)

    log.info(f"  Valid Indiana businesses: {len(businesses)}")

    # Step 3: Scrape websites for emails
    log.info(f"\n[3/4] Scraping websites for emails...")
    results = []
    emails_found = 0
    sites_scraped = 0
    no_website_count = 0

    for i, biz in enumerate(businesses):
        if (i + 1) % 10 == 0 or (i + 1) == len(businesses):
            log.info(f"  Progress: {i + 1}/{len(businesses)} | {emails_found} emails found")

        website = biz.get("website", "")
        email_str = "N/A"

        if website:
            sites_scraped += 1
            emails = scrape_emails_from_url(website)
            if emails:
                email_str = "; ".join(sorted(emails))
                emails_found += len(emails)
            time.sleep(0.3)
        else:
            no_website_count += 1

        results.append({
            "Business Name": biz.get("name", "N/A"),
            "Address": biz.get("formatted_address", "N/A"),
            "Phone": biz.get("formatted_phone_number", "N/A"),
            "Website": website or "N/A",
            "Email(s)": email_str,
            "Category": ", ".join(
                t.replace("_", " ").title()
                for t in biz.get("types", [])[:3]
            ),
            "Rating": biz.get("rating", "N/A"),
            "Total Reviews": biz.get("user_ratings_total", "N/A"),
            "Google Maps URL": biz.get("url", "N/A"),
        })

    # Step 4: Export
    log.info(f"\n[4/4] Exporting results...")
    log.info(f"  Summary:")
    log.info(f"    Total businesses:        {len(results)}")
    log.info(f"    Have a website:          {sites_scraped}")
    log.info(f"    No website:              {no_website_count}")
    log.info(f"    Emails found:            {emails_found}")

    # Sort: businesses with emails first, then with website, then the rest
    def sort_key(r):
        has_email = 0 if r["Email(s)"] != "N/A" else 1
        has_site = 0 if r["Website"] != "N/A" else 1
        return (has_email, has_site, r["Business Name"])

    results.sort(key=sort_key)

    os.makedirs("leads", exist_ok=True)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    filename = f"leads/indiana_monument_companies_{timestamp}.csv"

    fieldnames = [
        "Business Name", "Address", "Phone", "Website",
        "Email(s)", "Category", "Rating", "Total Reviews", "Google Maps URL",
    ]

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    log.info(f"  Saved to: {filename}")
    print(f"\n{'=' * 60}")
    print(f"  Done!")
    print(f"  Found {len(results)} monument companies in Indiana")
    print(f"  {emails_found} email addresses scraped")
    print(f"  CSV: {filename}")
    print(f"{'=' * 60}\n")


if __name__ == "__main__":
    main()
