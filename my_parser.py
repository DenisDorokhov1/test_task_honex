import csv
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.avito.ru/",
    "Connection": "keep-alive",
}

ARTICLES = [
    {"article": "223112R020", "name": "Прокладка головки блока цилиндра"},
    {"article": "233002F700", "name": "Балансирный вал в сборе"},
]

AVITO_REGION_PATH = "moskva_i_mo"
DEFAULT_OUTPUT = "result.csv"


@dataclass
class Listing:
    """Одна строка итоговой таблицы с данными по объявлению"""

    article: str
    search_query: str
    title: str
    price: int | None
    location: str
    condition: str
    url: str
    price_rank: int
    checked_at: str
    status: Literal["ок", "не найдено", "ошибка"] = "ок"

    def as_row(self) -> dict[str, str]:
        """Преобразует объект Listing в словарь для записи в CSV"""
        return {
            "article": self.article,
            "search_query": self.search_query,
            "title": self.title,
            "price": str(self.price) if self.price is not None else "",
            "location": self.location,
            "condition": self.condition,
            "url": self.url,
            "price_rank": str(self.price_rank),
            "checked_at": self.checked_at,
            "status": self.status,
        }


def fetch_page(session: requests.Session, article: str) -> tuple[str | None, int]:
    """Скачивает HTML страницы Avito по артикулу"""
    base_url = f"https://www.avito.ru/{AVITO_REGION_PATH}/zapchasti_i_aksessuary"

    response = session.get(base_url, params={"q": article}, headers=HEADERS, timeout=10)
    print(response.status_code)
    print(len(response.text))
    print(response.url)

    if response.status_code == 200:
        return response.text, response.status_code

    return None, response.status_code


def parse_price(text: str) -> int | None:
    """Извлекает числовую цену из текста"""
    if not text:
        return None

    normalized = (
        text.replace("\xa0", " ")
        .replace("₽", " ")
        .replace("руб.", " ")
        .replace("рублей", " ")
        .replace("руб", " ")
    )
    match = re.search(r"(\d[\d\s]*)", normalized)
    if not match:
        return None

    digits = re.sub(r"\D", "", match.group(1))
    return int(digits) if digits else None


def parse_html(
    html: str,
    article: str,
    search_query: str,
    checked_at: str,
) -> list[Listing]:
    """Парсит HTML и возвращает до 5 самых дешёвых объявлений"""
    soup = BeautifulSoup(html, "html.parser")
    listings: list[Listing] = []
    seen: set[str] = set()

    for item in soup.select('[data-marker="item"]'):
        title_match = item.select_one('[data-marker="item-title"]')
        price_match = item.select_one('[data-marker="item-price"]')
        location_match = item.select_one('[data-marker="item-location"]')

        title = title_match.get_text(" ", strip=True) if title_match else ""
        price_text = price_match.get_text(" ", strip=True) if price_match else ""
        location = location_match.get_text(" ", strip=True) if location_match else ""

        link = item.find("a", href=True)
        url = link["href"] if link else ""

        if url.startswith("/"):
            url = "https://www.avito.ru" + url

        price = parse_price(price_text)

        if not url or url in seen:
            continue

        if price is None:
            continue

        item_text = item.get_text(" ", strip=True).lower()

        if "новое" not in item_text:
            continue

        seen.add(url)

        listings.append(
            Listing(
                article=article,
                search_query=search_query,
                title=title,
                price=price,
                location=location,
                condition="Новое",
                url=url,
                price_rank=0,
                checked_at=checked_at,
            )
        )

    listings.sort(key=lambda row: row.price)

    for index, row in enumerate(listings, start=1):
        row.price_rank = index

    return listings[:5]


def load_html(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def write_csv(rows: list[Listing], output_path: Path) -> None:
    """Сохраняет список Listing в CSV с фиксированными колонками"""
    fieldnames = [
        "article",
        "search_query",
        "title",
        "price",
        "location",
        "condition",
        "url",
        "price_rank",
        "checked_at",
        "status",
    ]

    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.as_row())


def build_rows(session: requests.Session) -> list[Listing]:
    rows = []

    checked_at = datetime.now().isoformat(timespec="seconds")

    for item in ARTICLES:
        article = item["article"]
        search_query = article

        html, status_code = fetch_page(
            session,
            article,
        )

        if status_code == 200:
            print(f"{article}: используем страницу Avito")
        else:
            print(f"{article}: Avito вернул {status_code}, используем локальный HTML")

            example_path = Path(f"{article}_example.html")

            if not example_path.exists():
                rows.append(
                    Listing(
                        article=article,
                        search_query=search_query,
                        title="",
                        price=None,
                        location="",
                        condition="",
                        url="",
                        price_rank=0,
                        checked_at=checked_at,
                        status="ошибка",
                    )
                )
                continue

            html = load_html(example_path)

        listings = parse_html(
            html,
            article=article,
            search_query=search_query,
            checked_at=checked_at,
        )

        if not listings:
            rows.append(
                Listing(
                    article=article,
                    search_query=search_query,
                    title="",
                    price=None,
                    location="",
                    condition="",
                    url="",
                    price_rank=0,
                    checked_at=checked_at,
                    status="не найдено",
                )
            )
            continue

        rows.extend(listings)

    return rows


if __name__ == "__main__":
    with requests.Session() as session:
        rows = build_rows(session)

    write_csv(
        rows,
        Path(DEFAULT_OUTPUT),
    )

    print(f"Сохранил {len(rows)} строк в {DEFAULT_OUTPUT}")
