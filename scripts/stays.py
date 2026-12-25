"""새로 허가 난 숙소와 캠핑장(v1/stay.json). 공개 저장소 new-shop-data 의 것을 이 앱의 시·군·구로 다시 나눈다.

저쪽은 '수원시' 까지만 나누는데 여기는 '수원시 팔달구' 까지 나눈다. 주소로 찾고, 없으면 좌표로 찾는다.
"""

import json
import sys
import urllib.request

import build_data as b
from events import Where

SOURCE = "https://tjdrhs90.github.io/new-shop-data/v1/"
SCHEMA = 1


def by_address(regions):
    """긴 이름부터. '수원시 팔달구' 가 '수원시' 보다 먼저 걸려야 한다."""
    names = sorted(((f"{r['a']} {r['n']} ", r["c"]) for r in regions), key=lambda x: -len(x[0]))
    whole = {}  # 세종처럼 시·군·구가 하나뿐인 시·도
    for r in regions:
        whole.setdefault(r["a"], []).append(r["c"])
    names += [(f"{a} ", c[0]) for a, c in whole.items() if len(c) == 1]
    return lambda address: next((c for head, c in names if (address + " ").startswith(head)), None)


def convert(rows, regions, where):
    find, out = by_address(regions), []
    for r in rows:
        code = find(r.get("a", "")) or ("y" in r and where.of("", (r["y"], r["x"]))) or None
        if code:
            out.append({k: r[k] for k in ("i", "n", "a", "d", "u", "y", "x") if k in r} | dict(c=code))
    return sorted(out, key=lambda r: (r["d"], r["i"]), reverse=True)


def get(name):
    with urllib.request.urlopen(SOURCE + name, timeout=30) as res:
        return json.load(res)


def main():
    regions = b.load_regions()
    rows, day = get("stay.json")["s"], get("index.json")["d"]
    files = {r["c"]: json.loads((b.ROOT / "v1" / "r" / f"{r['c']}.json").read_text()) for r in regions}
    out = convert(rows, regions, Where(files))
    if len(out) < 200 or len(out) < len(rows) * .95:
        print(f"{len(rows)}곳 가운데 {len(out)}곳만 지역을 찾아 그만둔다")
        return 1
    b.write_json(b.ROOT / "v1" / "stay.json", dict(v=SCHEMA, d=day, s=out))
    print(f"새 숙소 {len(out)}/{len(rows)}곳, 자료 날짜 {day}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
