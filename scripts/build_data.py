"""한국관광공사 API 두 개를 모아 지역별 순위 JSON 을 만든다.

- 관광지·숙소: 「기초지자체 중심 관광지 정보」 순위에서 숙박과 교통시설을 갈라 다시 매긴다.
- 맛집·카페: 「관광지별 연관 관광지 정보」 에서 그 지역 음식점이 나온 횟수와 앞뒤 순서로 계산한다.

받은 원본은 raw/ 에 두고(커밋 안 함) 끊기면 이어 받는다. 달마다의 순서는 history/ 에 남긴다.
인증키는 환경 변수 DATA_GO_KR_KEY 에서만 읽고, 요청 주소는 로그에 찍지 않는다.
"""
import argparse
import collections
import datetime
import gzip
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from enrich import enrich, meters

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = 1  # 앱 lib/data/models.dart RegionRank.schema 와 같이 올린다
HUB, REL, KOR = "LocgoHubTarService1/areaBasedList1", "TarRlteTarService1/areaBasedList1", "KorService2/areaBasedList2"
KINDS = ("spot", "food", "cafe", "stay")
LIMIT = {"spot": 100, "food": 50, "cafe": 30, "stay": 50}
MONTHS = 13
COORDS = ROOT / "coords.json"  # 맛집·카페 좌표. 상가 파일로 한 번 찾은 것을 남겨 둔다
LINKS_PER_KIND = 5
REORG = "202607"  # 전남광주통합특별시 출범. 이 달부터 새 시군구 코드(regions.json c), 전에는 old 로 묻는다
MIN_SOURCES = 2  # 관광지 한 곳에서만 나온 음식점은 우연일 수 있어 뺀다
# 갈래 이름(카페·숙소)보다 자세히 말해 주는 것이 없으면 비운다
TYPE_LABEL = {
    "자연경관(하천/해양)": "바다·강·계곡", "자연경관(산)": "산", 
    "랜드마크관광": "명소", "종교성지": "절·성당", "역사유적지": "유적지", "웰니스관광": "온천·휴양",
    "육상레저스포츠": "레저", "수상레저스포츠": "물놀이 레저", "기타레저스포츠": "레저", "레저스포츠시설": "레저",
    "기타관광": "명소", "기타문화관광지": "문화", "복합관광시설": "유원지", "카페/찻집": "",
    "전문음식": "전문점", "간이음식": "빵·간식", "외국식": "세계 음식", "음식점기타": "",
    "콘도미니엄": "콘도·리조트", "펜션/민박": "펜션·민박", "기타숙박": "",
    "자연관광": "자연", "문화관광": "문화", "역사관광": "역사", "레저스포츠": "레저", "체험관광": "체험", "숙박": "",
    "체험관광기타": "체험", "농/산/어촌체험": "체험", "공예체험": "체험", "자연생태": "자연", "자연관광(산)": "산",
    "역사유물": "역사", "도시/지역문화관광": "문화", "항공레저스포츠": "레저", "기타쇼핑시설": "쇼핑",
    "전문매장/상가": "쇼핑", "대형마트": "쇼핑", "면세점": "쇼핑", "쇼핑몰": "쇼핑", "백화점": "쇼핑", "호스텔": "모텔·호스텔",
    "모텔": "모텔·호스텔", "도시공원": "공원", "자연공원": "자연휴양림", "전시시설": "전시관", "공연시설": "공연·영화",
}


class Quota(Exception):
    pass


class Pace:
    """서비스마다 요청 사이를 띄운다. 몰아서 물으면 50번쯤에서 막히고 한참 안 풀린다."""

    gap = 0.8

    def __init__(self):
        self.lock, self.next = threading.Lock(), 0.0

    def wait(self, penalty=0.0):
        with self.lock:
            now = time.monotonic()
            at = max(self.next, now + penalty)
            self.next = at + self.gap
        time.sleep(at - now)


PACE = collections.defaultdict(Pace)


def fetch_page(svc, page, **query):
    q = dict(serviceKey=os.environ["DATA_GO_KR_KEY"], MobileOS="ETC", MobileApp="app", _type="json",
             numOfRows=1000, pageNo=page, **query)
    url = f"https://apis.data.go.kr/B551011/{svc}?" + urllib.parse.urlencode(q)
    err, penalty = "?", 0.0
    for attempt in range(6):
        PACE[svc].wait(penalty)
        try:
            text = urllib.request.urlopen(url, timeout=60).read().decode()
            body = json.loads(text)["response"]["body"]
            items = body["items"]["item"] if body["items"] else []
            return int(body["totalCount"]), items if isinstance(items, list) else [items]
        except urllib.error.HTTPError as e:
            detail = e.read()
            if b"PER_SECOND" in detail:  # 초당 한도는 잠깐 쉬면 풀린다
                err, penalty = "초당 한도", 20.0
            elif b"LIMITED_NUMBER" in detail:
                raise Quota(svc) from None
            else:
                err = f"HTTP {e.code}"
        except Exception as e:  # 주소에 키가 들어 있어 예외 내용을 찍지 않는다
            err = type(e).__name__
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"{svc} {query} p{page}: {err}")


def fetch_rows(svc, **query):
    total, rows = fetch_page(svc, 1, **query)
    for page in range(2, (total + 999) // 1000 + 1):
        rows += fetch_page(svc, page, **query)[1]
    if len(rows) != total:
        raise RuntimeError(f"{svc} {query}: {len(rows)}/{total}건")
    return rows


def cached(path, get):
    if path.exists():
        return json.loads(path.read_text())
    rows = get()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False))
    return rows


def fetch(svc, ym, code):
    return cached(ROOT / "raw" / ym / svc.split("/")[0] / f"{code}.json",
                  lambda: fetch_rows(svc, baseYm=ym, areaCd=code[:2], signguCd=code))


def load_regions():
    return json.loads((ROOT / "regions.json").read_text())


def fetch_all(svc, ym, regions):
    """새 시군구 코드 → 행. 개편 전 달은 옛 코드로 받아 새 코드로 바꿔 놓는다."""
    renamed = {r["old"]: r["c"] for r in regions if "old" in r}
    asked = [r.get("old", r["c"]) if ym < REORG else r["c"] for r in regions]
    with ThreadPoolExecutor(5) as ex:
        rows = list(ex.map(lambda c: fetch(svc, ym, c), asked))
    for x in (x for part in rows for x in part if "rlteSignguCd" in x):
        x["rlteSignguCd"] = renamed.get(x["rlteSignguCd"], x["rlteSignguCd"])
    return {r["c"]: part for r, part in zip(regions, rows)}


def closed(name):
    """원천은 '롯데리조트 강동 건축중(2027년06월 완공예정)' 처럼 이름 뒤에 상태를 붙인다.
    '휴관광펜션'·'임시수도기념관'·'임시시장' 은 멀쩡한 이름이라 낱말 앞뒤를 본다."""
    return bool(re.search(r"영업종료|영업중단|폐업|폐점|(건축|공사|휴관|휴업|휴장|철거)중|\s(휴관|휴업|휴장|폐교|폐관)($|[\s(])", clean(name)))


GOLF = re.compile(r"(CC|GC|C\.C|컨트리클럽|골프장|골프클럽|골프리조트|골프앤리조트)($|[\s(])|골프존카운티|파크골프", re.I)
BETTING = re.compile(r"렛츠런CCC|장외발매|스피드존|경륜.*지점")


def not_trip(name, kind):
    """놀러 갈 곳을 고르는 순위라 골프장·대형마트·교통시설·마권 장외발매소는 뺀다. 골프장이 1~3위를 다 차지하는 군도 있다."""
    name = clean(name)
    return kind in ("교통시설", "대형마트") or bool(GOLF.search(name) or BETTING.search(name) or re.search(r"(터미널|정류소|정류장)$", name) and "케이블카" not in name)


def merged(rows, stay=False):
    """한 곳이 여러 줄로 나온 것을 앞 순위 하나로 합친다: 이름이 같고 가까운 것, 한 호텔의 동별 이름."""
    out, seen = [], collections.defaultdict(list)
    for p, at in rows:
        key = re.sub(r"\s\S+동$|^\S+동\s", "", p[1]) if stay else p[1]
        if any(meters(at, x) < 500 for x in seen[key]):
            continue
        seen[key].append(at)
        out.append(p)
    return out


def clean(name):
    """'할리스/속초점' → '할리스 속초점', '대청마루/[한식]' → '대청마루'"""
    name = re.sub(r"\[[^\]]*\]", " ", name).replace("/", " ")
    return re.sub(r"\s+", " ", name).strip()


def short(code):
    return code[:12]


def label(t):
    return TYPE_LABEL.get(t, t)


def rel_kind(row):
    big, small = row["rlteCtgryLclsNm"], row["rlteCtgrySclsNm"]
    if big == "숙박":
        return "stay"
    if big == "음식":
        return "cafe" if small == "카페/찻집" else "food"
    return "spot"


def rank_month(hub, rel):
    """지역 → 갈래 → [(id, 이름, 종류)] 앞 순위부터."""
    small = {}  # 중심 관광지에는 큰 종류만 있어, 연관 자료의 자세한 종류를 붙인다
    score = collections.defaultdict(lambda: collections.defaultdict(float))
    sources = collections.Counter()
    info = {}
    for rows in rel.values():
        for r in rows:
            small[r["rlteTatsCd"]] = r["rlteCtgrySclsNm"]
            kind = rel_kind(r)
            if kind in ("food", "cafe") and not closed(r["rlteTatsNm"]):
                key, cd = (r["rlteSignguCd"], kind), r["rlteTatsCd"]
                score[key][cd] += 1 / (int(r["rlteRank"]) + 4) ** 0.5
                sources[cd] += 1
                info[cd] = (short(cd), clean(r["rlteTatsNm"]), label(r["rlteCtgrySclsNm"]))
    out = {}
    for code, rows in hub.items():
        table = {k: [] for k in KINDS}
        for r in sorted(rows, key=lambda r: int(r["hubRank"])):
            cd = r["hubTatsCd"]
            t = small.get(cd, r["hubCtgryMclsNm"])
            if closed(r["hubTatsNm"]) or r["hubTatsNm"].endswith("역") and r["hubCtgryMclsNm"] == "기타관광":
                continue
            kind = "stay" if r["hubCtgryLclsNm"] == "숙박" else "spot"
            if kind == "spot" and not_trip(r["hubTatsNm"], t):
                continue
            table[kind].append(((short(cd), clean(r["hubTatsNm"]), label(t)), (float(r["mapY"]), float(r["mapX"]))))
        table = {k: merged(v, k == "stay") for k, v in table.items()}
        for kind in ("food", "cafe"):
            s = {cd: v for cd, v in score[(code, kind)].items() if sources[cd] >= MIN_SOURCES}
            table[kind] = [info[cd] for cd in sorted(s, key=lambda cd: (-s[cd], cd))]
        out[code] = {k: v[:LIMIT[k]] for k, v in table.items()}
    return out


def links_of(rel):
    """관광지 id → 함께 간 곳 [(id, 이름, 갈래, 종류, 지역)]. 갈래마다 앞에서 다섯."""
    out = collections.defaultdict(list)
    count = collections.Counter()
    for rows in rel.values():
        for r in sorted(rows, key=lambda r: int(r["rlteRank"])):
            kind, src = rel_kind(r), short(r["tAtsCd"])
            if closed(r["rlteTatsNm"]) or kind == "spot" and not_trip(r["rlteTatsNm"], r["rlteCtgrySclsNm"]) or count[src, kind] >= LINKS_PER_KIND:
                continue
            count[src, kind] += 1
            out[src].append([short(r["rlteTatsCd"]), clean(r["rlteTatsNm"]), kind, label(r["rlteCtgrySclsNm"]), r["rlteSignguCd"]])
    return out


def months_back(ym, n):
    y, m = int(ym[:4]), int(ym[4:])
    out = []
    for _ in range(n):
        out.append(f"{y}{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out[::-1]


def history_path(ym):
    return ROOT / "history" / f"{ym}.json.gz"


def save_history(ym, ranks, kinds=KINDS):
    data = {c: {k: [p[0] for p in t[k]] for k in kinds} for c, t in ranks.items() if t["spot"]}  # 빈 지역은 모름으로 둔다
    with open(history_path(ym), "wb") as f:  # mtime 0: 내용이 같으면 파일도 같게
        f.write(gzip.compress(json.dumps(data, separators=(",", ":")).encode(), mtime=0))


def load_history(ym):
    p = history_path(ym)
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else None


def region_file(code, ym, table, months, hist, links, extra, rev=0):
    """i id, n 이름, t 종류, r 순위, h 달별 순위, y·x 좌표, p [사진, 공공누리 유형], l 함께 간 곳 id.
    함께 간 곳 가운데 이 파일 순위에 없는 곳은 o 에 따로 적는다(k 갈래, c 지역)."""
    def item(kind, i, p):
        h = []
        for m in months:
            past = hist[m].get(code, {}).get(kind)
            h.append(None if past is None else past.index(p[0]) + 1 if p[0] in past else 0)
        d = dict(i=p[0], n=p[1], t=p[2], r=i + 1, h=h, **extra.get(p[0], {}))
        if links.get(p[0]):
            d["l"] = [x[0] for x in links[p[0]]]
        return d
    here = {p[0] for k in KINDS for p in table[k]}
    others = {x[0]: dict(n=x[1], k=x[2], t=x[3], c=x[4], **extra.get(x[0], {}))
              for k in KINDS for p in table[k] for x in links.get(p[0], []) if x[0] not in here}
    return dict(v=SCHEMA, c=code, ym=ym, rev=rev, m=months, o=others,
                k={k: [item(k, i, p) for i, p in enumerate(table[k])] for k in KINDS})


def feed(files):
    """첫 화면용. covers: 지역마다 대표 사진, hot: 지난달보다 크게 오른 곳(갈래마다, 한 지역에 하나)."""
    covers, hot = {}, {k: [] for k in KINDS}
    for f in files:
        shown = [p for p in f["k"]["spot"][:15] if "p" in p]
        # 도시는 1위가 백화점인 곳이 많다. 여행지 사진이 있으면 그것을 먼저 쓴다.
        cover = next((p for p in shown if p["t"] != "쇼핑"), shown[0] if shown else None)
        if cover:
            covers[f["c"]] = dict(n=cover["n"], p=cover["p"])
        for kind in KINDS:
            rises = []
            for p in f["k"][kind][:5]:
                before = p["h"][-2] if len(p["h"]) > 1 else None
                if "p" in p and before and before >= p["r"] + 3:
                    rises.append((math.log(before / p["r"]), dict(c=f["c"], i=p["i"], n=p["n"], t=p["t"], r=p["r"], b=before, p=p["p"])))
            if rises:
                hot[kind].append(max(rises, key=lambda x: x[0]))
    return dict(covers=covers, hot={k: [x[1] for x in sorted(v, key=lambda x: -x[0])[:15]] for k, v in hot.items()})


def went_blank(hub, rel, prev):
    """지난달에 있던 지역인데 원천 응답이 통째로 빈 곳. 한 곳이라도 있으면 멀쩡한 순위를 덮어쓰게 된다.
    순위가 0이 된 것만으로는 못 가린다: 섬은 겨울에 맛집·카페가 정말로 다 빠진다."""
    return [f"{name} 응답이 빈 지역 {len(c)}곳: {c[:10]}" for name, got, kind in (("중심", hub, "spot"), ("연관", rel, "food"))
            if (c := [c for c, t in prev.items() if len(t.get(kind) or []) >= 5 and not got.get(c)])]


def validate(ranks, prev):
    problems = []
    empty = [c for c, t in ranks.items() if not t["spot"]]
    if len(empty) > len(ranks) * 0.05:
        problems.append(f"관광지가 빈 지역 {len(empty)}곳: {empty[:10]}")
    for kind in KINDS:
        n = sum(len(t[kind]) for t in ranks.values())
        if n == 0:
            problems.append(f"{kind} 가 비었다")
        if prev:
            before = sum(len(t.get(kind) or []) for t in prev.values())
            if before and n < before * 0.7:
                problems.append(f"{kind} {before} → {n} 로 급감")
    ids = collections.defaultdict(set)
    for t in ranks.values():
        for kind in KINDS:
            for i, name, _ in t[kind]:
                ids[i].add(name)
    clash = [n for n in ids.values() if len(n) > 1]
    if clash:
        problems.append(f"같은 id 다른 이름 {len(clash)}건: {clash[:3]}")
    return problems, empty


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))


def status(message, ok, **extra):
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    (ROOT / "status.json").write_text(json.dumps(dict(ok=ok, at=now, message=message, **extra), ensure_ascii=False, indent=1) + "\n")
    print(message)


def newest_month(codes):
    """매월 8일쯤 지난달 자료가 나온다. 가장 새 달을 찾는다."""
    today = datetime.date.today()
    for ym in reversed(months_back(f"{today.year}{today.month:02d}", 4)[:-1]):
        # 두 자료가 다 나와야 새 달이다. 하나만 먼저 나온 날은 기다린다.
        if all(fetch_page(svc, 1, baseYm=ym, areaCd=codes[0][:2], signguCd=codes[0])[0] for svc in (HUB, REL)):
            return ym
    raise RuntimeError("최근 석 달 자료가 없다")


def old_photos():
    """사진 자료를 못 받은 달에는 지난번에 붙인 사진을 이어 쓴다."""
    out = {}
    for f in (ROOT / "v1" / "r").glob("*.json"):
        d = json.loads(f.read_text())
        for i, p in [(p["i"], p) for k in d["k"].values() for p in k] + list(d["o"].items()):
            if "p" in p:
                out[i] = p["p"]
    return out


def build(ym):
    regions = load_regions()
    codes = [r["c"] for r in regions]
    if not ym:  # 정해진 날마다 돈다. 이미 낸 달이면 할 일이 없다.
        ym = newest_month(codes)
        if ym <= json.loads((ROOT / "v1" / "version.json").read_text())["ym"]:
            print(f"{ym} 은 이미 냈다")
            return 0
        last = months_back(ym, 2)[0]
        if not history_path(last).exists():
            # 지난달이 비면 오르내림과 '뜨는 곳' 이 다 사라진다. 하루 한도 때문에 오늘은 이것만 채우고 새 달은 다음 날 낸다.
            backfill([last], [HUB, REL])
            status(f"빠진 {last} 을 채움. {ym} 은 다음 실행에서", True)
            return 0
    PACE[HUB], PACE[REL]  # 두 갈래에서 동시에 만들지 않게 미리 만든다
    with ThreadPoolExecutor(2) as ex:
        hub, rel = ex.map(lambda s: fetch_all(s, ym, regions), (HUB, REL))
    ranks, links = rank_month(hub, rel), links_of(rel)
    past = [m for m in months_back(ym, MONTHS)[:-1] if history_path(m).exists()]
    prev = load_history(past[-1]) if past else None
    problems, empty = validate(ranks, prev)
    problems += went_blank(hub, rel, prev or {})
    if problems:
        status("; ".join(problems), False)
        return 1
    known = {r["rlteSignguCd"] for rows in rel.values() for r in rows}
    save_history(ym, ranks)
    # 빠진 달도 자리를 비워 두고 넣는다. 앱이 바로 앞 칸을 '지난달' 로 읽는다.
    months = [m for m in months_back(ym, MONTHS) if not past or m >= past[0]] if past else [ym]
    hist = {m: load_history(m) or {} for m in months}
    try:
        kor = cached(ROOT / "raw" / ym / "kor.json", lambda: fetch_rows(KOR, arrange="A"))
    except (Quota, RuntimeError) as e:
        print(f"사진 자료를 못 받아 지난번 것을 쓴다: {e}")
        kor = []
    coords = json.loads(COORDS.read_text())
    extra = enrich(ranks, hub, kor, coords, ROOT / "raw" / "shops.zip")
    before = old_photos()
    if sum("p" in x for x in extra.values()) < len(before) * 0.7:  # 오류 없이 0건이나 주소 빈 자료가 오는 날도 있다
        print("사진이 크게 줄어 지난번 것을 쓴다")
        for i, p in before.items():
            if i in extra:
                extra[i]["p"] = p
    COORDS.write_text(json.dumps(coords, separators=(",", ":"), sort_keys=True))
    # 같은 달을 고쳐 낼 때도 이미 받은 앱이 다시 받게 하는 발행 번호
    rev = int(datetime.datetime.now(datetime.timezone.utc).strftime("%y%m%d%H%M"))
    files = [region_file(c, ym, ranks[c], months, hist, links, extra, rev) for c in codes]
    for f in files:
        write_json(ROOT / "v1" / "r" / f"{f['c']}.json", f)
    names = [{k: r[k] for k in "can"} for r in regions]
    write_json(ROOT / "v1" / "feed.json", dict(v=SCHEMA, ym=ym, rev=rev, regions=names, **feed(files)))
    write_json(ROOT / "v1" / "regions.json", names)
    write_json(ROOT / "v1" / "version.json", dict(v=SCHEMA, ym=ym, rev=rev))  # 항상 마지막
    status(f"{ym} {len(codes)}개 지역", True, empty=empty, unknown_regions=sorted(known - set(codes)))
    return 0


def backfill(months, svcs):
    """지난 달 순서를 history 에 채운다. 하루 한도에 걸리면 받은 데까지 두고 멈춘다."""
    regions = load_regions()
    for ym in months:
        hub = fetch_all(HUB, ym, regions)
        rel = fetch_all(REL, ym, regions) if REL in svcs else {}
        # 연관 자료가 없으면 맛집·카페는 '순위 밖'이 아니라 '모름'이라 아예 적지 않는다.
        save_history(ym, rank_month(hub, rel), KINDS if rel else ("spot", "stay"))
        print(ym, "채움", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--month")
    ap.add_argument("--backfill", nargs="*", default=[])
    ap.add_argument("--hub-only", action="store_true")
    a = ap.parse_args()
    try:
        if a.backfill:
            backfill(a.backfill, [HUB] if a.hub_only else [HUB, REL])
        else:
            sys.exit(build(a.month))
    except (Quota, RuntimeError) as e:
        status(f"멈춤: {'하루 한도 ' if isinstance(e, Quota) else ''}{e}", False)
        sys.exit(1)
