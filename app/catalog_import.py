import asyncio
import http.client
import ipaddress
import json
import socket
import ssl
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlsplit


MAX_PAGE_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 8
MAX_JSONLD_NODES = 20_000


class CatalogImportError(ValueError):
    pass


@dataclass(frozen=True)
class CatalogProduct:
    name: str
    price: float


class _JsonLdParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.documents: list[str] = []
        self._inside_script = False
        self._script_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "script":
            return
        attributes = dict(attrs)
        content_type = (attributes.get("type") or "").split(";", 1)[0].strip().lower()
        if content_type == "application/ld+json":
            self._inside_script = True
            self._script_parts = []

    def handle_data(self, data):
        if self._inside_script:
            self._script_parts.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._inside_script:
            self.documents.append("".join(self._script_parts))
            self._inside_script = False
            self._script_parts = []


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, address: str):
        self._pinned_address = address
        super().__init__(
            hostname,
            port=443,
            timeout=FETCH_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )

    def connect(self):
        sock = socket.create_connection(
            (self._pinned_address, self.port),
            timeout=self.timeout,
        )
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _validate_public_url(url: str):
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as error:
        raise CatalogImportError("Проверьте ссылку на каталог.") from error

    if (
        parsed.scheme.lower() != "https"
        or not hostname
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.fragment
    ):
        raise CatalogImportError("Нужна публичная HTTPS-ссылка без логина, пароля и нестандартного порта.")

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise CatalogImportError("Укажите доменное имя сайта, а не IP-адрес.")

    try:
        ascii_hostname = hostname.encode("idna").decode("ascii")
        addresses = {
            info[4][0]
            for info in socket.getaddrinfo(
                ascii_hostname,
                443,
                type=socket.SOCK_STREAM,
            )
        }
    except (UnicodeError, OSError) as error:
        raise CatalogImportError("Не удалось найти публичный адрес сайта.") from error

    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise CatalogImportError("Ссылка должна вести на публичный сайт.")

    return parsed, ascii_hostname, sorted(addresses)[0]


def _fetch_html(url: str) -> str:
    parsed, hostname, address = _validate_public_url(url)
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"

    connection = _PinnedHTTPSConnection(hostname, address)
    try:
        connection.request(
            "GET",
            target,
            headers={
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Encoding": "identity",
                "Host": hostname,
                "User-Agent": "AetherOpsCatalogImporter/1.0",
            },
        )
        response = connection.getresponse()
        if 300 <= response.status < 400:
            raise CatalogImportError("Сайт перенаправляет запрос. Укажите конечную HTTPS-ссылку.")
        if response.status != 200:
            raise CatalogImportError(f"Сайт вернул HTTP {response.status}.")
        content_type = response.headers.get_content_type().lower()
        if content_type not in {"text/html", "application/xhtml+xml"}:
            raise CatalogImportError("По ссылке должна находиться HTML-страница каталога.")
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                declared_length = int(content_length)
            except ValueError as error:
                raise CatalogImportError("Сайт вернул некорректный размер страницы.") from error
            if declared_length > MAX_PAGE_BYTES:
                raise CatalogImportError("Страница каталога слишком большая для импорта.")
        body = response.read(MAX_PAGE_BYTES + 1)
        if len(body) > MAX_PAGE_BYTES:
            raise CatalogImportError("Страница каталога слишком большая для импорта.")
        encoding = response.headers.get_content_charset() or "utf-8"
        return body.decode(encoding, errors="replace")
    except CatalogImportError:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException, LookupError) as error:
        raise CatalogImportError("Не удалось безопасно загрузить страницу каталога.") from error
    finally:
        connection.close()


def _walk_objects(value):
    pending = [value]
    visited = 0
    while pending:
        current = pending.pop()
        visited += 1
        if visited > MAX_JSONLD_NODES:
            raise CatalogImportError("На странице слишком много структурированных данных.")
        if isinstance(current, dict):
            yield current
            pending.extend(current.values())
        elif isinstance(current, list):
            pending.extend(current)


def _has_product_type(value) -> bool:
    types = value.get("@type", [])
    if isinstance(types, str):
        types = [types]
    return any(str(item).rsplit("/", 1)[-1].casefold() in {"product", "productgroup"} for item in types)


def _offer_price(product: dict) -> float | None:
    offers = product.get("offers")
    if isinstance(offers, dict):
        offers = [offers]
    if not isinstance(offers, list):
        return None

    prices = []
    for offer in offers:
        if not isinstance(offer, dict):
            continue
        specification = offer.get("priceSpecification")
        if not isinstance(specification, dict):
            specification = {}
        currency = str(
            offer.get("priceCurrency")
            or specification.get("priceCurrency")
            or product.get("priceCurrency")
            or ""
        ).upper()
        raw_price = offer.get("price", offer.get("lowPrice", specification.get("price")))
        if currency != "EUR" or isinstance(raw_price, bool):
            continue
        try:
            price = float(raw_price)
        except (TypeError, ValueError):
            continue
        if 0 < price < 1_000_000_000:
            prices.append(price)
    return min(prices) if prices else None


def parse_catalog_html(document: str) -> list[CatalogProduct]:
    parser = _JsonLdParser()
    parser.feed(document)
    products = []
    seen = set()
    for source in parser.documents:
        try:
            parsed = json.loads(source)
        except (json.JSONDecodeError, RecursionError):
            continue
        for item in _walk_objects(parsed):
            if not _has_product_type(item):
                continue
            name = item.get("name")
            price = _offer_price(item)
            if not isinstance(name, str) or not name.strip() or price is None:
                continue
            key = (name.strip().casefold(), price)
            if key in seen:
                continue
            seen.add(key)
            products.append(CatalogProduct(name=name.strip()[:200], price=round(price, 2)))

    if not products:
        raise CatalogImportError(
            "На странице не найдены товары с разметкой Schema.org Product/ItemList "
            "и ценой в EUR."
        )
    return products


async def import_catalog(url: str) -> list[CatalogProduct]:
    try:
        document = await asyncio.wait_for(
            asyncio.to_thread(_fetch_html, url),
            timeout=FETCH_TIMEOUT_SECONDS * 2,
        )
    except CatalogImportError:
        raise
    except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as error:
        raise CatalogImportError("Не удалось загрузить каталог.") from error
    return parse_catalog_html(document)
