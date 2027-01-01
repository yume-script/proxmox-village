# 아트 출처 (Art attribution)

## 캐릭터 (`web/art/ad_*`)

주민 캐릭터 도트 이미지 62종은 **프로젝트 소유자가 제공한 레퍼런스 아트**(던전·판타지
치비 캐릭터 시트)에서 각 캐릭터를 잘라내 배경을 투명 처리하고, 마을에서 쓰는
7자세(idle / walkA / walkB / work / raise / sleep / portrait)로 가공한 것입니다.
가공 스크립트: `scripts/sprites_from_reference.py` (단일 정면 스프라이트 →
가벼운 변형으로 걷기·작업·휴식 자세, 머리 크롭으로 초상).

2026-12-22 추가한 28종은 소유자가 올린 투명 배경 7자세 시트(처리 후 저장소에서 삭제)를 잘라 만들었습니다.
work 자세의 아래가 잘려 있던 5종(yurishia·reiri·yuuki·carrera·hinata)은 원본 상반신에 같은 캐릭터의
idle 다리와 새로 그린 책상 다리를 이어 전신으로 만들었습니다.

원본 레퍼런스 이미지의 저작권·라이선스는 프로젝트 소유자가 관리합니다. 이 저장소는
사설 홈랩 대시보드용으로만 사용합니다.

## 배경 (`web/art/background-villages.webp`, `web/art/background-modern.webp`)

- **다섯 마을**: 이미지 생성 AI(MOSS-Image)로 만든 마을 그림을 이어 붙였습니다.
- **다섯 마을 (현대)**: 위 그림을 참고로 이미지 생성 AI(Gemini)가 현대식으로 다시 그린 것을 이어 붙였습니다.
  관청 마을은 그 그림들의 건물을 색과 구성을 바꿔 조립했습니다.
- 둘레 나무는 예전 기본 배경의 것입니다. 그 배경의 가운데 마을은 오픈소스 **agent-village**
  (<https://github.com/kangCCCC/agent-village>, 저작자 강C, MIT, `LICENSE-agent-village` 참고)의 아트였습니다.

## 소품 (`web/art/props/`)

반짝임 등 소품 이미지는 오픈소스 프로젝트 **agent-village**
(<https://github.com/kangCCCC/agent-village>) 의 기본 아트를 재사용한 것입니다.

- 저작자: 강C
- 라이선스: MIT (`LICENSE-agent-village` 참고)

원 저작자분들께 감사드립니다.
