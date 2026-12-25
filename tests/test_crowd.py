import json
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


def test_이름이_꼭_같은_곳이_있으면_비슷한_이름의_다른_곳에_주지_않는다():
    both = [spot("서대문자연사박물관"), spot("자연사박물관", (37.518, 127.0))]
    assert c.match(both, ["서대문자연사박물관"], {"서대문자연사박물관": [HERE]}, "서대문구") == {"서대문자연사박물관": "서대문자연사박물관"}
    assert c.match(both[1:], ["서대문자연사박물관"], {}, "서대문구") == {"자연사박물관": "서대문자연사박물관"}  # 혼자면 지역 이름만 다른 같은 곳으로 본다
    # 이름이 같은 두 곳은 둘 다
    twins = [dict(i="1", n="광덕산", y=HERE[0], x=HERE[1]), dict(i="2", n="광덕산", y=NEAR[0], x=NEAR[1])]
    assert c.match(twins, ["광덕산"], {"광덕산": [HERE]}, "천안시 동남구") == {"1": "광덕산", "2": "광덕산"}


def rows(name, days, rate="50.6", start=25):
    return [dict(baseYmd=f"202612{start + i}" if start + i < 32 else f"202701{start + i - 31:02d}", tAtsNm=name, cnctrRate=rate) for i in days]


def test_날짜가_빠진_곳은_뺀다():
    start, table = c.days_of(rows("가", range(30)) + rows("나", range(29)))
    assert start == "20261225" and table == {"가": [51] * 30}
    assert c.days_of([]) == (None, {})


def test_한_지역만_빈_응답이면_그_지역의_지난_예측을_지우지_않는다(tmp_path, monkeypatch):
    monkeypatch.setattr(c.b, "ROOT", tmp_path)
    regions = [dict(c=code, n=name) for code, name in (("1", "가시"), ("2", "나시"), ("3", "다시"), ("4", "라시"))]
    for r in regions:
        c.b.write_json(tmp_path / "v1" / "r" / f"{r['c']}.json", dict(k=dict(spot=[dict(i="id" + r["c"], n="곳" + r["c"], y=HERE[0], x=HERE[1])])))
    full = {r["c"]: rows("곳" + r["c"], range(30)) for r in regions}
    assert c.publish(regions, full, []) == 0
    read = lambda code: json.loads((tmp_path / "v1" / "crowd" / f"{code}.json").read_text())
    assert read("1") == dict(v=1, d="20261225", s={"id1": [51] * 30})
    assert c.publish(regions, {**{k: rows("곳" + k, range(30), rate="20") for k in full}, "1": []}, []) == 0
    assert read("1")["s"] == {"id1": [51] * 30} and read("2")["s"] == {"id2": [20] * 30}
    # 절반이 비면 통째로 지난번 것을 둔다
    assert c.publish(regions, {**full, "1": [], "2": [], "3": []}, []) == 1
    assert read("2")["s"] == {"id2": [20] * 30}
