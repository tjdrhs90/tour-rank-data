import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import events as v

TODAY = datetime.date(2026, 12, 26)


def fest(cid, a, z, title="눈꽃축제", code="51210", **kw):
    return dict(contentid=cid, title=title, eventstartdate=a, eventenddate=z, modifiedtime="1", mapy="38.2", mapx="128.6", addr1="강원", addr2="",
                firstimage="", cpyrhtDivCd="", lDongRegnCd=code[:2], lDongSignguCd=code[2:]) | kw


FILES = {"51210": {"k": {"spot": [{"y": 38.2, "x": 128.6}]}}, "41111": {"k": {"spot": [{"y": 37.3, "x": 127.0}]}}}


def test_끝난_축제와_상설_공연과_취소된_것은_뺀다():
    rows = [fest("끝", "20261201", "20261225"), fest("오늘끝", "20261201", "20261226"), fest("상설", "20260101", "20261231"),
            fest("취소", "20270101", "20270102", title="해맞이(취소)"), fest("새해", "20270101", "20270101"), fest("날짜없음", "", "")]
    assert [r["contentid"] for r in v.shown(rows, TODAY)] == ["오늘끝", "새해"]


def test_구가_없는_시_코드는_가까운_구로():
    w = v.Where(FILES)
    assert w.of("51210", (0, 0)) == "51210"
    assert w.of("41110", (37.31, 127.0)) == "41111"
    assert w.of("99999", (35.0, 129.0)) is None


def test_축제는_고친_날짜가_같으면_다시_묻지_않는다(tmp_path, monkeypatch):
    asked = []

    def page(svc, no, **q):
        asked.append(svc)
        return 1, [dict(overview="눈이 온다.", homepage="https://a.kr", eventplace="광장", playtime="", usetimefestival="무료")]
    monkeypatch.setattr(v.b, "fetch_page", page)
    monkeypatch.setattr(v.b, "ROOT", tmp_path)
    budget = {v.COMMON: 5, v.INTRO: 5}
    got = v.festivals([fest("1", "20270101", "20270102")], v.Where(FILES), TODAY, budget)
    assert got[0]["d"] == [["장소", "광장"], ["요금", "무료"]] and got[0]["o"] == "눈이 온다." and got[0]["w"] == "https://a.kr"
    v.b.write_json(tmp_path / "v1" / "fest.json", dict(s=got))
    asked.clear()
    assert v.festivals([fest("1", "20270101", "20270102")], v.Where(FILES), TODAY, budget) == got and not asked
    # 오늘 몫을 다 썼어도 날짜와 장소는 낸다
    assert v.festivals([fest("2", "20270101", "20270102")], v.Where(FILES), TODAY, {v.COMMON: 0, v.INTRO: 0})[0]["m"] == ""


def test_코스는_두_곳_이상_들르는_지역에만():
    places = {str(i): dict(contentid=str(i), mapy="38.2", mapx="128.6", at=(38.2, 128.6), firstimage="", cpyrhtDivCd="", lDongRegnCd=c[:2], lDongSignguCd=c[2:])
              for i, c in enumerate(["51210", "51210", "41111"])}
    t = v.stops([dict(subnum="1", subname="둘째", subcontentid="1"), dict(subnum="0", subname="첫째", subcontentid="0"),
                 dict(subnum="2", subname="셋째", subcontentid="2"), dict(subnum="3", subname="", subcontentid="")], places)
    assert [s["n"] for s in t] == ["첫째", "둘째", "셋째"]
    out = v.by_region({"9": dict(i="9", m="1", n="코스", t=t)}, places, v.Where(FILES))
    assert list(out) == ["51210"] and "k" not in out["51210"][0]["t"][0] and "m" not in out["51210"][0]
