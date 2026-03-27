"""
Ahmedabad coffee shop scraper.

This script discovers coffee shops and cafes in Ahmedabad, Gujarat using
OpenStreetMap's Nominatim search endpoint, then enriches each shop with
menu hints, review snippets, and offer signals mined from public web
search result snippets.

The exported CSV is designed for business research rather than legal or
platform-grade review replication, so every derived field is marked as a
best-effort heuristic.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup


USER_AGENT = "ahmedabad-coffee-scraper/2.0 (+research project)"
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"}
CACHE_DIR = Path(".cache")
DEFAULT_OUTPUT = Path("ahmedabad_coffee_shops.csv")

DISCOVERY_QUERIES = [
    "coffee shop Ahmedabad Gujarat India",
    "cafe Ahmedabad Gujarat India",
    "specialty coffee Ahmedabad Gujarat India",
    "coffee roasters Ahmedabad Gujarat India",
]

SEED_SHOPS = [
    {"name": "Kaffa Coffee Roasters", "area": "Ambawadi", "address_hint": "IIM Road Ambawadi Ahmedabad"},
    {"name": "Sip Of Hope - The Coffee House", "area": "Bodakdev", "address_hint": "Judges Bungalow Road Bodakdev Ahmedabad"},
    {"name": "Koffee Stories Cafe", "area": "Navrangpura", "address_hint": "CG Road Navrangpura Ahmedabad"},
    {"name": "The Project Cafe", "area": "Ambawadi", "address_hint": "Ambawadi Ahmedabad"},
    {"name": "Turquoise Villa Bistro Cafe", "area": "Ambawadi", "address_hint": "IIM Atira Road Ambawadi Ahmedabad"},
    {"name": "Coffee By Di Bella", "area": "Navrangpura", "address_hint": "Xavier College Corner Navrangpura Ahmedabad"},
    {"name": "The Messy Door Cafe", "area": "Navrangpura", "address_hint": "HL College Road Navrangpura Ahmedabad"},
    {"name": "Roastery Cultur", "area": "Bodakdev", "address_hint": "Judges Bungalow Road Bodakdev Ahmedabad"},
    {"name": "Coffee Stand CG Road", "area": "Navrangpura", "address_hint": "CG Road Navrangpura Ahmedabad"},
    {"name": "Nothing Before Coffee", "area": "Navrangpura", "address_hint": "Navrangpura Ahmedabad"},
    {"name": "The Gourmet LAB", "area": "Ambli Road", "address_hint": "Ambli Road Ahmedabad"},
    {"name": "GAG Coffee Co", "area": "HL College Road", "address_hint": "HL College Road Ahmedabad"},
    {"name": "Mainline Coffee", "area": "Vijay Cross Road", "address_hint": "Vijay Cross Road Ahmedabad"},
    {"name": "Cafe Native Stories", "area": "Thaltej", "address_hint": "Thaltej Ahmedabad"},
    {"name": "Machaan Rooftop Cafe", "area": "Thaltej", "address_hint": "Thaltej Ahmedabad"},
]

SEARCH_QUERIES = {
    "menu": '"{name}" Ahmedabad menu coffee food',
    "reviews": '"{name}" Ahmedabad reviews coffee cafe',
    "offers": '"{name}" Ahmedabad offers discounts cafe Ahmedabad',
}

MENU_KEYWORDS = {
    "espresso",
    "americano",
    "latte",
    "cappuccino",
    "mocha",
    "affogato",
    "macchiato",
    "flat white",
    "cold brew",
    "pour over",
    "manual brew",
    "french press",
    "aeropress",
    "filter coffee",
    "spanish latte",
    "biscoff frappe",
    "frappe",
    "hot chocolate",
    "croissant",
    "cheesecake",
    "sandwich",
    "pizza",
    "pasta",
    "toast",
    "brownie",
    "bagel",
    "burger",
    "tiramisu",
    "ramen",
    "fondue",
    "wrap",
    "burrito",
    "shake",
    "tea",
}

OFFER_PATTERNS = [
    r"\b(?:flat|up to)\s*\d{1,3}%\s*off\b",
    r"\bbuy\s*1\s*get\s*1\b",
    r"\bbogo\b",
    r"\bhappy hour\b",
    r"\bcombo\b",
    r"\bdeal\b",
    r"\bdiscount\b",
    r"\boffer\b",
    r"\bcomplimentary\b",
    r"\bfree wifi\b",
    r"\bbrunch\b",
    r"\bweekend special(?:s)?\b",
]

REVIEW_HINT_WORDS = {
    "great",
    "good",
    "excellent",
    "amazing",
    "must try",
    "cozy",
    "ambience",
    "ambiance",
    "service",
    "staff",
    "worth",
    "overpriced",
    "calm",
    "friendly",
    "smooth",
    "rich",
    "fresh",
}


@dataclass
class SearchResult:
    title: str
    snippet: str
    url: str
    query_type: str

    @property
    def combined_text(self) -> str:
        return normalize_space(f"{self.title}. {self.snippet}")


@dataclass
class CoffeeShop:
    name: str
    address: str
    area: str
    latitude: float | None
    longitude: float | None
    phone: str
    website: str
    osm_type: str
    raw_tags: dict[str, str] = field(default_factory=dict)
    search_results: list[SearchResult] = field(default_factory=list)

    def as_row(self) -> dict[str, str]:
        menu_items = extract_menu_items(self.search_results)
        offers = extract_offers(self.search_results)
        review_quotes = extract_top_reviews(self.search_results)
        source_domains = sorted({extract_domain(item.url) for item in self.search_results if item.url})

        return {
            "name": self.name,
            "area": self.area,
            "address": self.address,
            "phone": self.phone or "Not listed",
            "website": self.website or "",
            "osm_type": self.osm_type,
            "latitude": "" if self.latitude is None else f"{self.latitude:.6f}",
            "longitude": "" if self.longitude is None else f"{self.longitude:.6f}",
            "menu_highlights": " | ".join(menu_items) if menu_items else "No clear menu clues found",
            "top_reviews": " || ".join(review_quotes) if review_quotes else "No review snippets extracted",
            "top_offers": " | ".join(offers) if offers else "No explicit offers detected",
            "source_domains": " | ".join(source_domains),
            "source_count": str(len(self.search_results)),
        }


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()


def slugify(value: str) -> str:
    safe = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return safe or "shop"


def extract_domain(url: str) -> str:
    match = re.search(r"https?://(?:www\.)?([^/?#]+)", url)
    return match.group(1).lower() if match else ""


class CachedSession:
    def __init__(self, refresh: bool = False, delay_seconds: float = 1.0) -> None:
        self.refresh = refresh
        self.delay_seconds = delay_seconds
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        CACHE_DIR.mkdir(exist_ok=True)

    def get_json(self, url: str, params: dict[str, str]) -> list[dict] | dict:
        key = cache_key(url, params)
        cache_file = CACHE_DIR / f"{key}.json"
        if cache_file.exists() and not self.refresh:
            return json.loads(cache_file.read_text(encoding="utf-8"))

        response = self.session.get(url, params=params, timeout=40)
        response.raise_for_status()
        payload = response.json()
        cache_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        time.sleep(self.delay_seconds)
        return payload

    def get_text(self, url: str, params: dict[str, str] | None = None) -> str:
        key = cache_key(url, params or {})
        cache_file = CACHE_DIR / f"{key}.html"
        if cache_file.exists() and not self.refresh:
            return cache_file.read_text(encoding="utf-8")

        response = self.session.get(url, params=params, timeout=40)
        response.raise_for_status()
        text = response.text
        cache_file.write_text(text, encoding="utf-8")
        time.sleep(self.delay_seconds)
        return text


def cache_key(url: str, params: dict[str, str]) -> str:
    raw = json.dumps({"url": url, "params": params}, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def discover_shops(client: CachedSession, limit: int) -> list[CoffeeShop]:
    discovered: list[CoffeeShop] = []
    seen: set[str] = set()

    for seed in SEED_SHOPS:
        shop = resolve_seed_shop(client, seed)
        normalized = f"{shop.name.lower()}::{shop.area.lower()}"
        if normalized in seen:
            continue
        seen.add(normalized)
        discovered.append(shop)
        if len(discovered) >= limit:
            return discovered[:limit]

    for query in DISCOVERY_QUERIES:
        payload = client.get_json(
            "https://nominatim.openstreetmap.org/search",
            {
                "q": query,
                "format": "jsonv2",
                "addressdetails": "1",
                "extratags": "1",
                "namedetails": "1",
                "limit": str(max(limit * 2, 25)),
                "countrycodes": "in",
            },
        )

        for item in payload:
            if "Ahmedabad" not in item.get("display_name", ""):
                continue
            name = item.get("namedetails", {}).get("name") or item.get("name")
            if not name or len(name) < 3:
                continue
            normalized = f"{name.lower()}::{item.get('display_name', '').lower()}"
            if normalized in seen:
                continue
            shop = build_shop(item)
            if not looks_like_coffee_shop(shop):
                continue
            seen.add(normalized)
            discovered.append(shop)
            if len(discovered) >= limit:
                return discovered

    return discovered[:limit]


def resolve_seed_shop(client: CachedSession, seed: dict[str, str]) -> CoffeeShop:
    payload = client.get_json(
        "https://nominatim.openstreetmap.org/search",
        {
            "q": f"{seed['name']} {seed['address_hint']}",
            "format": "jsonv2",
            "addressdetails": "1",
            "extratags": "1",
            "namedetails": "1",
            "limit": "3",
            "countrycodes": "in",
        },
    )

    for item in payload:
        if "Ahmedabad" not in item.get("display_name", ""):
            continue
        return build_shop(item)

    return CoffeeShop(
        name=seed["name"],
        address=seed["address_hint"],
        area=seed["area"],
        latitude=None,
        longitude=None,
        phone="",
        website="",
        osm_type="seed",
        raw_tags={"seed": "manual"},
    )


def build_shop(item: dict) -> CoffeeShop:
    address_blob = item.get("address", {})
    area = first_non_empty(
        address_blob.get("suburb"),
        address_blob.get("neighbourhood"),
        address_blob.get("city_district"),
        address_blob.get("quarter"),
        address_blob.get("town"),
        "Ahmedabad",
    )
    tags = item.get("extratags", {}) or {}

    return CoffeeShop(
        name=normalize_space(item.get("name") or ""),
        address=normalize_space(item.get("display_name") or ""),
        area=normalize_space(area),
        latitude=float(item["lat"]) if item.get("lat") else None,
        longitude=float(item["lon"]) if item.get("lon") else None,
        phone=normalize_space(tags.get("phone") or tags.get("contact:phone") or ""),
        website=normalize_space(tags.get("website") or tags.get("contact:website") or ""),
        osm_type=normalize_space(item.get("type") or item.get("category") or "unknown"),
        raw_tags=tags,
    )


def looks_like_coffee_shop(shop: CoffeeShop) -> bool:
    text = f"{shop.name} {shop.address} {shop.osm_type}".lower()
    positive = ["coffee", "cafe", "café", "roastery", "espresso"]
    negative = ["hotel", "hostel", "bakery factory", "tea stall"]
    return any(token in text for token in positive) and not any(token in text for token in negative)


def first_non_empty(*values: str) -> str:
    for value in values:
        if value:
            return value
    return ""


def enrich_shops(client: CachedSession, shops: list[CoffeeShop], search_results_per_query: int) -> None:
    for shop in shops:
        aggregated: list[SearchResult] = []
        for query_type, template in SEARCH_QUERIES.items():
            query = template.format(name=shop.name)
            aggregated.extend(search_bing_snippets(client, query, query_type, search_results_per_query))
        shop.search_results = dedupe_results(aggregated)


def search_bing_snippets(
    client: CachedSession,
    query: str,
    query_type: str,
    limit: int,
) -> list[SearchResult]:
    html_text = client.get_text("https://www.bing.com/search", {"q": query, "setlang": "en-IN"})
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[SearchResult] = []

    for item in soup.select("li.b_algo"):
        title_node = item.select_one("h2 a")
        snippet_node = item.select_one(".b_caption p")
        if not title_node:
            continue
        title = normalize_space(title_node.get_text(" ", strip=True))
        snippet = normalize_space(snippet_node.get_text(" ", strip=True) if snippet_node else "")
        url = normalize_bing_url(title_node.get("href", ""))
        if not title and not snippet:
            continue
        if len(snippet) < 25:
            continue
        results.append(SearchResult(title=title, snippet=snippet, url=url, query_type=query_type))
        if len(results) >= limit:
            break

    return results


def normalize_bing_url(raw_url: str) -> str:
    if raw_url.startswith("http://") or raw_url.startswith("https://"):
        return raw_url
    return raw_url


def dedupe_results(results: Iterable[SearchResult]) -> list[SearchResult]:
    deduped: list[SearchResult] = []
    seen: set[str] = set()
    for item in results:
        key = normalize_space(item.title + " " + item.snippet).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def extract_menu_items(results: Iterable[SearchResult]) -> list[str]:
    scored: dict[str, int] = {}
    for item in results:
        text = item.combined_text.lower()
        for keyword in MENU_KEYWORDS:
            if keyword in text:
                scored[keyword] = scored.get(keyword, 0) + (2 if item.query_type == "menu" else 1)
    ordered = sorted(scored.items(), key=lambda pair: (-pair[1], pair[0]))
    return [clean_title(word) for word, _ in ordered[:8]]


def extract_offers(results: Iterable[SearchResult]) -> list[str]:
    findings: list[str] = []
    for item in results:
        if item.query_type != "offers":
            continue
        text = item.combined_text
        for pattern in OFFER_PATTERNS:
            for match in re.finditer(pattern, text, flags=re.IGNORECASE):
                findings.append(clean_title(match.group(0)))
    cleaned = unique_preserve_order(findings)
    return cleaned[:5]


def extract_top_reviews(results: Iterable[SearchResult]) -> list[str]:
    candidate_sentences: list[tuple[int, str]] = []
    for item in results:
        score = 0
        text = item.snippet
        lowered = text.lower()
        if item.query_type == "reviews":
            score += 3
        score += sum(1 for token in REVIEW_HINT_WORDS if token in lowered)
        score += min(len(text) // 60, 4)
        if score >= 3:
            candidate_sentences.append((score, text))
    candidate_sentences.sort(key=lambda pair: (-pair[0], -len(pair[1])))
    return unique_preserve_order([truncate(pair[1], 220) for pair in candidate_sentences])[:3]


def unique_preserve_order(values: Iterable[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for value in values:
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(value)
    return unique


def truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    trimmed = value[: limit - 3].rsplit(" ", 1)[0].strip()
    return f"{trimmed}..."


def clean_title(value: str) -> str:
    return " ".join(part.capitalize() if part.islower() else part for part in value.split())


def export_csv(shops: list[CoffeeShop], output_path: Path) -> None:
    rows = [shop.as_row() for shop in shops]
    fieldnames = [
        "name",
        "area",
        "address",
        "phone",
        "website",
        "osm_type",
        "latitude",
        "longitude",
        "menu_highlights",
        "top_reviews",
        "top_offers",
        "source_domains",
        "source_count",
    ]

    with output_path.open("w", newline="", encoding="utf-8-sig") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scrape Ahmedabad coffee shop intelligence into CSV.")
    parser.add_argument("--limit", type=int, default=12, help="Maximum number of coffee shops to export.")
    parser.add_argument(
        "--results-per-query",
        type=int,
        default=3,
        help="How many web search results to keep per query type.",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="CSV output path.")
    parser.add_argument("--refresh", action="store_true", help="Ignore cached HTTP responses.")
    return parser


def main() -> None:
    parser = build_argument_parser()
    args = parser.parse_args()

    client = CachedSession(refresh=args.refresh)
    shops = discover_shops(client, limit=args.limit)
    enrich_shops(client, shops, search_results_per_query=args.results_per_query)
    export_csv(shops, args.output)

    print(f"Exported {len(shops)} coffee shops to {args.output}")
    for shop in shops:
        row = shop.as_row()
        print(
            f"- {shop.name} | area={shop.area} | menu={row['menu_highlights']} | "
            f"offers={row['top_offers']}"
        )


if __name__ == "__main__":
    main()
