import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import info as f

HERE = (37.5, 127.0)


def row(title, t="12", at=HERE, cid="1", m="1"):
    return dict(title=title, contenttypeid=t, mapy=str(at[0]), mapx=str(at[1]), contentid=cid, modifiedtime=m)


def find(kind, name, *rows, region="속초시"):
    r = f.Finder(list(rows)).find(kind, dict(n=name, y=HERE[0], x=HERE[1]), region)
    return r and r["title"]


def test_그_안의_시설에는_이용시간을_붙이지_않는다():
    assert find("spot", "성호공원 풋살장", row("성호공원")) is None
    assert find("spot", "대둔산", row("대둔산케이블카")) is None
    assert find("spot", "속초해변", row("속초해수욕장")) == "속초해수욕장"
    assert find("spot", "월화거리", row("강릉 월화거리"), region="강릉시") == "강릉 월화거리"
    assert find("spot", "경복궁", row("경복궁 별빛야행", cid="0"), row("경복궁", cid="2")) == "경복궁"


def test_음식점은_종류와_자리까지_본다():
    near = (37.5004, 127.0)  # 44m
    assert find("food", "신승반점 본점", row("신승반점", "39")) == "신승반점"
    assert find("food", "성심당케익부띠끄 본점", row("성심당", "39", near)) is None
    assert find("food", "불국사", row("불국사", "12")) is None


def test_글을_다듬는다():
    assert f.plain("09:00~18:00<br />(입장 17:00)&nbsp;<b>월</b>") == "09:00~18:00\n(입장 17:00) 월"
    assert f.overview("궁궐이다.\n\n◎ 한류의 매력을 만나는 여행 정보\n투나잇쇼") == "궁궐이다."
    long = f.overview("아주 긴 설명이다. " * 80)
    assert len(long) <= f.OVERVIEW and long.endswith("다.")
    assert f.link('<a href="https://a.kr/b" target="_blank">x</a>') == "https://a.kr/b" and f.link("없음") is None


def test_칸을_고른다():
    infos = [dict(infoname="입장료", infotext="3,000원"), dict(infoname="화장실", infotext="있음")]
    assert f.rows_of("12", dict(usetime="9시", restdate="", parking="가능"), infos) == [["이용시간", "9시"], ["요금", "3,000원"], ["주차", "가능"]]
    assert f.rows_of("39", dict(opentimefood="11시", firstmenu="물회")) == [["영업시간", "11시"], ["대표 메뉴", "물회"]]
    assert f.rows_of("12", dict(usetime="가" * 700)) == []


def test_사진은_유형을_아는_것만_첫_사진을_빼고():
    def img(n, t="Type1"):
        return dict(originimgurl=f"https://tong.visitkorea.or.kr/cms/resource/{n}_image2_1.jpg", cpyrhtDivCd=t)
    assert f.photos_of([img(1), img(2, "Type3"), img(3, ""), img(2, "Type3")], "resource/1_image2_1.jpg") == [["resource/2_image2_1.jpg", 3]]


def pet(where, **kw):
    return dict(acmpyTypeCd=where, acmpyPsblCpam="", acmpyNeedMtr="", etcAcmpyInfo="") | kw


def test_반려동물():
    assert f.pet_of(pet("전구역 동반가능", acmpyPsblCpam="전 견종", acmpyNeedMtr="목줄 착용")) == ["모든 구역", "전 견종\n목줄 착용"]
    assert f.pet_of(pet("일부구역 동반가능"))[0] == "일부 구역만"
    assert f.pet_of(pet("동반불가")) is None and f.pet_of(pet("")) is None


def test_하루_몫을_다_쓰면_있던_것을_두고_고친_날짜가_같으면_묻지_않는다(monkeypatch):
    asked = []

    def page(svc, no, **q):
        asked.append(svc)
        return 1, [] if svc == f.INFO else [dict(overview="새 소개", homepage="", usetime="9시")]
    monkeypatch.setattr(f.b, "fetch_page", page)
    job = dict(row=row("가", m="2"), rank=20, kind="spot", photo=None)
    old = {"1": dict(k="1", m="1", d=[], o="옛 소개")}
    assert f.fill(job, old, dict.fromkeys((f.COMMON, f.INTRO, f.INFO, f.IMAGES), 0))["o"] == "옛 소개" and not asked
    new = f.fill(job, old, dict.fromkeys((f.COMMON, f.INTRO, f.INFO, f.IMAGES), 9))
    assert new["o"] == "새 소개" and new["m"] == "2" and len(asked) == 3
    asked.clear()
    assert f.fill(job, {"1": new}, dict.fromkeys((f.COMMON, f.INTRO, f.INFO, f.IMAGES), 9)) == new and not asked


def test_붙어_온_글머리에서_줄을_나눈다():
    assert f.unglue("[하절기(3~10월)]09:00~18:00[동절기(11~2월)]- 09:00~17:00※ 입장은 1시간 전") == (
        "[하절기(3~10월)]09:00~18:00\n[동절기(11~2월)]\n- 09:00~17:00\n※ 입장은 1시간 전"
    )
    assert f.unglue("- 11:00~21:00- 입장 마감 20:00") == "- 11:00~21:00\n- 입장 마감 20:00"
    for same in ("09:00 - 18:00", "09:00- 18:00", "02-123-4567", "[개인]\n- 어른 3,000원\n※ 무료", "가능(※ 유료)"):
        assert f.unglue(same) == same


def test_글자로_온_줄바꿈과_기타를_정리한다():
    assert f.plain(r"정원이다. \n&lt;거문고&gt; 소리") == "정원이다.\n<거문고> 소리"
    row = dict(acmpyTypeCd="전구역 동반가능", acmpyPsblCpam="", acmpyNeedMtr="입마개 착용,목줄 착용,기타", etcAcmpyInfo="")
    assert f.pet_of(row) == ["모든 구역", "입마개 착용, 목줄 착용"]
