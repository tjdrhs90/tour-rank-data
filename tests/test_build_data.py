import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import build_data as b


def hub(rank, name, big="관광지", mid="자연관광", cd=None):
    return dict(hubTatsCd=(cd or name) + "-" * 20, hubTatsNm=name, hubCtgryLclsNm=big, hubCtgryMclsNm=mid, hubRank=str(rank))


def rel(src, rank, name, big="음식", small="한식", region="51210"):
    return dict(tAtsCd=src + "-" * 20, rlteTatsCd=name + "-" * 20, rlteTatsNm=name, rlteCtgryLclsNm=big,
                rlteCtgryMclsNm=big, rlteCtgrySclsNm=small, rlteRank=str(rank), rlteSignguCd=region)


def test_숙소와_터미널을_갈라_다시_매긴다():
    r = b.rank_month({"51210": [
        hub(3, "호텔", "숙박", "숙박"), hub(10, "시장"), hub(2, "속초고속버스터미널", mid="기타관광"), hub(1, "해변")]}, {})
    assert [p[1] for p in r["51210"]["spot"]] == ["해변", "시장"]
    assert [p[1] for p in r["51210"]["stay"]] == ["호텔"]


def test_음식점은_여러_관광지에서_앞에_나올수록_높고_있는_지역에_매긴다():
    rows = {
        "51210": [rel("가", 1, "국밥"), rel("나", 30, "국밥"), rel("가", 2, "물회"), rel("나", 1, "물회"),
                  rel("가", 3, "한번만"), rel("가", 5, "커피", small="카페/찻집", region="51820"),
                  rel("나", 6, "커피", small="카페/찻집", region="51820")],
    }
    r = b.rank_month({"51210": [], "51820": []}, rows)
    assert [p[1] for p in r["51210"]["food"]] == ["물회", "국밥"]  # 한 곳에서만 나온 집은 뺀다
    assert [p[1] for p in r["51820"]["cafe"]] == ["커피"]


def test_이름을_읽기_좋게_다듬는다():
    assert b.clean("할리스/속초점") == "할리스 속초점"
    assert b.clean("대청마루/[한식]") == "대청마루"


def test_함께_간_곳은_갈래마다_다섯까지():
    out = b.links_of({"51210": [rel("해변", i, f"집{i}") for i in range(9, 0, -1)]})
    assert [l[1] for l in out[b.short("해변" + "-" * 20)]] == ["집1", "집2", "집3", "집4", "집5"]


def test_지난_달은_해를_넘겨_센다():
    assert b.months_back("202602", 4) == ["202511", "202512", "202601", "202602"]


def test_달별_순위에서_모름과_순위_밖을_가른다():
    t = {"spot": [("a", "해변", "바다")], "food": [("f", "국밥", "한식")], "cafe": [], "stay": []}
    hist = {"202610": {"51210": {"spot": ["z", "a"]}}, "202611": {"51210": {"spot": ["a"], "food": ["f"]}}}
    links = {"a": [["f", "국밥", "food", "한식", "51210"], ["q", "낙산사", "spot", "절", "51830"]]}
    d = b.region_file("51210", "202611", t, ["202610", "202611"], hist, links, {"q": {"y": 38.1, "x": 128.6}})
    assert d["k"]["spot"][0]["h"] == [2, 1]
    assert d["k"]["food"][0]["h"] == [None, 1]
    assert d["k"]["spot"][0]["l"] == ["f", "q"]
    assert d["o"] == {"q": {"n": "낙산사", "k": "spot", "t": "절", "c": "51830", "y": 38.1, "x": 128.6}}


def test_비거나_크게_줄면_막는다():
    full = {str(i): {"spot": [(f"s{i}", "x", "")], "food": [(f"f{i}", "x", "")] * 1,
                     "cafe": [(f"c{i}", "x", "")], "stay": [(f"t{i}", "x", "")]} for i in range(10)}
    assert b.validate(full, None)[0] == []
    prev = {k: {kk: [1, 2] for kk in b.KINDS} for k in full}
    assert b.validate(full, prev)[0]
    assert b.validate({k: {**v, "spot": []} for k, v in full.items()}, None)[0]


def test_개편_전_달은_옛_코드로_받아_새_코드에_잇는다(monkeypatch):
    asked = []
    monkeypatch.setattr(b, "fetch", lambda s, ym, c: asked.append(c) or [rel("가", 1, "집", region=c)])
    regions = [dict(c="12110", old="46110", a="", n=""), dict(c="51210", a="", n="")]
    assert b.fetch_all(b.REL, "202606", regions)["12110"][0]["rlteSignguCd"] == "12110"
    b.fetch_all(b.REL, "202607", regions)
    assert sorted(asked) == ["12110", "46110", "51210", "51210"]


def test_자료가_없던_지역은_지난달_기록에_넣지_않는다(monkeypatch, tmp_path):
    (tmp_path / "history").mkdir()
    monkeypatch.setattr(b, "ROOT", tmp_path)
    full = {"spot": [("a", "x", "")], "food": [], "cafe": [], "stay": []}
    b.save_history("202606", {"1": full, "2": {**full, "spot": []}})
    assert list(b.load_history("202606")) == ["1"]


def test_첫_화면에는_크게_오르고_사진_있는_곳을_지역마다_하나씩():
    def p(i, r, before, photo=True):
        return dict(i=i, n=i, t="", r=r, h=[before, r], **({"p": ["a.jpg", 1]} if photo else {}))
    k = {"spot": [p("가", 1, 1), p("나", 2, 9), p("다", 3, 40), p("라", 4, 90, photo=False)], "food": [], "cafe": [], "stay": []}
    f = b.feed([dict(c="51210", k=k)])
    assert f["covers"]["51210"]["n"] == "가"
    assert [(x["n"], x["b"]) for x in f["hot"]["spot"]] == [("다", 40)]


def test_문_닫은_곳은_뺀다():
    r = b.rank_month({"51210": [hub(1, "스위스호텔 (영업종료)", "숙박", "숙박"), hub(2, "해변")]}, {})
    assert r["51210"]["stay"] == [] and len(r["51210"]["spot"]) == 1


def test_한_지역만_응답이_비어도_막는다():
    prev = {c: {"spot": list(range(9)), "food": list(range(9))} for c in "가나"}
    full = {c: [1] for c in "가나"}
    assert b.went_blank(full, full, prev) == []
    assert "가" in b.went_blank(full, {**full, "가": []}, prev)[0]


def _site(tmp_path, monkeypatch, ym, months):
    monkeypatch.setattr(b, "ROOT", tmp_path)
    (tmp_path / "v1").mkdir()
    (tmp_path / "history").mkdir()
    (tmp_path / "v1" / "version.json").write_text(json.dumps(dict(v=1, ym=ym)))
    for m in months:
        (tmp_path / "history" / f"{m}.json.gz").write_bytes(b"")
    monkeypatch.setattr(b, "load_regions", lambda: [dict(c="1", a="", n="")])
    monkeypatch.setattr(b, "fetch_all", lambda *a: (_ for _ in ()).throw(AssertionError("받으면 안 된다")))


def test_이미_낸_달이면_끝내고_지난달이_비면_그것부터_채운다(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "202611", ["202611"])
    monkeypatch.setattr(b, "newest_month", lambda codes: "202611")
    assert b.build(None) == 0
    filled = []
    monkeypatch.setattr(b, "backfill", lambda months, svcs: filled.extend(months))
    monkeypatch.setattr(b, "newest_month", lambda codes: "202701")
    assert b.build(None) == 0
    assert filled == ["202612"]
    assert json.loads((tmp_path / "v1" / "version.json").read_text())["ym"] == "202611"
