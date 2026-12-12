"""Extract only explicit offers. A missing currency or ambiguous price is not a quote."""
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal, get_args
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import ParseError

from bs4 import BeautifulSoup
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

Currency = Literal["RUB", "EUR", "USD", "GBP", "KZT", "BYN"]
CURRENCIES = set(get_args(Currency))
SYMBOLS = {"₽": "RUB", "РУБ": "RUB", "RUR": "RUB", "€": "EUR", "$": "USD", "£": "GBP", "₸": "KZT"}
MAX_PRODUCTS = 500


class CatalogImportError(ValueError):
    pass


@dataclass(frozen=True)
class CatalogProduct:
    name: str
    price: float
    currency: Currency = "EUR"
    product_url: str | None = None
    details: str = ""
    available: bool | None = None
    sku: str = ""

    @property
    def identity(self):
        return (self.sku or self.product_url or self.name.casefold(), self.currency)


def _text(value):
    if isinstance(value, dict):
        value = value.get("name")
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return " ".join(re.sub(r"<[^>]{1,200}>", " ", str(value)).split())


def _link(base_url, value):
    if not isinstance(value, str) or not value.strip() or "\\" in value:
        return None
    try:
        url = urljoin(base_url, value.strip())
        parsed = urlsplit(url)
        if (len(url) <= 2048 and parsed.scheme == "https" and parsed.hostname
                and parsed.username is None and parsed.port in (None, 443)):
            return url
    except ValueError:
        pass
    return None


def _money(value, currency):
    raw = _text(value).upper()
    code = _text(currency).upper().strip(".")
    if len(raw) > 48 or (isinstance(value, float) and round(value, 2) != value):
        return None
    # Accept a visible price only when it contains one unambiguous amount.
    match = re.fullmatch(r"([A-ZА-Я₽€£$₸]*)\s*(\d[\d .,]*)\s*([A-ZА-Я₽€£$₸]*)\.?", raw)
    if not match:
        return None
    prefix, number, suffix = match.groups()
    tokens = {SYMBOLS.get(t, t) for t in (code, prefix, suffix) if t}
    if len(tokens) != 1 or not tokens <= CURRENCIES:
        return None
    number = number.strip()
    grouped = re.fullmatch(r"[1-9]\d{0,2}([ .,])\d{3}(?:\1\d{3})*(?:(?!\1)[.,]\d{1,2})?", number)
    if grouped:
        number = number.replace(grouped[1], "")
    if not re.fullmatch(r"\d{1,9}(?:[.,]\d{1,2})?", number):
        return None
    price = Decimal(number.replace(",", "."))
    if price > 0:
        return float(price), tokens.pop()


def _stock(value):
    status = _text(value).casefold().rstrip("/").rsplit("/", 1)[-1].replace(" ", "")
    if status in {"true", "1", "instock", "вналичии", "естьвналичии", "limitedavailability"}:
        return True
    if status in {"false", "0", "outofstock", "soldout", "discontinued", "нетвналичии",
                  "preorder", "backorder", "предзаказ", "распродано"}:
        return False
    return None


def _many(value):
    return value if isinstance(value, list) else [value]


def _offers(product, base_url):
    name = _text(product.get("name"))[:200]
    if not name:
        return
    parts = [_text(product.get(key)) for key in ("brand", "category", "color", "size", "material")]
    for prop in _many(product.get("additionalProperty")):
        if isinstance(prop, dict) and _text(prop.get("value")):
            parts.append(f"{_text(prop.get('name'))} {_text(prop['value'])} {_text(prop.get('unitText'))}".strip())
    parts.append(_text(product.get("description")))
    details = " · ".join(dict.fromkeys(filter(None, parts)))[:800]
    for offer in _many(product.get("offers")):
        if not isinstance(offer, dict):
            continue
        spec = offer.get("priceSpecification")
        if not isinstance(spec, dict):
            spec = {}
        amount = offer.get("price", offer.get("lowPrice", spec.get("price")))
        currency = offer.get("priceCurrency") or spec.get("priceCurrency") or product.get("priceCurrency")
        money = _money(amount, currency)
        if not money:
            continue
        price, code = money
        url = _link(base_url, offer.get("url")) or _link(base_url, product.get("url"))
        availability = offer.get("availability", product.get("availability"))
        yield CatalogProduct(
            name=name, price=price, currency=code, product_url=url,
            sku=_text(offer.get("sku") or product.get("sku") or product.get("productID"))[:200],
            details=("Цена от указанной суммы · " + details if "lowPrice" in offer and "price" not in offer else details),
            available=availability if isinstance(availability, bool) else _stock(availability),
        )


def _structured(soup, base_url):
    visited = 0
    for script in soup.find_all("script", type=re.compile(r"^application/ld\+json\b", re.I)):
        try:
            pending = [json.loads(script.string or "")]
        except (ValueError, RecursionError):
            continue
        while pending:
            node = pending.pop()
            visited += 1
            if visited > 20000:
                raise CatalogImportError("Слишком много структурированных данных. Выберите отдельную категорию.")
            if isinstance(node, list):
                pending.extend(reversed(node))
            if isinstance(node, dict):
                types = {_text(t).rsplit("/", 1)[-1].casefold() for t in _many(node.get("@type"))}
                if types & {"product", "productgroup"}:
                    yield from _offers(node, base_url)
                pending.extend(reversed(node.values()))


def _field(card, selector):
    node = card.select_one(selector)
    if node is None:
        return ""
    return node.get("content") or node.get("title") or node.get_text(" ", strip=True)


def _cards(soup, base_url):
    # Schema.org microdata and common, server-rendered shop card layouts.
    for card in soup.select('[itemtype$="/Product"], article, .product, .product-card, .product-item, [data-product-id]'):
        name = _field(card, '[itemprop~="name"], .product-title, .product-name, h2 a, h3 a, h1, h2, h3, h4')
        title = card.select_one('[itemprop~="url"][href], h2 a[href], h3 a[href]') or card.select_one('a[href]')
        if title and title.get("title") and (not name or name.endswith(("...", "…"))):
            name = title["title"]
        prices = card.select('[itemprop~="price"]') or card.select(
            '.price_color, .product-price, .price, [data-price]'
        )
        if not name or len(prices) != 1:
            continue
        price = prices[0]
        status = card.select_one('[itemprop~="availability"], .availability, .stock')
        yield from _offers({
            "name": name, "url": title.get("href") if title else None,
            "sku": card.get("data-product-id") or _field(card, '[itemprop~="sku"]'),
            "brand": _field(card, '[itemprop~="brand"]'),
            "description": _field(card, '[itemprop~="description"], .product-description'),
            "offers": {
                "price": price.get("content") or price.get("data-price") or price.get_text(" ", strip=True),
                "priceCurrency": _field(card, '[itemprop~="priceCurrency"]') or price.get("data-currency"),
                "availability": (status.get("href") or status.get("content") or status.get_text(strip=True))
                if status else None,
            },
        }, base_url)


def _collect(offers):
    items = {}
    for item in offers:
        old = items.get(item.identity)
        # Prefer an available offer to a cheaper sold-out one.
        if old is None or (item.available is False, item.price) < (old.available is False, old.price):
            items[item.identity] = item
        if len(items) > MAX_PRODUCTS:
            raise CatalogImportError(f"Более {MAX_PRODUCTS} товаров. Выберите отдельную категорию.")
    return list(items.values())


def parse_catalog_html(document: str, base_url: str = "") -> list[CatalogProduct]:
    soup = BeautifulSoup(document, "html.parser")
    products = _collect(_structured(soup, base_url)) or _collect(_cards(soup, base_url))
    if not products:
        raise CatalogImportError(
            "Не найдены товары с ценой и валютой. Нужны Schema.org, статические карточки или YML. "
            "Если сайт загружает цены через JavaScript, попробуйте ссылку на фид или ручной ввод."
        )
    return products


def parse_yml(document: bytes, base_url: str) -> list[CatalogProduct]:
    try:
        root = ElementTree.fromstring(document)
    except (ParseError, DefusedXmlException, LookupError) as error:
        raise CatalogImportError("Не удалось прочитать XML-файл YML.") from error

    def offers():
        for entry in root.iterfind(".//offers/offer"):
            title = entry.findtext("name") or " ".join(
                entry.findtext(key) or "" for key in ("typePrefix", "vendor", "model")
            )
            yield from _offers({
                "name": title, "sku": entry.get("id"), "url": entry.findtext("url"),
                "brand": entry.findtext("vendor"), "description": entry.findtext("description"),
                "additionalProperty": [
                    {"name": p.get("name"), "unitText": p.get("unit"), "value": p.text}
                    for p in entry.findall("param")
                ],
                "offers": {
                    "price": entry.findtext("price"), "priceCurrency": entry.findtext("currencyId"),
                    "availability": entry.get("available"),
                },
            }, base_url)

    products = _collect(offers())
    if not products:
        raise CatalogImportError("В YML не найдены предложения с названием, ценой и валютой.")
    return products
