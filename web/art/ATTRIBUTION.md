# 아트 출처 (Art attribution)

## 캐릭터 (`web/art/ad_*`)

주민 캐릭터 도트 이미지 62종은 **프로젝트 소유자가 제공한 레퍼런스 아트**(던전·판타지
치비 캐릭터 시트)에서 각 캐릭터를 잘라내 배경을 투명 처리하고, 마을에서 쓰는
7자세(idle / walkA / walkB / work / raise / sleep / portrait)로 가공한 것입니다.
가공 스크립트: `scripts/sprites_from_reference.py` (단일 정면 스프라이트 →
가벼운 변형으로 걷기·작업·휴식 자세, 머리 크롭으로 초상).

2026-12-22 추가한 28종은 소유자가 올린 투명 배경 7자세 시트(`케릭터1/`, `케릭터2/`)를 잘라 만들었습니다.
work 자세의 아래가 잘려 있던 5종(yurishia·reiri·yuuki·carrera·hinata)은 원본 상반신에 같은 캐릭터의
idle 다리와 새로 그린 책상 다리를 이어 전신으로 만들었습니다.

원본 레퍼런스 이미지의 저작권·라이선스는 프로젝트 소유자가 관리합니다. 이 저장소는
사설 홈랩 대시보드용으로만 사용합니다.

## 배경 (`web/art/background.png`)

- **가운데 분수대 마을**: 오픈소스 프로젝트 **agent-village**
  (<https://github.com/kangCCCC/agent-village>) 의 기본 아트를 재사용했습니다.
  저작자 강C, 라이선스 MIT (`LICENSE-agent-village` 참고).
- **바깥 외곽**(풀밭·숲·바깥 길, 화면 밖 여백): 이 저장소에서 절차적으로 생성해
  덧붙인 오리지널 이미지입니다(`scripts/extend_background.py`). 제3자 에셋 없음.

## 소품 (`web/art/props/`)

반짝임 등 소품 이미지는 오픈소스 프로젝트 **agent-village**
(<https://github.com/kangCCCC/agent-village>) 의 기본 아트를 재사용한 것입니다.

- 저작자: 강C
- 라이선스: MIT (`LICENSE-agent-village` 참고)

원 저작자분들께 감사드립니다.
