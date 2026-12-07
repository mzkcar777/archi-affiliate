"""楽天APIの応答を偽物に差し替えて、ネタ探し→レポート→採用の流れを確認する。"""
import shutil
from datetime import date
from pathlib import Path

import yaml

from aff import discover as disc

ROOT = Path(__file__).resolve().parent.parent

BOOKS = {"Items": [
    {"Item": {"title": "テスト住宅の本", "author": "著者A", "publisherName": "出版社X", "isbn": "9780000000001",
              "salesDate": "2026年10月20日", "itemPrice": 2200, "reviewCount": 12, "reviewAverage": "4.2",
              "affiliateUrl": "https://example.com/a"}},
    {"Item": {"title": "古い間取りの本", "author": "著者B", "salesDate": "2019年03月", "itemPrice": 1650}},
]}
ICHIBA = {"Items": [{"Item": {"itemName": "テスト照明 ペンダントライト", "shopName": "店C", "itemPrice": 8800,
                              "reviewCount": 340, "reviewAverage": 4.5, "itemUrl": "https://example.com/c"}}]}


class FakeResp:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data


def fake_get(url, params, headers, timeout):
    assert params["applicationId"] == "APPID" and "accessKey" in params
    return FakeResp(ICHIBA if "ichiba" in url else BOOKS)


CFG = {
    "rakuten": {"application_id": "APPID", "access_key": "KEY", "endpoint": "https://x/books",
                "ichiba_endpoint": "https://x/ichiba"},
    "discover": {"new_within_days": 90, "assumed_rate": 0.03, "queries": [
        {"name": "住宅（売れ筋）", "api": "books", "params": {"title": "住宅", "sort": "sales"}},
        {"name": "照明", "api": "ichiba", "kind": "interior", "params": {"keyword": "照明"}},
    ]},
}


def test_parse_sales_date():
    assert disc.parse_sales_date("2026年05月20日") == date(2026, 5, 20)
    assert disc.parse_sales_date("2026年05月下旬") == date(2026, 5, 1)
    assert disc.parse_sales_date("未定") is None


def test_discover_and_adopt(monkeypatch, tmp_path):
    monkeypatch.setattr(disc.requests, "get", fake_get)
    cands = disc.run(CFG, existing_titles={"古い間取りの本"}, today=date(2026, 12, 7))
    by_title = {c["title"]: c for c in cands}
    assert by_title["テスト住宅の本"]["is_new"] and by_title["テスト住宅の本"]["est_commission"] == 66
    assert not by_title["古い間取りの本"]["is_new"] and by_title["古い間取りの本"]["already_listed"]
    assert by_title["テスト照明 ペンダントライト"]["kind"] == "interior"

    report = disc.write_report(cands, tmp_path / "out")
    assert "🆕" in report.read_text() and "テスト照明" in report.read_text()

    data = tmp_path / "data"
    data.mkdir()
    for f in ("books.yaml", "goods.yaml"):
        shutil.copy(ROOT / "data" / f, data / f)
    ids = [by_title["テスト住宅の本"]["cid"], by_title["テスト照明 ペンダントライト"]["cid"]]
    disc.adopt(ids, tmp_path / "out" / "latest.json", data)

    books = yaml.safe_load((data / "books.yaml").read_text())["books"]
    goods = yaml.safe_load((data / "goods.yaml").read_text())["items"]
    assert books[-1]["title"] == "テスト住宅の本" and books[-1]["comment"] == "" and books[-1]["audience"] == "general"
    assert goods[-1]["kind"] == "interior"
