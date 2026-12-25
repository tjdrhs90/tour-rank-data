import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import crowd as c

HERE = (37.5, 127.0)
NEAR = (37.502, 127.0)  # 220m
FAR = (37.6, 127.0)


def spot(name, at=HERE):
    return dict(i=name, n=name, y=at[0], x=at[1])


def pick(name, title, at=HERE, region="속초시"):
    return c.match([spot(name)], [title], {title: [at]} if at else {}, region).get(name)


def test_표기만_다른_같은_곳을_잇는다():
    assert pick("첨성대", "경주 첨성대", region="경주시")
    assert pick("불국사", "경주 불국사 [유네스코 세계유산]", at=None, region="경주시")
    assert pick("속초해변", "속초해수욕장")
    assert pick("속초시 청호동 아바이마을", "아바이마을")
    assert pick("청초호유원지", "청초호", NEAR)
    assert pick("사선대관광지", "사선대관광지&조각공원", NEAR, "임실군")


def test_그_안의_다른_시설이나_이름만_같은_곳은_잇지_않는다():
    assert not pick("자유공원축구장", "자유공원", region="안양시 동안구")
    assert not pick("유명산자연휴양림", "유명산", region="가평군")
    assert not pick("선유도", "군산선유도유람선", region="군산시")
    assert not pick("장안문", "장안문거북시장", region="수원시 장안구")
    assert not pick("중앙공원", "중앙공원", FAR)
    assert not pick("청초호유원지", "청초호", at=None)  # 위치를 모르면 이름이 꼭 같아야 한다


def test_같은_이름이_먼저다():
    where = {"영금정": [NEAR], "속초 영금정": [HERE]}
    assert c.match([spot("영금정")], ["속초 영금정", "영금정"], where, "속초시") == {"영금정": "영금정"}


def rows(name, days, rate="50.6", start=25):
    return [dict(baseYmd=f"202612{start + i}" if start + i < 32 else f"202701{start + i - 31:02d}", tAtsNm=name, cnctrRate=rate) for i in days]


def test_날짜가_빠진_곳은_뺀다():
    start, table = c.days_of(rows("가", range(30)) + rows("나", range(29)))
    assert start == "20261225" and table == {"가": [51] * 30}
    assert c.days_of([]) == (None, {})
