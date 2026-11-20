"""Unit tests for generic egate-new portal helpers."""

from __future__ import annotations

import pytest

from skd_login import SKDLoginClient
from skd_login_components.portal import (
    PortalServiceCatalog,
    PortalServiceItem,
    build_portal_service_launch_url,
    fetch_portal_service_catalog,
)
from skd_login_components._constants import PORTAL_SERVICE_CATALOG_CARD_ID
from skd_login_components._xsfw import build_simjump_url

pytestmark = pytest.mark.extras


def _service_row(**overrides):
    row = {
        "itemWid": "932444992338485248",
        "itemName": "本科生成绩查询",
        "itemPinYin": "ben ke sheng cheng ji cha xun",
        "itemCategory": "教学教务",
        "itemDept": "教务处",
        "serviceList": ["912382990516699161"],
        "onlineServiceType": 2,
        "serviceType": 0,
        "isEnabled": 1,
        "isAuthorized": None,
        "workGuide": False,
        "visitCount": 10120,
    }
    row.update(overrides)
    return row


def test_portal_service_item_from_row() -> None:
    item = PortalServiceItem.from_row(_service_row())

    assert item.wid == "932444992338485248"
    assert item.name == "本科生成绩查询"
    assert item.pinyin == "ben ke sheng cheng ji cha xun"
    assert item.category == "教学教务"
    assert item.department == "教务处"
    assert item.service_ids == ("912382990516699161",)
    assert item.online_service_type == 2
    assert item.service_type == 0
    assert item.enabled is True
    assert item.authorized is None
    assert item.visit_count == 10120


def test_catalog_from_payload_flattens_groups_and_filters() -> None:
    payload = {
        "errcode": "0",
        "data": {
            "total": 2,
            "userId": "guest",
            "serviceItemList": [
                {"navName": "A-D", "datas": [_service_row()]},
                {"navName": "E-H", "datas": [
                    _service_row(
                        itemWid="941476124379930624",
                        itemName="本科生课表",
                        itemPinYin="ben ke sheng ke biao",
                    )
                ]},
            ],
            "filterItem": [
                {
                    "alias": "服务主题",
                    "propertyWid": "subjectWid",
                    "propertyName": "subjectName",
                    "data": [
                        {
                            "subjectWid": "913826283793506304",
                            "subjectName": "教学教务",
                        }
                    ],
                }
            ],
        },
    }

    catalog = PortalServiceCatalog.from_payload(payload)

    assert catalog.total == 2
    assert catalog.user_id == "guest"
    assert [item.name for item in catalog.services] == [
        "本科生成绩查询",
        "本科生课表",
    ]
    assert catalog.filters[0].alias == "服务主题"
    assert catalog.filters[0].options[0].name == "教学教务"
    assert catalog.get_by_wid("941476124379930624").name == "本科生课表"  # type: ignore[union-attr]


def test_catalog_search_matches_name_pinyin_and_filters() -> None:
    catalog = PortalServiceCatalog(
        services=(
            PortalServiceItem.from_row(_service_row()),
            PortalServiceItem.from_row(
                _service_row(
                    itemWid="922395289467052032",
                    itemName="个人日程",
                    itemPinYin="ge ren ri cheng",
                    itemCategory="公共服务",
                    itemDept="图书信息中心",
                )
            ),
        )
    )

    assert [item.name for item in catalog.search("成绩")] == ["本科生成绩查询"]
    assert [item.name for item in catalog.search("ke biao")] == []
    assert [item.name for item in catalog.search("ri cheng")] == ["个人日程"]
    assert catalog.search("", category="教学教务")[0].name == "本科生成绩查询"
    assert catalog.search("", department="图书")[0].name == "个人日程"


def test_build_simjump_url_custom_options() -> None:
    url = build_simjump_url(
        "123",
        "AI大模型API申请",
        is_online=2,
        lang_country="en_US",
        page_code="custom",
    )

    assert url.startswith("https://egate-new.shanghaitech.edu.cn/simJump?")
    assert "id=123" in url
    assert "name=AI%E5%A4%A7%E6%A8%A1%E5%9E%8BAPI%E7%94%B3%E8%AF%B7" in url
    assert "isOnline=2" in url
    assert "langCountry=en_US" in url
    assert "pageCode=custom" in url


def test_build_portal_service_launch_url_from_item() -> None:
    item = PortalServiceItem.from_row(_service_row())
    url = build_portal_service_launch_url(item, is_online=None)

    assert "id=932444992338485248" in url
    assert "name=%E6%9C%AC%E7%A7%91%E7%94%9F%E6%88%90%E7%BB%A9%E6%9F%A5%E8%AF%A2" in url
    assert "isOnline=2" in url


def test_fetch_portal_service_catalog_mocked(monkeypatch) -> None:
    client = SKDLoginClient(username="u", password="p")
    calls = []

    class Resp:
        status_code = 200

        def json(self):
            return {
                "errcode": "0",
                "data": {
                    "total": 1,
                    "userId": "guest",
                    "serviceItemList": [
                        {"navName": "A-D", "datas": [_service_row()]},
                    ],
                },
            }

        def raise_for_status(self):
            pass

    def fake_request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Resp()

    monkeypatch.setattr(client.session, "request", fake_request)

    catalog = fetch_portal_service_catalog(client, page_number=3, page_size=20)

    assert len(catalog.services) == 1
    assert catalog.services[0].name == "本科生成绩查询"
    method, url, kwargs = calls[0]
    assert method == "POST"
    assert url.endswith(f"/execCardMethod/15141726211612716/{PORTAL_SERVICE_CATALOG_CARD_ID}")
    assert kwargs["json"]["method"] == "renderData"
    assert kwargs["json"]["param"]["pageNumber"] == 3
    assert kwargs["json"]["param"]["pageSize"] == 20
