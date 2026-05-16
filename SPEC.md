# Lead Scraper Tool — Specification

## Purpose
Find local businesses that don't have a website listed on Google, so you can reach out and offer web design/development services.

## Inputs
| Parameter      | Example                        | Required |
|----------------|--------------------------------|----------|
| Address        | "123 Main St, Dallas, TX"      | Yes      |
| Radius         | 25 (miles)                     | Yes      |
| Business Types | "restaurant,plumber,dentist"   | Yes      |
| API Key        | stored in `.env` file          | Yes      |

## Output
A CSV file (`leads.csv`) with the following columns:

| Column         | Description                          |
|----------------|--------------------------------------|
| Business Name  | Name of the business                 |
| Address        | Full street address                  |
| Phone          | Phone number (if available)          |
| Category       | Business type/category               |
| Rating         | Google rating (1-5 stars)            |
| Total Reviews  | Number of Google reviews             |
| Google Maps URL| Direct link to their Google listing  |

## How It Works

### Step 1: Geocode the Address
- Use Google Geocoding API to convert the input address into latitude/longitude coordinates.

### Step 2: Grid Search
- Google Places Nearby Search API returns a max of 60 results per query.
- To get better coverage, break the search radius into a grid of smaller overlapping circles.
- Grid cell size depends on the radius:
  - Radius <= 5 miles: 1-mile grid cells
  - Radius <= 15 miles: 2-mile grid cells
  - Radius > 15 miles: 3-mile grid cells

### Step 3: Search for Businesses
- For each grid cell center, call the Places Nearby Search API with:
  - Location (lat/lng of grid cell center)
  - Radius (grid cell radius in meters)
  - Type filter (the business type)
- Collect all results, following `next_page_token` pagination (up to 3 pages / 60 results per cell).

### Step 4: Get Details & Filter
- For each unique business found, call the Place Details API to check if a `website` field exists.
- Keep only businesses that have **no website**.

### Step 5: Deduplicate & Export
- Deduplicate by Google `place_id` (same business won't appear twice).
- Sort alphabetically by business name.
- Export to `leads.csv` in the output directory.

## Tech Stack
- **Language:** Python 3
- **Dependencies:** `requests`, `python-dotenv`
- **Config:** `.env` file for API key
- **Entry point:** `python scraper.py`

## Google APIs Required
Both are enabled in the Google Cloud Console under the same project:
1. **Places API** (Nearby Search + Place Details)
2. **Geocoding API**

## Rate Limiting & Cost
- The script will include a small delay between API calls to stay within rate limits.
- Google gives $200/month free credit for Maps APIs.
- Estimated cost per run:
  - Geocoding: ~$0.005 per request
  - Nearby Search: ~$0.032 per request
  - Place Details: ~$0.017 per request (using field masks to reduce cost)
- A 10-mile radius search for one business type ≈ $2-5 depending on density.

## File Structure
```
lead-scraper/
  SPEC.md          # This file
  scraper.py       # Main script
  .env.example     # Template for API key
  .gitignore       # Ignores .env and output files
  leads/           # Output directory for CSV files
```

## Usage
```bash
# Install dependencies
pip install requests python-dotenv

# Copy and fill in your API key
cp .env.example .env

# Run the scraper
python scraper.py --address "123 Main St, Dallas, TX" --radius 10 --types "plumber,dentist,restaurant"
```

## Future Enhancements (not in v1)
- [ ] Search for email addresses on business social media pages
- [ ] Auto-generate outreach email templates
- [ ] Web UI for easier use
- [ ] Schedule recurring scans for new businesses
- [ ] Filter by minimum review count or rating
