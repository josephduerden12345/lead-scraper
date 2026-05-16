import argparse
import csv
import json
import logging
import math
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
NEARBY_URL = "https://maps.googleapis.com/maps/api/place/nearbysearch/json"
DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

MILES_TO_METERS = 1609.34

# Email regex pattern
EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
)

# Junk emails to filter out (generic/useless ones)
JUNK_EMAIL_DOMAINS = {
    "example.com", "sentry.io", "wixpress.com", "googleapis.com",
    "squarespace.com", "wordpress.com", "wpengine.com", "godaddy.com",
    "cloudflare.com",
}
JUNK_EMAIL_PREFIXES = {
    "noreply", "no-reply", "donotreply", "mailer-daemon", "postmaster",
    "webmaster", "hostmaster", "abuse",
}

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("lead-scraper")


def geocode_address(address):
    """Convert an address to lat/lng using Places Text Search (no Geocoding API needed)."""
    log.info(f"Geocoding address via Places Text Search: {address}")
    params = {
        "query": address,
        "key": API_KEY,
    }
    log.debug(f"  Request URL: {TEXTSEARCH_URL}")
    log.debug(f"  Params: { {k: v for k, v in params.items() if k != 'key'} }")

    resp = requests.get(TEXTSEARCH_URL, params=params)
    log.info(f"  HTTP status: {resp.status_code}")

    data = resp.json()
    log.info(f"  API status: {data.get('status')}")

    if data["status"] != "OK":
        log.error(f"  Geocoding failed: {data['status']}")
        if "error_message" in data:
            log.error(f"  Error: {data['error_message']}")
        log.error(f"  Full response: {json.dumps(data, indent=2)}")
        sys.exit(1)

    if not data.get("results"):
        log.error("  No results returned for this address.")
        sys.exit(1)

    location = data["results"][0]["geometry"]["location"]
    name = data["results"][0].get("name", "Unknown")
    formatted = data["results"][0].get("formatted_address", address)
    log.info(f"  Resolved: {name} — {formatted}")
    log.info(f"  Coordinates: {location['lat']}, {location['lng']}")
    return location["lat"], location["lng"]


def build_grid(center_lat, center_lng, radius_miles):
    """Break the search area into a grid of smaller circles for better coverage."""
    if radius_miles <= 5:
        cell_miles = 1.0
    elif radius_miles <= 15:
        cell_miles = 2.0
    else:
        cell_miles = 3.0

    cell_radius_meters = cell_miles * MILES_TO_METERS
    step_meters = cell_radius_meters * 1.5
    radius_meters = radius_miles * MILES_TO_METERS

    steps = math.ceil(radius_meters / step_meters)

    grid_points = []
    for dx in range(-steps, steps + 1):
        for dy in range(-steps, steps + 1):
            offset_x = dx * step_meters
            offset_y = dy * step_meters

            dist = math.sqrt(offset_x ** 2 + offset_y ** 2)
            if dist > radius_meters + cell_radius_meters:
                continue

            lat_offset = offset_y / 111_320
            lng_offset = offset_x / (111_320 * math.cos(math.radians(center_lat)))

            grid_points.append((
                center_lat + lat_offset,
                center_lng + lng_offset,
                cell_radius_meters,
            ))

    log.info(f"Grid: {len(grid_points)} cells, cell radius: {cell_miles} mi ({int(cell_radius_meters)} m)")
    return grid_points


def search_nearby(lat, lng, radius_meters, place_type):
    """Search for businesses near a point. Follows pagination for up to 60 results."""
    results = []
    params = {
        "location": f"{lat},{lng}",
        "radius": int(radius_meters),
        "type": place_type,
        "key": API_KEY,
    }
    page = 1

    while True:
        resp = requests.get(NEARBY_URL, params=params)
        data = resp.json()

        if data["status"] not in ("OK", "ZERO_RESULTS"):
            log.warning(f"    Nearby search error (page {page}): {data['status']}")
            if "error_message" in data:
                log.warning(f"      {data['error_message']}")
            break

        page_results = data.get("results", [])
        results.extend(page_results)
        log.debug(f"    Page {page}: {len(page_results)} results")

        next_token = data.get("next_page_token")
        if not next_token:
            break

        time.sleep(2)
        params = {"pagetoken": next_token, "key": API_KEY}
        page += 1

    return results


def get_place_details(place_id):
    """Get details for a place, specifically checking for a website."""
    resp = requests.get(DETAILS_URL, params={
        "place_id": place_id,
        "fields": "name,formatted_address,formatted_phone_number,website,url,rating,user_ratings_total,types,business_status",
        "key": API_KEY,
    })
    data = resp.json()

    if data["status"] != "OK":
        log.debug(f"    Details failed for {place_id}: {data['status']}")
        return None
    return data.get("result")


def is_junk_email(email):
    """Filter out generic/useless email addresses."""
    email_lower = email.lower()
    prefix = email_lower.split("@")[0]
    domain = email_lower.split("@")[1]

    if domain in JUNK_EMAIL_DOMAINS:
        return True
    if prefix in JUNK_EMAIL_PREFIXES:
        return True
    # Filter out image file references that look like emails
    if any(email_lower.endswith(ext) for ext in [".png", ".jpg", ".gif", ".svg", ".webp"]):
        return True
    return False


def scrape_emails_from_url(url):
    """Visit a URL and extract email addresses from the page."""
    emails = set()
    try:
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        }
        resp = requests.get(url, headers=headers, timeout=10, allow_redirects=True)
        if resp.status_code != 200:
            log.debug(f"    HTTP {resp.status_code} for {url}")
            return emails

        html = resp.text

        # Find all email addresses in the page
        found = EMAIL_PATTERN.findall(html)
        for email in found:
            if not is_junk_email(email):
                emails.add(email.lower())

        # Also try common contact/about pages if we're on the homepage
        parsed = urlparse(url)
        if parsed.path in ("", "/", "/index.html", "/index.php"):
            contact_paths = ["/contact", "/contact-us", "/about", "/about-us"]
            for path in contact_paths:
                try:
                    contact_url = urljoin(url, path)
                    cresp = requests.get(contact_url, headers=headers, timeout=8, allow_redirects=True)
                    if cresp.status_code == 200:
                        found = EMAIL_PATTERN.findall(cresp.text)
                        for email in found:
                            if not is_junk_email(email):
                                emails.add(email.lower())
                except Exception:
                    continue
                time.sleep(0.2)

    except requests.exceptions.Timeout:
        log.debug(f"    Timeout for {url}")
    except requests.exceptions.ConnectionError:
        log.debug(f"    Connection error for {url}")
    except Exception as e:
        log.debug(f"    Error scraping {url}: {e}")

    return emails


# ── Mode: leads (find businesses WITHOUT websites) ──────────────

def run_leads_scraper(address, radius_miles, business_types):
    """Find businesses without websites."""
    print(f"\n{'=' * 60}")
    print(f"  Lead Scraper — No Website Mode")
    print(f"{'=' * 60}")
    print(f"  Address: {address}")
    print(f"  Radius:  {radius_miles} miles")
    print(f"  Types:   {', '.join(business_types)}")
    print(f"{'=' * 60}\n")

    log.info("[1/5] Geocoding address...")
    center_lat, center_lng = geocode_address(address)

    log.info("[2/5] Building search grid...")
    grid = build_grid(center_lat, center_lng, radius_miles)

    log.info("[3/5] Searching for businesses...")
    all_places = {}

    for btype in business_types:
        log.info(f"  Searching type: {btype}")
        type_new = 0
        for i, (lat, lng, cell_radius) in enumerate(grid):
            results = search_nearby(lat, lng, cell_radius, btype)
            new_count = 0
            for place in results:
                pid = place["place_id"]
                if pid not in all_places:
                    all_places[pid] = place
                    new_count += 1
            type_new += new_count
            if new_count > 0:
                log.info(f"    Cell {i + 1}/{len(grid)}: +{new_count} new (running total: {len(all_places)})")
            time.sleep(0.1)
        log.info(f"  Finished '{btype}': {type_new} new businesses found")

    log.info(f"  Total unique businesses: {len(all_places)}")

    if not all_places:
        log.warning("No businesses found. Try a larger radius or different business type.")
        return

    log.info(f"[4/5] Checking {len(all_places)} businesses for websites...")
    leads = []
    has_website = 0
    no_details = 0
    checked = 0
    total = len(all_places)

    for place_id, basic_info in all_places.items():
        checked += 1
        if checked % 25 == 0 or checked == total:
            log.info(f"  Progress: {checked}/{total} checked | {len(leads)} leads so far")

        details = get_place_details(place_id)
        if details is None:
            no_details += 1
            continue

        if details.get("business_status") == "CLOSED_PERMANENTLY":
            continue

        if details.get("website"):
            has_website += 1
            continue

        leads.append({
            "Business Name": details.get("name", "N/A"),
            "Address": details.get("formatted_address", "N/A"),
            "Phone": details.get("formatted_phone_number", "N/A"),
            "Category": ", ".join(
                t.replace("_", " ").title()
                for t in details.get("types", [])[:3]
            ),
            "Rating": details.get("rating", "N/A"),
            "Total Reviews": details.get("user_ratings_total", "N/A"),
            "Google Maps URL": details.get("url", "N/A"),
        })

        time.sleep(0.1)

    log.info(f"[5/5] Exporting results...")
    log.info(f"  Summary:")
    log.info(f"    Total businesses checked: {total}")
    log.info(f"    Have a website:           {has_website}")
    log.info(f"    NO website (leads):       {len(leads)}")
    log.info(f"    Details unavailable:       {no_details}")

    if not leads:
        log.info("All businesses in this area already have websites. No leads to export.")
        return

    leads.sort(key=lambda x: x["Business Name"])

    os.makedirs("leads", exist_ok=True)
    safe_address = "".join(c if c.isalnum() or c in " -" else "" for c in address)
    safe_address = safe_address.strip().replace(" ", "_")[:50]
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    filename = f"leads/{safe_address}_{radius_miles}mi_{timestamp}.csv"

    fieldnames = [
        "Business Name", "Address", "Phone", "Category",
        "Rating", "Total Reviews", "Google Maps URL",
    ]

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(leads)

    log.info(f"  Saved to: {filename}")
    print(f"\n{'=' * 60}")
    print(f"  Done! Found {len(leads)} leads without websites.")
    print(f"  CSV: {filename}")
    print(f"{'=' * 60}\n")


# ── Mode: emails (find emails for ALL businesses) ───────────────

def run_email_scraper(address, radius_miles, business_types):
    """Find all businesses and scrape their websites for email addresses."""
    print(f"\n{'=' * 60}")
    print(f"  Lead Scraper — Email Mode")
    print(f"{'=' * 60}")
    print(f"  Address: {address}")
    print(f"  Radius:  {radius_miles} miles")
    print(f"  Types:   {', '.join(business_types)}")
    print(f"{'=' * 60}\n")

    # Step 1: Geocode
    log.info("[1/6] Geocoding address...")
    center_lat, center_lng = geocode_address(address)

    # Step 2: Build grid
    log.info("[2/6] Building search grid...")
    grid = build_grid(center_lat, center_lng, radius_miles)

    # Step 3: Search for businesses
    log.info("[3/6] Searching for businesses...")
    all_places = {}

    for btype in business_types:
        log.info(f"  Searching type: {btype}")
        type_new = 0
        for i, (lat, lng, cell_radius) in enumerate(grid):
            results = search_nearby(lat, lng, cell_radius, btype)
            new_count = 0
            for place in results:
                pid = place["place_id"]
                if pid not in all_places:
                    all_places[pid] = place
                    new_count += 1
            type_new += new_count
            if new_count > 0:
                log.info(f"    Cell {i + 1}/{len(grid)}: +{new_count} new (running total: {len(all_places)})")
            time.sleep(0.1)
        log.info(f"  Finished '{btype}': {type_new} new businesses found")

    log.info(f"  Total unique businesses: {len(all_places)}")

    if not all_places:
        log.warning("No businesses found. Try a larger radius or different business type.")
        return

    # Step 4: Get details for all businesses
    log.info(f"[4/6] Getting details for {len(all_places)} businesses...")
    businesses_with_sites = []
    no_website = 0
    no_details = 0
    checked = 0
    total = len(all_places)

    for place_id, basic_info in all_places.items():
        checked += 1
        if checked % 25 == 0 or checked == total:
            log.info(f"  Progress: {checked}/{total} checked | {len(businesses_with_sites)} have websites")

        details = get_place_details(place_id)
        if details is None:
            no_details += 1
            continue

        if details.get("business_status") == "CLOSED_PERMANENTLY":
            continue

        website = details.get("website")
        if not website:
            no_website += 1
            continue

        businesses_with_sites.append({
            "name": details.get("name", "N/A"),
            "address": details.get("formatted_address", "N/A"),
            "phone": details.get("formatted_phone_number", "N/A"),
            "category": ", ".join(
                t.replace("_", " ").title()
                for t in details.get("types", [])[:3]
            ),
            "rating": details.get("rating", "N/A"),
            "reviews": details.get("user_ratings_total", "N/A"),
            "website": website,
            "maps_url": details.get("url", "N/A"),
        })

        time.sleep(0.1)

    log.info(f"  Businesses with websites: {len(businesses_with_sites)}")
    log.info(f"  Businesses without websites: {no_website}")
    log.info(f"  Details unavailable: {no_details}")

    if not businesses_with_sites:
        log.info("No businesses with websites found. Cannot scrape emails.")
        return

    # Step 5: Scrape websites for emails
    log.info(f"[5/6] Scraping {len(businesses_with_sites)} websites for emails...")
    results = []
    emails_found_total = 0
    scraped = 0
    total_sites = len(businesses_with_sites)

    for biz in businesses_with_sites:
        scraped += 1
        if scraped % 10 == 0 or scraped == total_sites:
            log.info(f"  Progress: {scraped}/{total_sites} scraped | {emails_found_total} emails found so far")

        emails = scrape_emails_from_url(biz["website"])

        email_str = "; ".join(sorted(emails)) if emails else "N/A"
        emails_found_total += len(emails)

        if emails:
            log.debug(f"    {biz['name']}: {email_str}")

        results.append({
            "Business Name": biz["name"],
            "Address": biz["address"],
            "Phone": biz["phone"],
            "Category": biz["category"],
            "Website": biz["website"],
            "Email(s)": email_str,
            "Rating": biz["rating"],
            "Total Reviews": biz["reviews"],
            "Google Maps URL": biz["maps_url"],
        })

        time.sleep(0.3)

    # Step 6: Export
    log.info(f"[6/6] Exporting results...")

    # Split into two lists: with emails and without
    with_emails = [r for r in results if r["Email(s)"] != "N/A"]
    without_emails = [r for r in results if r["Email(s)"] == "N/A"]

    log.info(f"  Summary:")
    log.info(f"    Total websites scraped:    {len(results)}")
    log.info(f"    Businesses WITH email:     {len(with_emails)}")
    log.info(f"    Businesses WITHOUT email:  {len(without_emails)}")
    log.info(f"    Total emails found:        {emails_found_total}")

    results.sort(key=lambda x: (x["Email(s)"] == "N/A", x["Business Name"]))

    os.makedirs("leads", exist_ok=True)
    safe_address = "".join(c if c.isalnum() or c in " -" else "" for c in address)
    safe_address = safe_address.strip().replace(" ", "_")[:50]
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    filename = f"leads/{safe_address}_{radius_miles}mi_emails_{timestamp}.csv"

    fieldnames = [
        "Business Name", "Address", "Phone", "Category",
        "Website", "Email(s)", "Rating", "Total Reviews", "Google Maps URL",
    ]

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    log.info(f"  Saved to: {filename}")
    print(f"\n{'=' * 60}")
    print(f"  Done! Scraped {len(results)} businesses.")
    print(f"  Found emails for {len(with_emails)} of them.")
    print(f"  CSV: {filename}")
    print(f"{'=' * 60}\n")


# ── CLI ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Find local businesses without websites or scrape emails — lead generation tool."
    )
    parser.add_argument(
        "--address",
        required=True,
        help='Center address to search from (e.g., "123 Main St, Dallas, TX")',
    )
    parser.add_argument(
        "--radius",
        type=float,
        required=True,
        help="Search radius in miles (e.g., 10)",
    )
    parser.add_argument(
        "--types",
        required=True,
        help='Comma-separated business types (e.g., "restaurant,plumber,dentist")',
    )
    parser.add_argument(
        "--mode",
        choices=["leads", "emails"],
        default="leads",
        help='"leads" = businesses without websites (default). "emails" = scrape emails from all businesses.',
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging for more detail",
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger("lead-scraper").setLevel(logging.DEBUG)

    if not API_KEY or API_KEY == "your_api_key_here":
        log.error("No API key found.")
        log.error("1. Copy .env.example to .env")
        log.error("2. Replace 'your_api_key_here' with your Google API key")
        sys.exit(1)

    log.info(f"API key loaded: {API_KEY[:10]}...{API_KEY[-4:]}")
    log.info(f"Mode: {args.mode}")

    # Quick API connectivity check
    log.info("Testing API connectivity...")
    test_resp = requests.get(TEXTSEARCH_URL, params={"query": "test", "key": API_KEY})
    test_data = test_resp.json()
    if test_data["status"] in ("REQUEST_DENIED", "OVER_QUERY_LIMIT"):
        log.error(f"API check failed: {test_data['status']}")
        if "error_message" in test_data:
            log.error(f"  {test_data['error_message']}")
        log.error("Check that Places API is enabled and billing is active on your Google Cloud project.")
        sys.exit(1)
    log.info("  API connection OK")

    business_types = [t.strip() for t in args.types.split(",")]

    if args.mode == "leads":
        run_leads_scraper(args.address, args.radius, business_types)
    elif args.mode == "emails":
        run_email_scraper(args.address, args.radius, business_types)


if __name__ == "__main__":
    main()
