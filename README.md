# Lead Scraper

Find local businesses that don't have a website — perfect for lead generation.

## Setup

### 1. Get a Google API Key

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or use an existing one)
3. Enable these two APIs:
   - **Places API** — search for "Places API" in the API Library
   - **Geocoding API** — search for "Geocoding API" in the API Library
4. Go to **Credentials** → **Create Credentials** → **API Key**
5. Copy the key

### 2. Configure

```bash
cd lead-scraper
cp .env.example .env
```

Open `.env` and paste your API key:

```
GOOGLE_API_KEY=AIzaSy...your_key_here
```

### 3. Install Dependencies

```bash
pip install requests python-dotenv
```

## Usage

```bash
python scraper.py --address "123 Main St, Dallas, TX" --radius 10 --types "plumber"
```

### Options

| Flag        | Description                              | Example                          |
|-------------|------------------------------------------|----------------------------------|
| `--address` | Center point for your search             | `"123 Main St, Dallas, TX"`     |
| `--radius`  | Search radius in miles                   | `10`                             |
| `--types`   | Comma-separated Google Place types       | `"restaurant,plumber,dentist"`   |

### Common Business Types

| Type               | What it finds                    |
|--------------------|----------------------------------|
| `restaurant`       | Restaurants                      |
| `plumber`          | Plumbers                         |
| `electrician`      | Electricians                     |
| `dentist`          | Dental offices                   |
| `lawyer`           | Law firms                        |
| `accounting`       | Accountants                      |
| `car_repair`       | Auto shops                       |
| `beauty_salon`     | Salons                           |
| `gym`              | Gyms & fitness                   |
| `real_estate_agency` | Realtors                       |
| `veterinary_care`  | Vets                             |
| `roofing_contractor` | Roofers                        |
| `general_contractor` | General contractors             |
| `locksmith`        | Locksmiths                       |
| `moving_company`   | Movers                           |
| `painter`          | Painters                         |
| `pet_store`        | Pet stores                       |
| `pharmacy`         | Pharmacies                       |
| `bakery`           | Bakeries                         |
| `florist`          | Flower shops                     |

Full list: [Google Place Types](https://developers.google.com/maps/documentation/places/web-service/supported_types)

## Output

Results are saved to `leads/` as CSV files. Example:

```
leads/123_Main_St_Dallas_TX_10mi.csv
```

Each row contains:
- Business Name
- Address
- Phone
- Category
- Rating
- Total Reviews
- Google Maps URL

## Cost Estimate

Google gives **$200/month free credit** for Maps APIs.

| Radius | Types | Estimated Cost |
|--------|-------|---------------|
| 5 mi   | 1     | ~$1-2         |
| 10 mi  | 1     | ~$2-5         |
| 25 mi  | 3     | ~$10-20       |

Costs depend on how many businesses are in the area.
