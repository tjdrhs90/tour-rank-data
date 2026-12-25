import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import enrich as e

HERE = (38.2, 128.5)
FAR = (38.3, 128.6)


def finder(*items):
    f = e.Finder()
    for name, at in items:
        f.add(name, at)
    return f


def test_지점_이름이_조금_달라도_찾는다():
    assert finder(("청초수물회", HERE)).find("청초수물회 속초본점") == HERE
    assert finder(("스타벅스커피 하남미사DT점", HERE)).find("스타벅스 하남미사DT점") == HERE


def test_어느_가게인지_모르면_찍지_않는다():
    assert finder(("순이네", HERE), ("순이네", FAR)).find("순이네") is None
    assert finder(("스타벅스 속초점", HERE)).find("스타벅스 양양점") is None


def kor(title, kind, at=HERE, img="https://tong.visitkorea.or.kr/cms/resource/1/1_image2_1.jpg", right="Type1"):
    return dict(title=title, contenttypeid=kind, mapy=str(at[0]), mapx=str(at[1]), firstimage=img, cpyrhtDivCd=right,
                lDongRegnCd="51", lDongSignguCd="210")


def test_사진은_가깝고_종류가_맞을_때만():
    photos = e.Photos([kor("석촌호수", "12"), kor("데상트 동성로점", "38"), kor("낙산사(양양)", "12", FAR)])
    assert photos.near("cafe", "엔제리너스 석촌호수점", HERE) is None
    assert photos.near("spot", "동성로", HERE) is None
    assert photos.near("spot", "석촌호수", HERE) == ["resource/1/1_image2_1.jpg", 1]
    assert photos.near("spot", "낙산사", HERE) is None


def test_저작권_유형을_모르는_사진은_쓰지_않는다():
    assert e.image_of(kor("가", "12", right="")) is None
    assert e.image_of(kor("가", "12", right="Type3"))[1] == 3
