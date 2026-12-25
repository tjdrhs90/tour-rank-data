import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import stays  # noqa: E402

REGIONS = [dict(c="1", a="경기도", n="수원시 팔달구"), dict(c="2", a="경기도", n="광주시"), dict(c="3", a="세종특별자치시", n="세종시"),
           dict(c="4", a="서울특별시", n="중구"), dict(c="5", a="부산광역시", n="중구")]


class Nowhere:
    def of(self, code, at):
        return "9" if at[0] == 35 else None


def test_주소의_시도까지_보고_지역을_찾는다():
    row = dict(n="가", d="20261201", u="캠핑장", o="동", g="stay")
    rows = [row | dict(i="a", a="경기도 수원시 팔달구 정조로 1"), row | dict(i="b", a="부산광역시 중구 광복로 1", d="20261202"),
            row | dict(i="c", a="세종특별자치시 연서면 1"), row | dict(i="d", a="모르는 곳", y=35, x=127), row | dict(i="e", a="모르는 곳")]
    out = stays.convert(rows, REGIONS, Nowhere())
    assert [(r["i"], r["c"]) for r in out] == [("b", "5"), ("d", "9"), ("c", "3"), ("a", "1")]
    assert set(out[0]) == {"i", "n", "a", "d", "u", "c"}
