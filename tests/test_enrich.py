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


def test_이름이_조금_다른_관광지와_전통시장():
    photos = e.Photos([kor("부산 자갈치시장", "38"), kor("정관장 모래내시장점", "38")])
    assert photos.near("spot", "자갈치시장", HERE)
    assert photos.near("spot", "모래내시장", HERE) is None
    assert e.alike("속초해변", "속초해수욕장")
    assert e.alike("이응다리", "금강보행교(이응다리)")
    assert e.alike("에딘버러CC", "에딘버러컨트리클럽")
    assert not e.alike("부산항 제1부두", "부산항 제2부두")
    assert not e.alike("부산북구문화빙상센터", "부산북구문화예술회관")
    assert not e.alike("월계어린이공원", "하계어린이공원")
    assert not e.alike("와글아이 의정부점", "미륵암(의정부)")
    assert not e.alike("원주소금산출렁다리", "원주 소금산 울렁다리")


def test_큰_곳_안의_딴_시설_사진은_쓰지_않는다():
    for name, title in (("전주한옥마을", "전주한옥마을 도서관"), ("수원월드컵경기장", "수원 월드컵경기장 축구박물관"),
                        ("감천문화마을", "감천문화마을 어린왕자 전시관"), ("스타필드 고양", "슈팅볼링클럽 스타필드고양점"),
                        ("롯데몰 은평점", "볼베어파크 롯데몰 은평점"), ("구로시장", "남구로시장"), ("중앙시장", "목포 신중앙시장")):
        assert not e.same_place(name, title) and not e.alike(name, title), name
    for name, title in (("용문사", "양평 용문사 은행나무"), ("오죽헌", "강릉 오죽헌·시립박물관"), ("중앙시장", "동두천 중앙시장"),
                        ("설악산", "설악산 대청봉"), ("국립청도박물관", "청도박물관"), ("서오릉", "고양 서오릉 [유네스코 세계유산]")):
        assert e.same_place(name, title), name


def test_같은_상호의_지점이_둘이면_상호만으로_찍지_않는다(tmp_path):
    f = finder(("모이핀", HERE), ("모이핀 스카이점", FAR))
    assert f.find("모이핀 오션점", branches=True) is None
    assert f.find("모이핀 스카이점", branches=True) == FAR
    assert f.find("모이핀 오션점") == HERE
