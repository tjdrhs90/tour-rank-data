"""시·군·구마다 다른 지역에서 온 사람 수(하루 평균)를 달과 요일로 모아 v1/visit.json 으로 낸다.

원천은 한국관광공사 「빅데이터 지역별 방문자수」(이동통신 자료로 만든 추정, 한 달쯤 늦다). 일·약속으로 온 사람도 들어 있어
지역끼리 줄을 세우지 않는다(도심 구가 맨 위가 된다). 한 지역 안에서 언제 많고 적은지만 보여 준다.
"""
import calendar
import collections
import datetime
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import build_data as b

SVC = "DataLabService/locgoRegnVisitrDDList"
SCHEMA = 1  # 앱 lib/data/visit.dart VisitData.schema 와 같이 올린다
MONTHS = 13
WEEK_MONTHS = 3  # 요일은 최근 석 달로 낸다. 한 달이면 연휴 하나에 흔들린다
OUTSIDER = ("2", "3")  # 외지인·외국인. 1 은 그 지역에 사는 사람
KEPT = b.ROOT / "history" / "visit.json"  # 달 → 지역 → 월~일 하루 평균


def by_weekday(rows, ym):
    """지역 → [월~일 하루 평균]. 하루라도 빠진 지역은 넣지 않는다."""
    days = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
    total = collections.defaultdict(lambda: collections.defaultdict(float))
    for r in rows:
        if r["touDivCd"] in OUTSIDER and r["baseYmd"].startswith(ym):
            total[r["signguCode"]][r["baseYmd"]] += float(r["touNum"])
    out = {}
    for code, seen in total.items():
        if len(seen) != days:
            continue
        week = [[] for _ in range(7)]
        for d, n in seen.items():
            week[datetime.datetime.strptime(d, "%Y%m%d").weekday()].append(n)
        out[code] = [round(sum(w) / len(w)) for w in week]
    return out


def average(week, ym):
    """요일 평균 → 그 달 하루 평균. 요일마다 날수가 다르다."""
    first, days = calendar.monthrange(int(ym[:4]), int(ym[4:]))
    count = [sum((first + d) % 7 == w for d in range(days)) for w in range(7)]
    return round(sum(a * c for a, c in zip(week, count)) / days)


def merge(kept, months, regions):
    """앱이 받는 모양. a: 달마다 하루 평균(모르는 달은 null), w: 최근 석 달의 요일 평균."""
    out = {}
    for r in regions:
        got = [kept[m].get(r["c"]) or (kept[m].get(r["old"]) if "old" in r else None) for m in months]
        if not got[-1]:
            continue
        recent = [g for g in got[-WEEK_MONTHS:] if g]
        out[r["c"]] = dict(a=[g and average(g, m) for g, m in zip(got, months)],
                           w=[round(sum(g[i] for g in recent) / len(recent)) for i in range(7)])
    return dict(v=SCHEMA, m=months, s=out)


def last_full_month(today):
    """자료가 다 찬 가장 새 달. 마지막 날 자료가 있는지 물어본다."""
    for ym in reversed(b.months_back(f"{today:%Y%m}", 5)[:-1]):
        end = f"{ym}{calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]}"
        if b.fetch_page(SVC, 1, startYmd=end, endYmd=end)[0]:
            return ym
    raise RuntimeError("최근 넉 달 방문자 자료가 없다")


def fetch(ym):
    end = calendar.monthrange(int(ym[:4]), int(ym[4:]))[1]
    return ym, by_weekday(b.fetch_rows(SVC, startYmd=f"{ym}01", endYmd=f"{ym}{end}"), ym)


def build():
    regions = b.load_regions()
    kept = json.loads(KEPT.read_text()) if KEPT.exists() else {}
    b.PACE[SVC]
    months = b.months_back(last_full_month(datetime.date.today()), MONTHS)
    with ThreadPoolExecutor(4) as ex:
        for ym, got in ex.map(fetch, [m for m in months if m not in kept]):
            if len(got) < 200:
                print(f"{ym} 방문자 자료가 {len(got)}곳뿐이라 그만둔다")
                return 1
            kept[ym] = got
    out = merge(kept, months, regions)
    if len(out["s"]) < len(regions) * 0.9:
        print(f"방문자 자료가 이어진 지역이 {len(out['s'])}/{len(regions)} 뿐이라 지난번 것을 둔다")
        return 1
    KEPT.write_text(json.dumps({m: kept[m] for m in months}, separators=(",", ":"), sort_keys=True))
    b.write_json(b.ROOT / "v1" / "visit.json", out)
    print(f"방문자 {months[0]}~{months[-1]}, {len(out['s'])}/{len(regions)}곳")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(build())
    except (b.Quota, RuntimeError) as e:
        print(f"멈춤: {e or '하루 한도'}")
        sys.exit(1)
