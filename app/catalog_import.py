"""Fetch a single public catalog, without giving the remote site access to our network."""
import asyncio
import http.client
import ipaddress
import re
import socket
import ssl
from urllib.parse import quote, urljoin, urlsplit

from app.catalog_parser import CatalogImportError, CatalogProduct, parse_catalog_html, parse_yml

MAX_PAGE_BYTES = 2 * 1024 * 1024
FETCH_TIMEOUT_SECONDS = 8
MAX_REDIRECTS = 3
HTML_TYPES = {"text/html", "application/xhtml+xml"}
XML_TYPES = {"application/xml", "text/xml", "application/yml+xml"}


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, hostname: str, address: str):
        self._pinned_address = address
        super().__init__(
            hostname, port=443, timeout=FETCH_TIMEOUT_SECONDS,
            context=ssl.create_default_context(),
        )

    def connect(self):
        sock = socket.create_connection(
            (self._pinned_address, self.port), timeout=self.timeout,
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
        len(url) > 2048 or parsed.scheme != "https" or not hostname
        or parsed.username is not None or parsed.password is not None
        or port not in (None, 443) or "\\" in url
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
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", ascii_hostname):
            raise CatalogImportError("Проверьте доменное имя сайта.")
        addresses = {
            info[4][0] for info in socket.getaddrinfo(ascii_hostname, 443, type=socket.SOCK_STREAM)
        }
    except (UnicodeError, OSError) as error:
        raise CatalogImportError("Не удалось найти публичный адрес сайта.") from error

    for address in addresses:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast:
            raise CatalogImportError("Ссылка должна вести на публичный сайт.")
    if not addresses:
        raise CatalogImportError("Не удалось найти публичный адрес сайта.")

    return parsed, ascii_hostname, sorted(addresses)[0]


def _load(url: str) -> list[CatalogProduct]:
    for _ in range(MAX_REDIRECTS + 1):
        parsed, hostname, address = _validate_public_url(url)
        target = quote(parsed.path or "/", safe="/:@!$&'()*+,;=-._~%")
        if parsed.query:
            target += "?" + quote(parsed.query, safe="/?:@!$&'()*+,;=-._~%")
        connection = _PinnedHTTPSConnection(hostname, address)
        try:
            connection.request("GET", target, headers={
                "Accept": "text/html,application/xhtml+xml,application/xml,text/xml",
                "Accept-Encoding": "identity",
                "Host": hostname,
                "User-Agent": "AetherOpsCatalogImporter/2.0",
            })
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                url = urljoin(url, response.getheader("Location"))
                continue
            if response.status != 200:
                raise CatalogImportError(f"Сайт вернул HTTP {response.status}. Проверьте доступ без авторизации.")
            content_type = response.headers.get_content_type().lower()
            xml_feed = content_type in XML_TYPES or (
                content_type in {"text/plain", "application/octet-stream"}
                and parsed.path.lower().endswith((".xml", ".yml"))
            )
            if content_type not in HTML_TYPES and not xml_feed:
                raise CatalogImportError("Нужна HTML-страница магазина или XML-файл YML.")
            if response.length is not None and response.length > MAX_PAGE_BYTES:
                raise CatalogImportError("Каталог больше 2 МБ. Выберите отдельную категорию.")
            body = response.read(MAX_PAGE_BYTES + 1)
            if len(body) > MAX_PAGE_BYTES:
                raise CatalogImportError("Каталог больше 2 МБ. Выберите отдельную категорию.")
            if xml_feed:
                return parse_yml(body, url)
            charset = response.headers.get_content_charset()
            if not charset:
                meta = re.search(rb'charset=["\x27 ]*([\w-]+)', body[:1024], re.I)
                charset = meta[1].decode("ascii") if meta else "utf-8"
            return parse_catalog_html(body.decode(charset, errors="replace"), url)
        finally:
            connection.close()
    raise CatalogImportError("Слишком много переходов. Укажите конечную HTTPS-ссылку.")


async def import_catalog(url: str) -> list[CatalogProduct]:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_load, url), FETCH_TIMEOUT_SECONDS * 2)
    except CatalogImportError:
        raise
    except (OSError, http.client.HTTPException, LookupError, ValueError, RecursionError) as error:
        raise CatalogImportError("Не удалось загрузить каталог. Проверьте ссылку и доступность сайта.") from error
