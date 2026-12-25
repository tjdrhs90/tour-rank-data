"""관광지마다 앞으로 30일의 붐빔(가장 붐비는 때를 100으로 본 예측)을 v1/crowd/ 로 낸다.

원천은 한국관광공사 「관광지 집중률 방문자 추이 예측 정보」(KT 이동통신 자료로 만든 추정). 관광지 코드가 없고 이름뿐이라,
같은 이름 표기를 쓰는 「국문 관광정보」 에서 좌표를 찾아 순위의 관광지와 이름·거리로 잇는다. 못 이은 곳은 싣지 않는다.
"""
import collections
import datetime
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import build_data as b
from enrich import alike, meters, norm, spot_name

SVC = "TatsCnctrRateService/tatsCnctrRatedList"
SCHEMA = 1  # 앱 lib/data/models.dart CrowdForecast.schema 와 같이 올린다
DAYS = 30
REACH = 700
# 이 원천은 쪼개진 구를 아직 옛 코드로만 준다. 새 코드에 자료가 생기면 그쪽을 먼저 쓴다.
OLD = {"28125": ("28110", "28140"), "28155": ("28110",), "28275": ("28260",), "28290": ("28260",),
       **{c: ("41590",) for c in ("41591", "41593", "41595", "41597")}}


def days_of(rows):
    """이름 → 날짜 순 붐빔. 날짜가 빠지거나 겹친 곳은 뺀다."""
    if not rows:
        return None, {}
    start = min(r["baseYmd"] for r in rows)
    first = datetime.datetime.strptime(start, "%Y%m%d").date()
    want = [f"{first + datetime.timedelta(d):%Y%m%d}" for d in range(DAYS)]
    table = collections.defaultdict(dict)
    for r in rows:
        table[r["tAtsNm"]][r["baseYmd"]] = round(float(r["cnctrRate"]))
    return start, {n: [d[w] for w in want] for n, d in table.items() if all(w in d and 0 <= d[w] <= 100 for w in want)}


def locate(kor):
    """관광정보 제목 → 좌표들."""
    out = collections.defaultdict(list)
    for r in kor:
        at = float(r["mapy"] or 0), float(r["mapx"] or 0)
        if at[0] > 30 and r["contenttypeid"] != "39":
            out[r["title"]].append(at)
    return out


INNER = re.compile(r"(구장|경기장|체육관|수영장|주차장|시장|유람선|휴양림|캠핑장|야영장|스키장|미술관|박물관|전시관|센터|계곡|다리|정류장|정거장|폭포|대청봉)$")


def bare(name, region):
    """'경주 첨성대' 와 '첨성대', '속초시 청호동 아바이마을' 과 '아바이마을' 을 같게. 지역과 '국립' 만 뗀다."""
    words = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", name).split()
    while len(words) > 1 and re.search(r"..(시|군|구|읍|면|동|리)$", words[0]):
        words = words[1:]
    n = spot_name("".join(words)).removeprefix("국립")
    short = re.sub(r"(특별자치시|시|군|구)$", "", region.split()[0])
    return n[len(short):] if len(short) > 1 and n.startswith(short) and len(n) - len(short) > 1 else n


def core(name, region):
    """'청초호유원지' 와 '청초호', '사선대관광지&조각공원' 과 '사선대관광지'. 바로 옆일 때만 쓴다."""
    n = re.sub(r"(역사공원|수변공원|생태공원|호수공원|공원|유원지|관광지|일원)$", "", bare(re.split("[&·]", name)[0], region))
    return n if len(n) > 1 else bare(name, region)


def nearly(name, other):
    """몇 글자만 다른 이름. 한쪽에만 축구장·휴양림이 붙은 것은 그 안의 다른 시설이다."""
    a, b = INNER.search(norm(name)), INNER.search(norm(other))
    return alike(name, other) and (a and a[1]) == (b and b[1])


def match(spots, names, where, region):
    """순위의 관광지 id → 자료의 이름. 같은 이름, 지역 이름만 다른 것, 가까우면서 이름이 통하는 것 순서로 고른다."""
    found = {}
    for s in spots:
        best = None
        for n in names:
            near = min((meters((s["y"], s["x"]), at) for at in where.get(n, [])), default=None)
            if near is not None and near > 3000:  # 이름만 같은 다른 곳
                continue
            if norm(n) == norm(s["n"]):
                level = 0
            elif bare(n, region) == bare(s["n"], region):
                level = 1
            elif near is not None and near < REACH and (core(s["n"], region) == core(n, region) or nearly(s["n"], n)):
                level = 2
            else:
                continue
            key = (level, near if near is not None else 9999, n)
            best = min(best or key, key)
        if best:
            found[s["i"]] = best
    # 한 이름을 여럿이 고르면 이름이 가장 잘 맞는 쪽만 남긴다. '자연사박물관'(이화여대)이 '서대문자연사박물관' 의 예측을 받았다.
    top = {}
    for level, _, n in found.values():
        top[n] = min(top.get(n, level), level)
    return {i: n for i, (level, _, n) in found.items() if level == top[n]}


def fetch_region(code):
    return code, b.fetch_rows(SVC, areaCd=code[:2], signguCd=code)


def build():
    regions = b.load_regions()
    ask = sorted({r["c"] for r in regions} | {c for old in OLD.values() for c in old})
    b.PACE[SVC]
    with ThreadPoolExecutor(5) as ex:
        got = dict(ex.map(fetch_region, ask))
    return publish(regions, got, b.fetch_rows(b.KOR, arrange="A"))


def publish(regions, got, kor):
    where = locate(kor)
    files, total, hit = {}, 0, 0
    for r in regions:
        rows = got[r["c"]] or [x for c in OLD.get(r["c"], ()) for x in got[c]]
        start, table = days_of(rows)
        path = b.ROOT / "v1" / "r" / f"{r['c']}.json"
        spots = [s for s in json.loads(path.read_text())["k"]["spot"] if "y" in s]
        pairs = match(spots, table, where, r["n"])
        total, hit = total + len(spots), hit + len(pairs)
        files[r["c"]] = dict(v=SCHEMA, d=start, s={i: table[n] for i, n in pairs.items()})
    before = sum(len(json.loads(p.read_text())["s"]) for p in (b.ROOT / "v1" / "crowd").glob("*.json"))
    if not hit or hit < before * 0.7:
        print(f"붐빔 자료가 {before} → {hit} 곳으로 크게 줄어 지난번 것을 둔다")
        return 1
    for code, f in files.items():
        path = b.ROOT / "v1" / "crowd" / f"{code}.json"
        # 한 지역만 빈 응답이 온 날 멀쩡한 예측을 지우지 않는다. 남겨 둔 것은 날짜가 지나면 앱이 알아서 감춘다.
        if f["s"] or not path.exists() or not json.loads(path.read_text())["s"]:
            b.write_json(path, f)
    print(f"붐빔 {hit}/{total}곳, 자료가 없는 지역 {[r['n'] for r in regions if not files[r['c']]['s']]}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(build())
    except (b.Quota, RuntimeError) as e:
        print(f"멈춤: {e or '하루 한도'}")
        sys.exit(1)
