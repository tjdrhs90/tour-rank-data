"""순위에 오른 곳의 소개·이용시간·쉬는 날·요금·주차·사진·반려동물 정보를 v1/info/<지역>.json 으로 낸다.

원천은 한국관광공사 「국문 관광정보 서비스」. 상세는 한 곳에 한 번씩 물어야 하고 기능마다 하루 1,000회라, 앞 순위부터 날마다 조금씩
채운다. 이미 받은 곳은 원천의 고친 날짜(modifiedtime)가 바뀌었을 때만 다시 묻는다. 받은 것은 v1/info 자체에 남아 이어진다.
"""
import argparse
import collections
import html
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import build_data as b
import crowd
from enrich import TYPES, IMAGE, meters, norm, stem

SCHEMA = 1  # 앱 lib/data/info.dart RegionInfo.schema 와 같이 올린다
DAILY = 750  # 기능마다 하루에 물을 곳 수. 한도 1,000회에서 축제·코스(events.py) 몫을 남긴다
FEES = 500  # 입장료(detailInfo2)는 코스가 더 많이 쓴다
OVERVIEW = 420
PHOTOS = 6
COMMON, INTRO, INFO, IMAGES = (f"KorService2/detail{x}2" for x in ("Common", "Intro", "Info", "Image"))
PET = "KorService2/detailPetTour2"
OUT = b.ROOT / "v1" / "info"

# 관광정보 종류 → [(화면에 적을 말, 원천 칸)]
ROWS = {
    "12": (("이용시간", "usetime"), ("쉬는 날", "restdate"), ("주차", "parking")),
    "14": (("이용시간", "usetimeculture"), ("쉬는 날", "restdateculture"), ("요금", "usefee"), ("주차", "parkingculture")),
    "28": (("이용시간", "usetimeleports"), ("쉬는 날", "restdateleports"), ("요금", "usefeeleports"), ("주차", "parkingleports")),
    "32": (("들어가는 시간", "checkintime"), ("나오는 시간", "checkouttime"), ("주차", "parkinglodging")),
    "39": (("영업시간", "opentimefood"), ("쉬는 날", "restdatefood"), ("대표 메뉴", "firstmenu"), ("주차", "parkingfood")),
}
FEE = re.compile(r"^(입장료|관람료|이용료|이용요금|이용 요금|입장요금|관람요금|체험료|시설이용료)$")
PETS = re.compile(r"불가|금지")


def unglue(s):
    """이용시간은 원천에 줄바꿈이 빠져 '18:00[동절기' · '21:00- 입장' 처럼 붙어 온다. 글머리 앞에서 줄을 나눈다."""
    s = re.sub(r"(?<=[^\s(])[ \t]*(?=\[[^\]\n]{1,40}\])", "\n", s)
    s = re.sub(r"(?<=[^\s(])[ \t]*(?=※)", "\n", s)
    # 앞이 띄어져 있으면 '09:00 - 18:00' 일 수 있어, 붙어 있거나 ']' 바로 뒤일 때만 나눈다
    return re.sub(r"(?<=\])[ \t]+(?=- )|(?<=[^\s\d\-(])(?=- )|(?<=\d)(?=- \D)", "\n", s)


def plain(s):
    """꼬리표와 이상한 빈칸을 뗀 글."""
    # 코스 글에는 줄바꿈 대신 '\\n' 두 글자가 그대로 온다
    s = re.sub(r"<br\s*/?>|</p>|</li>|\\n", "\n", s or "", flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ").replace("\u200b", "")
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in s.splitlines()]
    return "\n".join(x for x in lines if x)


def overview(s):
    """첫머리 몇 문장. '◎ 한류의 매력…' 같은 덧붙임은 뺀다. 문장 가운데서 자르지 않는다."""
    s = re.split(r"\n?\s*◎", plain(s))[0].strip()
    if len(s) <= OVERVIEW:
        return s
    cut = max(s.rfind(x, 0, OVERVIEW) for x in ("다. ", "다.\n", "요. ", "요.\n"))
    return s[:cut + 2] if cut > 80 else s[:OVERVIEW].rsplit(" ", 1)[0] + "…"


def link(s):
    """홈페이지 칸에는 꼬리표가 섞여 온다. 주소 하나만 뽑는다."""
    m = re.search(r"https?://[^\s\"'<>]+", s or "")
    return m[0] if m else None


def rows_of(kind, intro, infos=()):
    out = [[label, t] for label, key in ROWS.get(kind, ()) if (t := unglue(plain(intro.get(key))))]
    if fee := next((unglue(plain(x["infotext"])) for x in infos if FEE.match(x["infoname"].strip()) and plain(x["infotext"])), None):
        at = next((i for i, x in enumerate(out) if x[0] == "주차"), len(out))
        out.insert(at, ["요금", fee])
    return [x for x in out if len(x[1]) <= 600]  # 표를 통째로 옮겨 적은 긴 글은 지도에서 보게 둔다


def photos_of(rows, first=None):
    """첫 사진(순위 자료에 이미 있는 것) 말고 더 있는 사진. 유형을 모르면 넣지 않는다."""
    out = []
    for r in rows:
        m, kind = IMAGE.match(r["originimgurl"] or ""), {"Type1": 1, "Type3": 3}.get(r["cpyrhtDivCd"])
        path = m and f"{m[1]}/{m[2]}"
        if path and kind and path != first and [path, kind] not in out:
            out.append([path, kind])
    return out[:PHOTOS]


def pet_of(r):
    """[어디까지, 어떤 조건]. 함께 갈 수 없다는 곳은 None."""
    where = plain(r["acmpyTypeCd"])
    if not where or PETS.search(where):
        return None
    where = "일부 구역만" if "일부" in where else "모든 구역" if re.search(r"전\s?구역", where) else where
    need = ", ".join(x for x in map(str.strip, plain(r["acmpyNeedMtr"]).split(",")) if x not in ("", "기타", "자유이용"))
    notes = [plain(r["acmpyPsblCpam"]), need, unglue(plain(r["etcAcmpyInfo"]))]
    note = "\n".join(dict.fromkeys(x for x in notes if x and x not in ("없음", "-")))
    return [where, note if len(note) <= 400 else note[:400].rsplit("\n", 1)[0]]


class Finder:
    """순위의 곳 → 관광정보 한 줄. 이용시간을 보여 줄 것이라 사진을 붙일 때보다 까다롭게 잇는다."""

    def __init__(self, kor):
        self.grid = collections.defaultdict(list)
        for r in kor:
            r["at"] = float(r["mapy"] or 0), float(r["mapx"] or 0)
            if r["at"][0] > 30:
                self.grid[self._cell(r["at"])].append(r)

    @staticmethod
    def _cell(at):
        return int(at[0] * 50), int(at[1] * 50)  # 약 2km

    def find(self, kind, p, region):
        at = p["y"], p["x"]
        cy, cx = self._cell(at)
        best = None
        for r in (r for dy in (-1, 0, 1) for dx in (-1, 0, 1) for r in self.grid[cy + dy, cx + dx]):
            if r["contenttypeid"] not in TYPES[kind]:
                continue
            far, a, t = meters(at, r["at"]), p["n"], r["title"]
            if kind == "spot":
                level = (0 if norm(a) == norm(t) and far < 3000 else 1 if crowd.bare(a, region) == crowd.bare(t, region) and far < 1500
                         else 2 if far < crowd.REACH and (crowd.core(a, region) == crowd.core(t, region) or crowd.nearly(a, t)) else None)
            else:
                x, y = stem(norm(a)), stem(norm(t))
                level = 0 if x == y and far < 300 else 1 if far < 30 and min(len(x), len(y)) >= 3 and (x in y or y in x) else None
            if level is not None:
                best = min(best or (level, far, r["contentid"], r), (level, far, r["contentid"], r), key=lambda v: v[:3])
        return best and best[3]


def ask(svc, budget, cid, kind=None):
    """한 곳의 상세. 오늘 몫을 다 썼으면 None."""
    if budget[svc] <= 0:
        return None
    budget[svc] -= 1
    q = {} if svc in (COMMON, IMAGES) else dict(contentTypeId=kind)
    try:
        return b.fetch_page(svc, 1, contentId=cid, **q)[1]
    except b.Quota:
        budget[svc] = 0
        return None
    except RuntimeError as e:  # 한 곳이 안 되면 다음 날 다시 묻는다
        print("건너뜀", svc.split("/")[1], str(e).rsplit(":", 1)[-1])
        return None


def old_files():
    out = {}
    for f in OUT.glob("*.json"):
        for e in json.loads(f.read_text())["s"].values():
            out[e["k"]] = e
    return out


def fill(job, old, budget):
    """이미 받은 칸은 두고 모자란 것만 묻는다. 고친 날짜가 바뀌었으면 처음부터."""
    r, rank, kind = job["row"], job["rank"], job["kind"]
    cid, stamp, t = r["contentid"], r["modifiedtime"], r["contenttypeid"]
    was = old.get(cid) or {}
    e = dict(was) if was.get("m") == stamp else {}
    if "d" not in e:
        common, intro = ask(COMMON, budget, cid), ask(INTRO, budget, cid, t)
        if common is None or intro is None:
            return dict(was, k=cid) if was else None  # 새것을 못 받으면 있던 것을 둔다
        infos = ask(INFO, budget, cid, t) if t == "12" else []
        c, i = (common or [{}])[0], (intro or [{}])[0]
        e = dict(k=cid, m=stamp, d=rows_of(t, i, infos or []))
        if text := overview(c.get("overview")):
            e["o"] = text
        if url := link(c.get("homepage")):
            e["w"] = url
    if "g" not in e and kind == "spot" and rank <= 15 and (got := ask(IMAGES, budget, cid)) is not None:
        e["g"] = photos_of(got, job["photo"])
    return e


def load(regions):
    return {r["c"]: json.loads((b.ROOT / "v1" / "r" / f"{r['c']}.json").read_text()) for r in regions}


def jobs_of(regions, files, finder):
    out = []
    for r in regions:
        for kind, rows in files[r["c"]]["k"].items():
            taken = {}
            for p in rows:
                if "y" in p and (row := finder.find(kind, p, r["n"])):
                    job = dict(code=r["c"], id=p["i"], rank=p["r"], kind=kind, row=row, photo=(p.get("p") or [None])[0], name=p["n"])
                    # 한 곳의 정보를 순위의 두 곳이 받으면 이름이 같은 쪽, 그다음 앞 순위에 준다.
                    old = taken.get(row["contentid"])
                    if not old or norm(p["n"]) == norm(row["title"]) != norm(old["name"]):
                        taken[row["contentid"]] = job
            out += taken.values()
    order = {"spot": 0, "food": 1, "cafe": 2, "stay": 3}
    # 관광지 5위가 숙소 1위보다 먼저 궁금하다.
    return sorted(out, key=lambda j: (j["rank"] + 6 * order[j["kind"]], j["code"], order[j["kind"]]))


def write(regions, got, pets, had_pets=False):
    for r in regions:
        path, s = OUT / f"{r['c']}.json", {}
        for j in got.get(r["c"], ()):
            e = dict(j["info"] or dict(k=j["row"]["contentid"]))
            if had_pets:
                e.pop("a", None)
                if a := pets.get(e["k"]):
                    e["a"] = a
            if len(e) > 1:
                s[j["id"]] = e
        b.write_json(path, dict(v=SCHEMA, s=s))


def build(daily, with_pets, kor=None):
    regions = b.load_regions()
    kor = kor or b.fetch_rows(b.KOR, arrange="A")
    if len(kor) < 40000:
        print(f"관광정보가 {len(kor)}줄뿐이라 그만둔다")
        return 1
    jobs, old = jobs_of(regions, load(regions), Finder(kor)), old_files()
    pets = {}
    if with_pets:
        pets = {r["contentid"]: a for r in b.fetch_rows(PET) if (a := pet_of(r))}
    budget = {COMMON: daily, INTRO: daily, INFO: min(daily, FEES), IMAGES: daily}
    for s in budget:
        b.PACE[s]
    with ThreadPoolExecutor(6) as ex:
        for j, e in zip(jobs, ex.map(lambda j: fill(j, old, budget), jobs)):
            j["info"] = e
    got = collections.defaultdict(list)
    for j in jobs:
        got[j["code"]].append(j)
    done = sum(bool(j["info"] and "d" in j["info"]) for j in jobs)
    if done < 0.7 * sum("d" in e for e in old.values()):
        print(f"상세가 {len(old)} → {done} 곳으로 크게 줄어 지난번 것을 둔다")
        return 1
    write(regions, got, pets, had_pets=len(pets) > 1000)
    print(f"상세 {done}/{len(jobs)}곳, 반려동물 {sum(j['row']['contentid'] in pets for j in jobs)}곳")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--daily", type=int, default=DAILY)
    ap.add_argument("--no-pets", action="store_true")
    ap.add_argument("--kor", help="받아 둔 관광정보 파일")
    a = ap.parse_args()
    try:
        sys.exit(build(a.daily, not a.no_pets, json.load(open(a.kor)) if a.kor else None))
    except (b.Quota, RuntimeError) as e:
        print(f"멈춤: {e or '하루 한도'}")
        sys.exit(1)
