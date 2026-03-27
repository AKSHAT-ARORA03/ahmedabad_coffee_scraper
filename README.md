# Ahmedabad Coffee Scraper

A professional Python scraper that discovers coffee shops in Ahmedabad, Gujarat and exports a research-ready CSV enriched with:

- core business details
- location coordinates
- menu highlights
- top review snippets
- top offer / promotion clues
- source provenance

The project uses a two-stage pipeline:

1. `Discovery`
   Resolves a curated Ahmedabad seed list first, then expands with OpenStreetMap Nominatim discovery.
2. `Enrichment`
   Mines public web search snippets for menu items, reviews, and offers using lightweight heuristics.

## Why this project is useful

This repository is designed for market research, lead generation, founder exploration, and local coffee landscape analysis. It is especially helpful when you want a structured CSV quickly without building a full maps crawler first.

## Features

- Clean CLI-based scraper
- CSV output that opens directly in Excel or Google Sheets
- Request caching in `.cache/` to reduce duplicate traffic
- Modular heuristics for menu extraction, offer detection, and review ranking
- UTF-8 CSV export for Indian locality names and menu text

## Project Structure

```text
.
|-- ahmedabad_coffee_scraper.py
|-- ahmedabad_coffee_shops.csv
|-- requirements.txt
`-- README.md
```

## Installation

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

Run with defaults:

```bash
python ahmedabad_coffee_scraper.py
```

Customize output size:

```bash
python ahmedabad_coffee_scraper.py --limit 15 --results-per-query 4
```

Force fresh network fetches:

```bash
python ahmedabad_coffee_scraper.py --refresh
```

Write to a custom CSV path:

```bash
python ahmedabad_coffee_scraper.py --output output/ahmedabad_coffee_shops.csv
```

## Included Output

The repository also includes `ahmedabad_coffee_shops.csv` as a ready-to-open sample snapshot so reviewers can inspect the structure immediately. Run the scraper again whenever you want a fresh CSV.

## Output Columns

- `name`
- `area`
- `address`
- `phone`
- `website`
- `osm_type`
- `latitude`
- `longitude`
- `menu_highlights`
- `top_reviews`
- `top_offers`
- `source_domains`
- `source_count`

## Data Notes

- Menu, review, and offer fields are best-effort signals derived from public search snippets.
- Some cafes may not expose menus, websites, or promotions publicly.
- OpenStreetMap coverage varies by location, so shop discovery is only as complete as available map data.

## Example Use Cases

- Build a local cafe directory for Ahmedabad
- Identify shops with premium offerings or strong ambience language
- Compare neighborhoods by coffee density
- Create downstream dashboards in Power BI, Excel, or Python notebooks

## Ethical Use

Please respect the terms of service and robots rules of any site you scrape beyond the search-snippet stage. This repository is a starting point for research workflows and should be extended responsibly.

## Next Ideas

- Add restaurant-site specific parsers for Zomato, Swiggy, Magicpin, or Tripadvisor
- Export Excel and JSON alongside CSV
- Add sentiment scoring for reviews
- Schedule daily refreshes and track changes over time
