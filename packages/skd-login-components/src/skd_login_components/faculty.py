"""Public faculty directory readers, adapted from Better SKD's school-specific mappings."""

import json
import re
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .center import Entry

SCHOOLS = {
    "sist": ("信息科学与技术学院", "szdwx"),
    "slst": ("生命科学与技术学院", "js"),
    "bme": ("生物医学工程学院", "szdw"),
    "spst": ("物质科学与技术学院", "professor", "dap"),
    "sca": ("创意与艺术学院", "16968", "16969", "16970", "16971"),
    "ims": ("数学科学研究所", "4141"),
}


def _published(session, code, origin, index):
    bme = code == "bme"
    fields = ("title url f2 f3 f4 f5 f8 f9" if bme else
              "title email cnUrl career exField1 exField3 exField4 exField5 exField7 exField8")
    data = {
        "siteId": {"sist": 43, "slst": 13, "bme": 95}[code], "rows": 200,
        "returnInfos": json.dumps([{"field": k, "name": k} for k in fields.split()]),
    }
    if bme:
        filters = [("scope", 0, "="), ("letter", "", "like"), ("f5", "%%", "like"), ("f9", "%%", "like")]
        data.update(columnId=8203, reqModule=1)
    else:
        filters = [("published", "1", "="), ("language", "1", "=")]
        order = "siteSort" if code == "sist" else "exField6"
        data.update(articleType=1, level=1, orders=json.dumps([{"field": order, "type": "asc"}]))
    data["conditions"] = json.dumps([dict(field=k, value=v, judge=j) for k, v, j in filters])
    url = origin + "/_wp3services/generalQuery?queryObj=" + ("articles" if bme else "teacherHome")
    page = 1
    while True:
        res = session.post(url, headers={"Referer": index, "Origin": origin, "X-Requested-With": "XMLHttpRequest"},
                           data=dict(data, pageIndex=page), timeout=25)
        res.raise_for_status()
        result = res.json()
        for row in result["data"]:
            name = (row.get("title") or "").strip()
            if not name:
                continue
            fields = ("f9", "f5", "f8", "f3") if bme else (
                ("exField1", "exField8", "exField5", "exField4") if code == "sist"
                else ("career", "exField7", "exField3", "exField4"))
            info = "\n".join(str(row[k]).strip() for k in fields if row.get(k))
            email = (row.get("f2" if bme else "email") or "").strip()
            profile = row.get("url" if bme else "cnUrl")
            yield name, urljoin(origin, profile) if profile else "", info, email
        if page >= int(result.get("pageCount") or 1):
            break
        page += 1


def _html(session, code, index):
    page = session.get(index, timeout=25)
    page.raise_for_status()
    soup = BeautifulSoup(page.content, "html.parser", from_encoding="utf-8")
    if code == "ims":
        for row in soup.select(".wp_articlecontent table tr, #wp_content_w1205_0 table tr"):
            link = row.select_one('a[href*="/page.htm"], a[href*="/page.psp"]')
            if not link:
                continue
            text = " ".join(row.stripped_strings)
            name = link.get_text(" ", strip=True) or next((a.get_text(strip=True) for a in row.select("a")
                                                          if a.get_text(strip=True)), "")
            if name:
                lines = [text]
                for sibling in row.find_next_siblings("tr", limit=2):
                    if sibling.select_one('a[href*="/page."]'):
                        break
                    lines.append(" ".join(sibling.stripped_strings))
                yield name, urljoin(index, link["href"]), "\n".join(lines), ""
    else:
        for row in soup.select("li.news"):
            link = row.select_one("p.news_caption a[href],.news_title a[href]")
            if not link or "/page." not in link["href"]:
                continue
            name = link.get("title") or link.get_text(" ", strip=True)
            info = "\n".join(x.get_text(" ", strip=True) for x in row.select("p.zc,p.yjfx,.short_title,.news_meta,.news_text,.news_intro"))
            yield name.strip(), urljoin(index, link["href"]), info, ""


def faculty(code):
    school, *sections = SCHOOLS[code]
    origin = f"https://{code}.shanghaitech.edu.cn"
    with requests.Session() as session:
        for section in sections:
            index = f"{origin}/{section}/list.htm"
            rows = (_published(session, code, origin, index) if code in {"sist", "slst", "bme"}
                    else _html(session, code, index))
            found = 0
            for name, url, text, email in rows:
                info = BeautifulSoup(text, "html.parser").get_text(" ", strip=True) if "<" in text else text
                address = re.search(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]+", email + " " + info)
                yield Entry(f"{url}:{name}", "teacher", name, info, f"{code.upper()} {school}",
                            address.group() if address else "", url or index, details={"directory": index})
                found += 1
            if not found:
                raise ValueError(f"No faculty entries recognized: {index}")
