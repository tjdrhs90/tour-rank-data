import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import visit as v


def rows(code, ym="202610", days=31, skip=()):
    """토요일에만 외지인 300, 나머지 100. 외국인 10, 현지인은 세지 않는다."""
    import datetime
    out = []
    for d in range(1, days + 1):
        if d in skip:
            continue
        sat = datetime.date(int(ym[:4]), int(ym[4:]), d).weekday() == 5
        for div, n in (("1", 9999), ("2", 300 if sat else 100), ("3", 10)):
            out.append(dict(signguCode=code, baseYmd=f"{ym}{d:02d}", touDivCd=div, touNum=f"{n}.0"))
    return out


def test_요일_평균과_달_평균():
    week = v.by_weekday(rows("51210"), "202610")["51210"]
    assert week == [110, 110, 110, 110, 110, 310, 110]
    assert v.average(week, "202610") == round((110 * 26 + 310 * 5) / 31)  # 2026년 10월에는 토요일이 다섯 번


def test_하루라도_빠진_지역은_뺀다():
    assert v.by_weekday(rows("1", skip=(3,)) + rows("2"), "202610").keys() == {"2"}


def test_이름이_바뀐_지역은_옛_코드로_잇고_새로_생긴_곳은_비워_둔다():
    week = [10] * 7
    kept = {"202606": {"29110": week, "99999": week}, "202607": {"12210": [20] * 7, "28125": week}}
    out = v.merge(kept, ["202606", "202607"], [dict(c="12210", old="29110"), dict(c="28125"), dict(c="없음")])
    assert out["s"] == {"12210": dict(a=[10, 20], w=[15] * 7), "28125": dict(a=[None, 10], w=[10] * 7)}
