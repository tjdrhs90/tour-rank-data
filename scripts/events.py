"""열리는 중이거나 곧 열릴 축제(v1/fest.json)와 지역을 지나는 여행 코스(v1/course/<지역>.json).

원천은 한국관광공사 「국문 관광정보 서비스」. 코스는 들르는 곳을 한 코스에 한 번씩 물어야 해서 날마다 조금씩 채운다.
코스에는 지역이 적혀 있지 않아, 들르는 곳이 있는 지역마다 넣는다.
"""
import argparse
import collections
import datetime
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import build_data as b
from enrich import image_of, meters
from info import COMMON, INFO, INTRO, ask, link, overview, plain, unglue

SCHEMA = 1  # 앱 lib/data/event.dart 의 schema 와 같이 올린다
FEST = "KorService2/searchFestival2"
LONG = 200  # 이보다 길면 축제가 아니라 상설 공연이다
STOPS = 2  # 한 지역에 이만큼은 들러야 그 지역 코스다
FEST_ROWS = (("장소", "eventplace"), ("시간", "playtime"), ("요금", "usetimefestival"), ("나이", "agelimit"))
COURSE_ROWS = (("거리", "distance"), ("걸리는 시간", "taketime"))
KEPT = b.ROOT / "history" / "course.json"  # 코스 번호 → 받아 둔 것


def day(s):
    return datetime.datetime.strptime(s, "%Y%m%d").date()


def shown(rows, today):
    """끝나지 않은 축제. 날짜가 이상하거나 취소된 것, 상설 공연은 뺀다."""
    out = []
    for r in rows:
        try:
            a, z = day(r["eventstartdate"]), day(r["eventenddate"])
        except (ValueError, TypeError, KeyError):
            continue
        if a <= z and z >= today and (z - a).days <= LONG and not re.search(r"취소|연기", r["title"]):
            out.append(r)
    return sorted(out, key=lambda r: (r["eventstartdate"], r["eventenddate"], r["contentid"]))


class Where:
    """좌표나 코드 → 우리 시·군·구. 원천에는 '수원시' 처럼 구가 없는 코드가 섞여 있다."""

    def __init__(self, files):
        self.codes = set(files)
        self.points = [(p["y"], p["x"], c) for c, f in files.items() for k in f["k"].values() for p in k if "y" in p]

    def of(self, code, at):
        if code in self.codes:
            return code
        near = min(((meters(at, p[:2]), p[2]) for p in self.points if abs(p[0] - at[0]) < .2 and abs(p[1] - at[1]) < .2), default=None)
        return near[1] if near and near[0] < 10000 else None


def spot(r):
    out = {}
    y, x = float(r.get("mapy") or 0), float(r.get("mapx") or 0)
    if 32 < y < 39.5 and 123 < x < 132.5:
        out.update(y=round(y, 5), x=round(x, 5))
    if p := image_of(r):
        out["p"] = p
    return out


def festival(r, code, common, intro):
    out = dict(i=r["contentid"], m=r["modifiedtime"], n=plain(r["title"]), c=code, a=r["eventstartdate"], b=r["eventenddate"], **spot(r))
    out["d"] = [[label, t] for label, key in FEST_ROWS if (t := unglue(plain(intro.get(key)))) and len(t) <= 600]
    if ad := plain(f"{r['addr1']} {r['addr2']}"):
        out["ad"] = ad
    if text := overview(common.get("overview")):
        out["o"] = text
    if url := link(common.get("homepage")) or link(intro.get("eventhomepage")):
        out["w"] = url
    return out


def festivals(rows, where, today, budget):
    path = b.ROOT / "v1" / "fest.json"
    old = {f["i"]: f for f in json.loads(path.read_text())["s"]} if path.exists() else {}
    todo = []
    for r in shown(rows, today):
        at = float(r["mapy"] or 0), float(r["mapx"] or 0)
        if code := where.of(r["lDongRegnCd"] + r["lDongSignguCd"], at):
            todo.append((r, code))

    def one(job):
        r, code = job
        was = old.get(r["contentid"])
        if was and was["m"] == r["modifiedtime"]:
            return was
        common, intro = ask(COMMON, budget, r["contentid"]), ask(INTRO, budget, r["contentid"], "15")
        fresh = festival(r, code, (common or [{}])[0], (intro or [{}])[0])
        return fresh if common is not None and intro is not None else fresh | dict(m="")  # 다음에 상세를 다시 묻는다
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(one, todo))


def stops(rows, places):
    """코스가 들르는 곳. 사진과 좌표는 관광정보 목록에서 찾는다."""
    out = []
    for r in sorted(rows, key=lambda r: int(r.get("subnum") or 0)):
        if name := plain(r.get("subname")):
            got = places.get(r.get("subcontentid"))
            s = dict(n=name, **(spot(got) if got else {}))
            if text := overview(r.get("subdetailoverview")):
                s["o"] = text
            if got:
                s["k"] = got["contentid"]
            out.append(s)
    return out


def courses(rows, places, budget):
    kept = json.loads(KEPT.read_text()) if KEPT.exists() else {}
    out = {}

    def one(r):
        cid = r["contentid"]
        was = kept.get(cid) or {}
        c = dict(was) if was.get("m") == r["modifiedtime"] else dict(m=r["modifiedtime"])
        if "t" not in c:
            got = ask(INFO, budget, cid, "25")
            if got is None:
                return cid, was or None
            c["t"] = stops(got, places)
        if "d" not in c and c["t"] and (intro := ask(INTRO, budget, cid, "25")) is not None:
            c["d"] = [[label, t] for label, key in COURSE_ROWS if (t := plain((intro or [{}])[0].get(key)))]
        c.update(i=cid, n=plain(r["title"]))
        if p := image_of(r):
            c["p"] = p
        return cid, c
    with ThreadPoolExecutor(4) as ex:
        for cid, c in ex.map(one, sorted(rows, key=lambda r: r["modifiedtime"], reverse=True)):
            if c:
                out[cid] = c
    return out


def by_region(got, places, where):
    out = collections.defaultdict(list)
    for c in got.values():
        if len(c.get("t") or ()) < 2:
            continue
        count = collections.Counter(code for s in c["t"] if (r := places.get(s.get("k")))
                                    and (code := where.of(r["lDongRegnCd"] + r["lDongSignguCd"], r["at"])))
        show = {k: v for k, v in c.items() if k != "m"} | dict(t=[{k: v for k, v in s.items() if k != "k"} for s in c["t"]])
        for code, n in count.items():
            if n >= STOPS:
                out[code].append((-n / len(c["t"]), c["i"], show))
    return {code: [x[2] for x in sorted(v, key=lambda x: x[:2])] for code, v in out.items()}


def build(daily, course_daily, kor=None):
    today = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).date()
    files = {r["c"]: json.loads((b.ROOT / "v1" / "r" / f"{r['c']}.json").read_text()) for r in b.load_regions()}
    where = Where(files)
    kor = kor or b.fetch_rows(b.KOR, arrange="A")
    if len(kor) < 40000:
        print(f"관광정보가 {len(kor)}줄뿐이라 그만둔다")
        return 1
    places = {}
    for r in kor:
        r["at"] = float(r["mapy"] or 0), float(r["mapx"] or 0)
        places[r["contentid"]] = r
    for s in (COMMON, INTRO, INFO):
        b.PACE[s]
    start = f"{today - datetime.timedelta(days=LONG):%Y%m%d}"
    fest = festivals(b.fetch_rows(FEST, eventStartDate=start, arrange="A"), where, today, {COMMON: daily, INTRO: daily})
    if not fest:  # 한겨울에도 해맞이·눈꽃 축제가 있다
        print("축제가 한 곳도 없어 지난번 것을 둔다")
        return 1
    b.write_json(b.ROOT / "v1" / "fest.json", dict(v=SCHEMA, s=fest))
    got = courses([r for r in kor if r["contenttypeid"] == "25"], places, {INFO: course_daily, INTRO: course_daily // 4})
    KEPT.write_text(json.dumps(got, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    regional = by_region(got, places, where)
    for code in files:
        b.write_json(b.ROOT / "v1" / "course" / f"{code}.json", dict(v=SCHEMA, s=regional.get(code, [])))
    print(f"축제 {len(fest)}곳, 코스 {len(got)}개, 코스가 있는 지역 {len(regional)}곳")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily", type=int, default=140)
    ap.add_argument("--courses", type=int, default=400)
    ap.add_argument("--kor", help="받아 둔 관광정보 파일")
    a = ap.parse_args()
    try:
        sys.exit(build(a.daily, a.courses, json.load(open(a.kor)) if a.kor else None))
    except (b.Quota, RuntimeError) as e:
        print(f"멈춤: {e or '하루 한도'}")
        sys.exit(1)
