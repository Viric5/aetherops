import pytest
from bs4 import BeautifulSoup
from httpx import ASGITransport, AsyncClient

from app.main import app


async def test_homepage_serves_shopping_assistant_directly():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        page = await client.get("/")
        assert page.status_code == 200
        assert (await client.head("/")).status_code == 200
        html = BeautifulSoup(page.text, "html.parser")
        assert html.select_one("#catalog-import-form")
        assert html.select_one("#advice-form")
        assert not html.select_one('a[href="/ui/"], #agents, #runButton')
        assert "Закупки" not in html.get_text()
        for asset in html.select("script[src], link[rel=stylesheet], img[src]"):
            response = await client.get(asset.get("src") or asset["href"])
            assert response.status_code == 200
            assert "text/html" not in response.headers["content-type"]


@pytest.mark.parametrize("path", ["/ui", "/ui/", "/ui/index.html", "/ui/shopper.html", "/index.html"])
async def test_bookmarks_reach_the_same_assistant_in_one_redirect(path):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        page = await client.get(path, follow_redirects=True)
        assert [r.status_code for r in page.history] == [308]
        assert page.url.path == "/"
        assert page.status_code == 200
        assert 'id="advice-form"' in page.text
