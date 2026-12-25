"""순위에 오른 곳에 좌표와 사진을 붙인다.

- 관광지·숙소 좌표는 순위 원천(mapX·mapY)에 들어 있다.
- 사진은 관광공사 「국문 관광정보」. 공공누리 1유형(자유)과 3유형(변경 금지)이 섞여 있어 유형을 같이 적는다.
- 맛집·카페 좌표는 같은 자료나 소상공인시장진흥공단 「상가(상권)정보」 에서 찾는다. 상가 파일은 350MB 라
  분기마다 사람이 raw/shops.zip 으로 받아 두고 돌리면 coords.json 에 남고, Actions 는 그것을 쓴다.
"""
import collections
import csv
import io
import json
import math
import re
import zipfile

IMAGE = re.compile(r"^https?://tong\.visitkorea\.or\.kr/cms/(resource|resource_photo)/(.+)$")
BRANDS = (("스타벅스커피", "스타벅스"), ("메가엠지씨커피", "메가커피"), ("메가mgc커피", "메가커피"), ("투썸플레이스커피", "투썸플레이스"),
          ("컴포즈커피", "컴포즈"), ("이디야커피", "이디야"), ("할리스커피", "할리스"), ("엔제리너스커피", "엔제리너스"),
          ("탐앤탐스커피", "탐앤탐스"), ("드라이브스루", "dt"), ("dt점", "점"), ("dt", ""))
TAIL = re.compile(r"(본점|직영점|지점|점|본관|별관)$")
CHAIN = re.compile(r"스타벅스|메가커피|투썸|컴포즈|이디야|할리스|엔제리너스|맥도날드|롯데리아|버거킹|파리바게|뚜레쥬르|빽다방|파스쿠찌|폴바셋|공차|던킨|kfc|맘스터치")


def norm(s):
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", "", s.lower())
    s = re.sub(r"[^0-9a-z가-힣]", "", s)
    for a, b in BRANDS:
        s = s.replace(a, b)
    return s


def stem(s):
    return TAIL.sub("", s)


def brand(name):
    """'모이핀 오션점' → '모이핀'"""
    words = name.split()
    return norm(" ".join(words[:-1]) if len(words) > 1 and words[-1].endswith(("점", "관")) else name)


def meters(a, b):
    return math.hypot((a[0] - b[0]) * 111000, (a[1] - b[1]) * 88800)


def one_spot(points, within=150):
    """여러 점이 사실상 한 곳이면 그 점, 흩어져 있으면 None(어느 가게인지 모른다)."""
    if points and all(meters(points[0], p) < within for p in points):
        return points[0]
    return None


# 관광정보의 종류 번호: 12 관광지 14 문화시설 28 레포츠 32 숙박 39 음식점(카페 포함)
TYPES = {"spot": ("12", "14", "28"), "food": ("39",), "cafe": ("39",), "stay": ("32",)}


class Finder:
    """한 지역의 이름 → 좌표 찾기."""

    def __init__(self):
        self.names = collections.defaultdict(list)

    def add(self, name, point):
        n = norm(name)
        if len(n) >= 2 and point[0] > 30:
            self.names[n].append(point)

    def find(self, name, branches=False):
        """[branches] 이 지역 순위에 같은 상호의 다른 지점도 있다. 상호만 같은 자리는 어느 지점인지 모른다."""
        n = norm(name)
        if hit := one_spot(self.names.get(n)):
            return hit
        s = stem(n)
        same = [p for k, ps in self.names.items() if stem(k) == s for p in ps]
        if hit := one_spot(same):
            return hit
        words = name.split()
        if len(words) > 1 and words[-1].endswith(("점", "관")) and not branches and not CHAIN.search(n):
            head = norm(" ".join(words[:-1]))  # '청초수물회 속초본점' → '청초수물회'
            if len(head) >= 3 and (hit := one_spot([p for k, ps in self.names.items() if k == head or stem(k) == head for p in ps])):
                return hit
        if len(s) >= 4:
            near = [p for k, ps in self.names.items() if s in k or (len(k) >= 5 and k in n and not branches) for p in ps]
            return one_spot(near)
        return None


def image_of(row):
    m = IMAGE.match(row["firstimage"] or "")
    kind = {"Type1": 1, "Type3": 3}.get(row["cpyrhtDivCd"])  # 유형을 모르는 사진은 쓰지 않는다
    return [m[1] + "/" + m[2], kind] if m and kind else None


SYNONYMS = (("벽화마을", "마을"), ("해수욕장", "해변"), ("컨트리클럽", "cc"), ("골프클럽", "cc"), ("gc", "cc"))
MARKET = re.compile(r"(시장|장터)$")


def spot_name(s):
    s = norm(s)
    for a, b in SYNONYMS:
        s = s.replace(a, b)
    return s


# 관광정보 제목이 순위 이름보다 길 때, 그 안의 딴 시설을 찍은 사진인 경우
INSIDE = re.compile(r"(도서관|박물관|전시관|아이스링크|찜질방|야영장|캠핑장|체험장|동물원|모노레일|수련원|터미널|뮤지엄|자료실|온천|스파|썰매장|서핑|역|거리|골목)$")
MALL = re.compile(r"스타필드|롯데몰|아울렛|백화점|아이파크몰|타임스퀘어|프리미엄|쇼핑몰")


def other_market(a, b):
    """구로시장과 남구로시장, 중앙시장과 목포신중앙시장은 다른 곳이다."""
    return a.endswith("시장") and b.endswith(a) and (len(b) - len(a) == 1 or b[: -len(a)].endswith("신"))


def same_place(name, title):
    a, b = stem(norm(name)), stem(norm(title))
    if a == b:
        return True
    if min(len(a), len(b)) < 2 or not (a in b or b in a):
        return False
    if b in a or re.search(r"[·&/＆]", title):  # '오죽헌·시립박물관' 은 두 곳을 함께 적은 제목
        return True
    before, after = b.split(a, 1)
    if MALL.search(name):  # '볼베어파크 롯데몰 은평점' 은 입점한 가게
        return False
    if other_market(a, b):
        return False
    return not INSIDE.search(after)


def alike(name, title):
    """관광지 이름이 조금 다르게 적힌 것. '속초해변'='속초해수욕장', '이응다리'='금강보행교(이응다리)'.

    글자가 빠진 것만 받는다. 바뀐 것까지 받으면 월계어린이공원에 하계어린이공원 사진이 붙는다.
    """
    a = spot_name(name)

    def close(b):
        if min(len(a), len(b)) < 3 or re.findall(r"\d+", a) != re.findall(r"\d+", b) or ("어린이" in a) != ("어린이" in b):
            return False
        if other_market(a, b) or other_market(b, a):
            return False
        short, long = sorted((a, b), key=len)
        rest = iter(long)
        return all(c in rest for c in short) and len(short) / len(long) >= 0.75

    # 괄호 안은 별칭일 때도, 지역 이름일 때도 있다. '미륵암(의정부)' 은 의정부의 모든 가게와 통한다.
    return close(spot_name(title)) or any(close(spot_name(x)) for x in re.findall(r"\(([^)]+)\)", title))


class Photos:
    """이름이 통하고 가까이 있는 관광정보의 사진."""

    def __init__(self, kor):
        self.grid = collections.defaultdict(list)
        self.region = collections.defaultdict(list)
        for r in kor:
            r["at"] = (float(r["mapy"] or 0), float(r["mapx"] or 0))
            r["img"] = image_of(r)
            self.region[r["lDongRegnCd"] + r["lDongSignguCd"]].append(r)
            if r["img"]:
                self.grid[self._cell(r["at"])].append(r)

    @staticmethod
    def _cell(at):
        return int(at[0] * 50), int(at[1] * 50)  # 약 2km

    def near(self, kind, name, at):
        """카페에 '석촌호수' 사진, 거리에 옷가게 사진이 붙지 않게 갈래마다 볼 종류를 가린다."""
        reach = 1500 if kind == "spot" else 300
        exact = norm(name)
        cy, cx = self._cell(at)
        def fits(r):
            if r["contenttypeid"] in TYPES[kind]:
                return same_place(name, r["title"]) or kind == "spot" and alike(name, r["title"])
            if kind != "spot":
                return False
            title = norm(r["title"])
            # 전통시장은 쇼핑으로 분류돼 있다. '정관장 모래내시장점' 같은 가게는 끝 글자로 가린다.
            return stem(title) == stem(exact) or bool(MARKET.search(exact)) and title.endswith(exact)

        found = [r for dy in (-1, 0, 1) for dx in (-1, 0, 1) for r in self.grid[cy + dy, cx + dx]
                 if meters(at, r["at"]) < reach and fits(r)]
        found.sort(key=lambda r: (norm(r["title"]) != exact, meters(at, r["at"])))
        return found[0]["img"] if found else None


def shop_rows(path):
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if not info.filename.lower().endswith(".csv"):
                continue
            for r in csv.DictReader(io.TextIOWrapper(z.open(info), "utf-8-sig", errors="replace")):
                if r["상권업종대분류명"] in ("음식", "소매"):
                    yield r


def enrich(ranks, hub, kor, coords, shops_path=None):
    """id → {"y","x"[,"p"]}. coords(맛집·카페 좌표)는 새로 찾은 만큼 늘어난다."""
    photos = Photos(kor)
    out = {}
    finders = collections.defaultdict(Finder)
    if shops_path and shops_path.exists():
        for r in shop_rows(shops_path):
            at = (float(r["위도"] or 0), float(r["경도"] or 0))
            finders[r["시군구코드"]].add(r["상호명"] + " " + r["지점명"], at)
            if r["지점명"]:
                finders[r["시군구코드"]].add(r["상호명"], at)
    kor_finders = collections.defaultdict(Finder)
    for code, rows in photos.region.items():
        for r in rows:
            if r["contenttypeid"] in ("39", "38"):
                kor_finders[code].add(r["title"], r["at"])
    for rows in hub.values():
        for r in rows:
            out[r["hubTatsCd"][:12]] = {"y": round(float(r["mapY"]), 5), "x": round(float(r["mapX"]), 5)}
    for code, table in ranks.items():
        brands = collections.Counter(brand(p[1]) for k in ("food", "cafe") for p in table[k])
        for kind in ("food", "cafe"):
            for i, name, _ in table[kind]:
                if i in out:
                    continue
                many = brands[brand(name)] > 1
                at = kor_finders[code].find(name, many) or finders[code].find(name, many)
                if many and not at and finders:  # 상가 파일이 있을 때만 예전에 잘못 찾은 것을 지울 수 있다
                    coords.pop(i, None)
                if at:
                    coords[i] = [round(at[0], 5), round(at[1], 5)]
                if i in coords:
                    out[i] = {"y": coords[i][0], "x": coords[i][1]}
        for kind, rows in table.items():
            for i, name, _ in rows:
                if i in out and (img := photos.near(kind, name, (out[i]["y"], out[i]["x"]))):
                    out[i]["p"] = img
    return out
