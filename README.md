# Proxmox Village 🏡

Proxmox 호스트에서 **지금 돌고 있는 프로세스를 "마을 주민"으로, 게스트(CT/VM)를 "마을 구역"으로**
한눈에 보여 주는 독립 실행형 웹앱입니다.

- **읽기 전용** — 상태를 바꾸는 명령은 전혀 없습니다. 호스트에 `ssh`로 붙어 `top` 한 가지만 부릅니다.
- **의존성 0** — Python 3.9+ 표준 라이브러리만 사용합니다.
- 바쁜 프로세스일수록 주민이 빠르게 움직이고 붉게 달아오릅니다. 클릭하면 상세(소속 게스트·CPU)를 봅니다.
- 픽셀아트 마을 화면 — 주민은 귀여운 캐릭터로, 상태에 따라 자세(한가함/작업/쉬는 중)와 색이 바뀝니다.
  일하는 중에는 그림 4장(`work.png`, `work2~4.png`)을 돌려 망치질·글쓰기·칼 닦기처럼 움직입니다(아주 바쁘면 더 빠르게).
  추가 프레임은 `scripts/work_frames.py` 가 `work.png` 에서 만듭니다. 새 캐릭터는 이 파일의 표(CHARS)에 손·도구·머리 자리를 적고 돌리세요(없으면 한 장으로 보입니다).
  그림 AI 로 네 동작을 새로 그린 캐릭터는 시트를 `art-src/work/<캐릭터>.jpg`(마젠타 배경, 가로 4칸)에 두고 `scripts/work_sheet.py` 로 만듭니다.
  걸을 때는 `walkA → walkA2 → walkB → walkB2` 네 장을 **옮겨 간 거리만큼** 넘깁니다. 네 장은 `scripts/walk_frames.py` 가 원본 한 장(`art-src/walk/<캐릭터>.png`)에서 두 다리를 옮겨 만들며 모두 오른쪽을 봅니다. 새 캐릭터는 원본을 그 폴더에 두고 표(CHARS)에 두 다리의 자리를 적은 뒤 돌리세요.
- **주민을 마우스로 끌어** 원하는 자리에 둘 수 있고(브라우저에 저장됨), **더블클릭**하면 자동 배치로 되돌립니다.
- 가운데 **분수대의 물높이가 호스트 CPU 부하에 비례**합니다(바쁠수록 물이 높이 솟음).
- 마을 **바깥 외곽 지역**까지 배경이 확장돼 있습니다(평소 화면 밖).
- **주민을 클릭**하면 뜨는 창에서 **🚶 외곽으로 내보내기**를 누르면, 그 주민이 마을 밖으로 **걸어 나갑니다**(외곽은 평소 화면 밖). 외곽에 나간 주민은 상단 **🏕 외곽 N** 배지로 세고, 배지를 누르면 목록에서 **🏠 마을로 불러오기**(개별/전체)로 다시 걸어 들어오게 할 수 있습니다. 내보냄/불러옴 상태는 브라우저에 저장됩니다.
- 주민에 MCP/HTTP **상태**나 litellm **대화**를 연결하면, 세부창이 **[프로필 | 대화]** 탭으로 나뉘어 **지금 하는 일**을 실시간으로 보거나 그 캐릭터와 **대화**할 수 있습니다([아래](#캐릭터-상태창대화창-선택)).

이 앱은 Discord 봇과 **완전히 독립**입니다. 봇은 그대로 두고, 봇이 쓰던 것과 **같은 읽기 전용
SSH 접속**(호스트의 `village-ctl.sh top`에 묶인 키)을 그대로 재사용하면 됩니다.

## 로스터(선택) — 주민 이름·종류 꾸미기

`roster.example.json` 을 `roster.json` 으로 복사해 앱 폴더에 두면, 프로세스를 보기 좋은
주민으로 바꿀 수 있습니다. 각 항목의 `match` 는 프로세스 이름/게스트에 대한 부분일치(대소문자 무시):

```json
{ "residents": [
  { "match": "rclone", "name": "백업요정 rclone", "type": "rclone", "char": "ad_support", "desc": "원격 저장소로 파일을 실어 나르는 주민" },
  { "match": "pvedaemon", "hide": true }
] }
```

- `type`: docker·app·bot·cron·rclone·media·proxmox·db·web·process (명패 아이콘)
- `char`: 던전·판타지 캐릭터 62종 중 하나(생략 시 이름 해시로 자동 배정) —
  `ad_sword`, `ad_goddess`, `ad_smith`, `ad_mage`, `ad_elf`, `ad_support`, `ad_warrior`,
  `ad_rogue`, `ad_paladin`, `ad_bard`, `ad_alche`, `ad_beast`, `ad_spear`, `ad_darkmg`,
  `ad_dancer`, `ad_priest`, `ad_berserk`, `ad_spirit`, `ad_captain`, `ad_rookie`,
  `ad_fox`, `ad_hunter`, `ad_maid`, `ad_cook`, `ad_clerk`, `ad_noble`, `ad_dragon`,
  `ad_cat`, `ad_ranger`, `ad_amazon`, `ad_cat_female`, `ad_sword_female`,
  `ad_animal_cat`, `ad_animal_dog`,
  `ad_sylvia`(실비아), `ad_yurishia`(유리시아), `ad_aine`(아이네), `ad_hayuru`(하유루),
  `ad_reiri`(레이리), `ad_rimuru`(리무루), `ad_milim`(밀림), `ad_shuna`(슈나),
  `ad_shion`(시온), `ad_souei`(소우에이), `ad_rigurd`(리그루드), `ad_gabiru`(가비루),
  `ad_souka`(소우카), `ad_kurobe`(쿠로베), `ad_treyni`(트레이니), `ad_hinata`(히나타),
  `ad_ramiris`(라미리스), `ad_guy`(기이 크림존), `ad_luminous`(루미너스), `ad_leon`(레온),
  `ad_chloe`(클로에), `ad_testarossa`(테스타로사), `ad_carrera`(카레라), `ad_ultima`(울티마),
  `ad_gazel`(가젤), `ad_kaijin`(카이진), `ad_yuuki`(유우키), `ad_slime`(슬라임 리무루).
  `hide`: true 면 숨김
- `roster.json` 은 각자 환경용이라 저장소에 올라가지 않습니다(`.gitignore`).

### 누구를 보일지 — 기본은 `char` 를 지정한 주민만

기본값으로 마을에는 **`char` 를 지정한 주민만** 나옵니다. 아래 두 환경변수로 켤 수 있습니다
(`/etc/proxmox-village.env`, 바꾼 뒤 서비스 재시작).

| 변수 | 기본 | 뜻 |
|---|---|---|
| `PROXMOX_VILLAGE_SHOW_NO_CHAR` | `0` | `1` 이면 apps.json 에서 `char` 가 없는(또는 없는 캐릭터 이름을 적은) 주민도 보입니다. 이때 캐릭터는 자동 배정됩니다. |
| `PROXMOX_VILLAGE_SHOW_AUTO` | `0` | `1` 이면 호스트 `top` 프로세스로 자동 생성되는 주민을 보입니다(캐릭터 자동 배정). |

### "보여줄 것만" 보기 — 화이트리스트(`only_named`)

> 자동(top 프로세스) 주민은 `PROXMOX_VILLAGE_SHOW_AUTO=1` 일 때만 나옵니다.

호스트 `top` 은 모든 프로세스(python·nginx·containerd·pveproxy_worker…)를 주어서
마을이 시끄러울 수 있습니다. `roster.json` 최상단에 `"only_named": true` 를 넣으면
**이름 붙인 주민(roster)과 내 앱(apps.json)만** 보이고 나머지는 전부 숨깁니다:

```json
{ "only_named": true,
  "residents": [
    { "match": "ffmpeg", "name": "트랜스코더", "type": "media" },
    { "match": "nginx",  "name": "리버스프록시", "type": "web" }
  ] }
```

## 캐릭터 상태창·대화창 (선택)

주민 세부창(캐릭터 클릭)에 **실시간 상태**와 **대화창**을 붙일 수 있습니다. 대화창이 있는
주민은 세부창이 **[프로필 | 대화]** 탭으로 나뉩니다. 상태도 대화도 없는 주민은 종전처럼
단일 화면입니다. 엔드포인트·헤더·API 키는 **서버만** 들고 있고, 브라우저에는 "상태/대화가
있다"는 사실과 라벨만 내려갑니다(읽기 전용 성격 유지).

> `status`·`chat` 은 **`apps.json`** 항목에 바로 넣는 것을 권장합니다(아래 예시). 단일
> 호스트라면 `apps.json` 하나로 주민·상태·대화가 전부 됩니다. `roster.json` 은 선택이며,
> 앱 수집기로 못 집는 host-wide `top` 프로세스 이름을 꾸밀 때만 함께 쓰면 되고, 거기에도
> 똑같이 `status`·`chat` 을 넣을 수 있습니다. 여러 호스트는 각 `apps.json` 에 그 호스트
> 앱의 상태/대화를 두면, 메인 마을이 알아서 해당 호스트로 중계해 조회합니다.

### 실시간 상태 — `status` (MCP 또는 HTTP)

`apps.json`(또는 `roster.json`)의 주민에 `status` 를 넣으면 프로필 탭에 현재 상태가 주기적으로
갱신됩니다.

```json
{ "name": "텔레그램 업로더", "char": "ad_fox", "match": ["tgup", "/mnt/telegram-upload"],
  "status": { "mcp": { "url": "http://127.0.0.1:9100/mcp", "tool": "get_status", "args": {} },
              "label": "업로드 현황", "refresh": 5 } }
```

- **`mcp`**: 실제 MCP 서버가 있으면 이걸 씁니다. JSON-RPC(**Streamable HTTP**)로
  `initialize → tools/call` 을 호출해 `tool` 의 결과 텍스트를 보여 줍니다. `headers` 로
  인증 헤더를 줄 수 있습니다(서버만 보관).
- **`http`**: MCP 가 없으면 `{ "http": { "url": "…", "headers": {} } }` 로 그 주소를 GET 해서
  JSON(또는 텍스트)을 그대로 보여 줍니다.
- `label`(섹션 제목)·`refresh`(갱신 주기 초, 기본 6)는 선택.
- `timeout`(선택, 초) — 이 주민의 상태 조회 제한 시간(기본 `PROXMOX_VILLAGE_STATUS_TIMEOUT`=6, 최대 60).
  부하가 큰 호스트의 MCP처럼 응답이 들쭉날쭉하면 늘리세요. 같은 주민 조회는 한 번에 하나만 나가고
  (세부창·재생중 뱃지·narrate가 함께 씀), 실패·시간 초과 땐 5분 안의 **직전 값**을 '⏳ N초 전 값'으로 보여 줍니다.

#### 머리 위 "재생중" 뱃지 — `status.live`

캐릭터 머리 위 `overlay`(예: `📺 재생중`)는 기본적으로 **CPU가 바쁠 때**만 뜹니다. 스트리밍처럼
CPU를 거의 안 쓰면 재생 중이어도 안 뜨죠. `status.live` 를 넣으면 **상태 결과에서 "지금 재생/활성
중"인지 boolean 을 뽑아, 그 값(`live`)이 참일 때만** overlay 를 켭니다. 이때는 **CPU 바쁨으로는 뜨지
않습니다** — 즉 인덱싱·웹서버 같은 배경 작업으로 CPU를 써도 실제 재생이 아니면 뱃지가 안 뜹니다.
(`status.live` 가 없는 앱은 예전처럼 CPU가 바쁠 때 뱃지가 뜹니다.)

```json
{ "name": "YM 플레이어", "char": "ad_dancer", "match": ["/mnt/ym_player", "ym_player"],
  "overlay": { "icon": "📺", "label": "재생중" },
  "status": { "mcp": { "url": "http://127.0.0.1:8899/mcp", "tool": "now_watching", "args": {} },
              "live": { "field": "playing" }, "label": "지금 재생 중", "refresh": 5 } }
```

- `live: { "field": "playing" }` — 상태 JSON의 그 필드가 truthy(숫자 0 아님·빈 배열 아님 등)면 재생중.
  그 필드가 없으면(예: Plex 처럼 형식이 다르면) 아래 자동 감지로 폴백합니다.
- `live: true` — `playing`/`sessions` 같은 흔한 필드와 **Plex `MediaContainer.size`/`Metadata`**,
  **Tautulli `response.data.stream_count`/`sessions`** 를 자동으로 봅니다(제목 표기는 카멜·스네이크 모두 인식).
- 서버가 `refresh` 주기로 **백그라운드에서 가볍게** 확인하고, 브라우저엔 `live`(true/false)와,
  재생 중이면 **제목 한 줄**(예: `어떤 시트콤 S1·E11`)만 내려가 머리 위 뱃지에 `재생중 · 제목`으로 붙습니다.
  사용자명 등 그 밖의 세부는 뱃지 판정에만 쓰고 지도에는 내보내지 않습니다.

#### 소스에 따라 다른 주민에게 이동 — `status.goto`

상태 결과의 어떤 값(예: "지금 재생 소스", "올리는 대상")에 따라 그 주민을 **다른 주민에게**
보냅니다. 예를 들어 플레이어의 재생 소스가 미디어서버면 미디어서버 캐릭터 옆으로, 책이면 도서관
캐릭터 옆으로 걸어갑니다.

```json
{ "name": "YM 플레이어", "char": "ad_dancer", "match": ["/mnt/ym_player", "ym_player"],
  "status": { "mcp": { "url": "http://127.0.0.1:8899/mcp", "tool": "now_watching", "args": {} },
              "goto": { "field": "source",
                        "to": { "plex": "미디어서버", "book": "도서관" },
                        "mode": "beside" },
              "label": "지금 재생 중", "refresh": 5 } }
```

- `field` — 상태 JSON에서 볼 필드. 중첩 경로 `a.b`, 배열 인덱스 `a.0.b`(음수 가능) 지원.
  예) 세션 배열이면 `"sessions.0.kind"`.
- `to` — `{ 값: 대상주민이름 }` 매칭표. 대소문자·공백 무시, 정확 일치 우선, 없으면 부분 포함
  (값 `plex-main` ↔ 키 `plex`)도 봅니다. 대상이름은 **다른 주민의 표시 이름**입니다.
- `default`(선택) — 아무 값에도 안 맞을 때 갈 대상(생략하면 제자리로 복귀).
- `mode`
  - `beside` — 대상 주민 **옆에 걸어가 선다**(소스가 바뀌면 그 대상 옆으로 다시 이동).
  - `visit` — 대상 주민에게 **가서 잠깐 대화하고 돌아온다**(계속 반복).
- 서버가 `refresh` 주기로 백그라운드에서 확인하고, 브라우저엔 **대상 주민 이름과 mode 만**
  내려갑니다(소스 값 자체 등 세부 내용은 안 나감).

#### 성격과 마을 생활 — `personas.json`

`personas.example.json` 을 `personas.json` 으로 복사해 주민마다 성격을 적으면 대화창의 답에 성격과 말투가 묻어납니다.
`PROXMOX_VILLAGE_LIFE=1` 이면 주민들이 산책하고, 친한 주민(friends)·티격태격하는 주민(rivals)을 찾아가 인사하고, 밤(sleep)에는 쉽니다(AI 호출 없음).
`talkers` 에 적은 주민(`"*"` 면 성격이 있는 전원)은 가끔 실제 상태(facts 에 적은 값만)를 소재로 💭 잡담을 나눕니다. 낮(8~23시)이거나 누가 화면을 보고 있고, 영상 재생이 없고, 경보 단계가 낮을 때만
하루 30번(`PROXMOX_VILLAGE_LIFE_DAILY`)까지입니다. 두 명이 기본이고 가끔 세 명이 모입니다. 친할수록 길고 속 깊은 이야기를 하고(`lifethemes.py`), 오해와 화해·깜짝 선물 같은 이야기가 며칠에 걸쳐 이어집니다(`lifestory.py`, `python3 lifestory.py` 로 봅니다). 날씨는 날씨판과 같은 실제 값만 말합니다. 소재는 오늘의 생활 뉴스 제목(음식·여행·날씨·취미·문화, `lifenews.py`)·이야깃거리·마을 소식을 섞고, 나눈 대화는 `data/life_talks.jsonl` 에 남겨 되풀이되거나 이상한 말을 거릅니다(`python3 lifelog.py` 로 봅니다). 이야기를 나눌수록 친밀도(0~100)가 쌓여 얼굴만 아는 사이 → 이웃 → 친구 → 단짝으로 가까워지고, 지난 이야기를 한 줄씩 기억합니다(`bonds.py`, 주민 창과 `python3 bonds.py 이름` 으로 봅니다). 이웃 마을 주민과 직접 대화할 때는 친밀도를 함께 보내 그 주민도 압니다. 서버를 제어하지 않습니다. 대화는 대화 창에 남고, 디스코드 중계(`PROXMOX_VILLAGE_CHAT_RELAY=1`)를 켰으면 말한 주민 이름으로 디스코드에도 갑니다. 이어지는 이야기와 친구 이상으로 가까워진 대화를 먼저 골라 하루 10개까지입니다(`PROXMOX_VILLAGE_LIFE_SHARE`, -1 이면 모두. 아예 빼려면 `PROXMOX_VILLAGE_CHAT_RELAY_KINDS` 에서 `life` 를 지웁니다). 위쪽 [💭 생활] 단추로 끕니다. 자세한 환경 변수는 `life.py` 맨 위에 있습니다.

#### 머리 위 접속자 수 — `status.users`

로그인해 **지금 접속 중인 사람 수**를 머리 위에 `👤 2`처럼 띄웁니다. 0명이면 안 보이고, 이름은 내보내지 않습니다.

- `{ "field": "users" }` — 상태 JSON의 숫자 필드.
- `{ "list": "MediaContainer.Metadata", "key": "User.id" }` — 목록에서 서로 다른 사람 수(Plex 는 보고 있는 사람).
- `{ "dir": "/dev/shm/bookoasis/online", "within": 300 }` — 최근 300초 안에 바뀐 파일 수(앱이 사용자마다 빈 파일 하나를 만져 둘 때).

#### 한 일을 스스로 말하기 — `status.narrate`

주민이 **방금 한 일**(예: "○○ 업로드 완료")을 대화체 한 줄로 **대화 창**에 올립니다. 서버가 이미
폴링하는 상태에서 `watch` 필드 값이 **바뀔 때만** 말하므로, 앱에 코드를 넣지 않아도 됩니다.

```json
{ "name": "텔레그램 업로더", "char": "ad_fox", "match": ["tgup"],
  "overlay": { "icon": "📤", "label": "업로드" },
  "status": { "mcp": { "url": "http://127.0.0.1:9100/mcp", "tool": "get_status", "args": {} },
              "narrate": { "watch": ["last_uploaded"],
                           "detail": ["last_uploaded", "today.count"],
                           "min_gap": 20 },
              "label": "업로드 상태", "refresh": 5 },
  "chat": { "system": "너는 '텔레그램 업로더' 요정이야. 짧고 신나게 말해.", "context_status": true } }
```

- `watch` — 이 필드(들, 중첩 경로 가능)의 값이 **바뀌면** 한 줄 말합니다. `field` 로 한 개만 줘도 됩니다.
  (서버가 처음 본 값은 '기준'만 잡고 말하지 않습니다 — 재시작 직후 쏟아지지 않게.)
- `detail`(선택) — 말할 때 참고할 필드들(없으면 `watch` 사용). LLM 프롬프트에만 쓰입니다.
- `min_gap`(선택, 기본 15초) — 같은 주민이 연달아 말하는 최소 간격.
- `template`(선택) — litellm 이 없거나 실패할 때 쓸 고정 문구.
- 문장은 그 주민의 **`chat`(litellm) 설정**으로 자연스럽게 만들고, litellm 이 없으면 간단한 템플릿으로
  대신합니다. 브라우저엔 **완성된 한 문장만** 내려갑니다(경로·토큰 등 세부는 LLM 프롬프트에만 쓰고,
  프롬프트가 민감값을 말하지 않도록 지시합니다). 머리 위 말풍선으로도 잠깐 떠오릅니다.

#### 도구 여러 개 묶기 — `status.mcp.tools`

`tool` 대신 `tools` 를 적으면 여러 도구를 함께 불러 읽기 쉬운 글로 정리합니다. 형식은 `mcpview.py` 맨 위에 있습니다.

```json
"status": { "mcp": { "url": "http://127.0.0.1:9999/ff_mcp/mcp", "headers": { "Authorization": "Bearer …" },
  "tools": [ { "tool": "get_status", "title": "상태", "lines": ["버전 {version}", "예약 작업 {jobs.total|0}개"] },
             { "tool": "recent_errors", "title": "최근 오류", "each": "errors", "line": "{plugin}: {message}", "max": 5, "empty": "없어요" } ] },
  "label": "FlaskFarm", "refresh": 60 }
```

#### stdio MCP 서버 연결 — `status.mcp.command`

HTTP 가 아닌 stdio MCP 서버(npx·uvx·`docker exec -i` 등)는 `url` 대신 `command`/`args` 로 적습니다.
조회할 때마다 잠깐 띄워 `initialize → tools/call` 후 종료하므로 `refresh` 는 30초 이상을 권장합니다.
stdio 에서는 `args` 가 **명령 인자**이고, 도구 인자는 `arguments` 로 줍니다.

```json
"status": { "mcp": { "command": "docker", "args": ["exec", "-i", "bookoasis", "python3", "/app/tools/mcp_server.py"],
                     "tool": "get_library_stats", "arguments": {} },
            "label": "서재 통계", "refresh": 120, "timeout": 30 }
```

마을의 `mcp/servers.yaml` 에 있는 서버(server_status · llm_usage · tautulli)는 `scripts/village-mcp.py`(→ `/usr/local/bin/village-mcp`)로
이름만 적어 띄울 수 있습니다. 비밀값은 `/etc/village-mcp.env`(권한 600)에만 두고 apps.json 에는 남지 않습니다.
`/usr/local/bin/village-mcp` 는 `mcp`·`PyYAML` 이 깔린 venv 로 실행합니다:
`python3 -m venv /opt/village-mcp && /opt/village-mcp/bin/pip install "mcp<2" pyyaml` 후
`exec /opt/village-mcp/bin/python3 /mnt/proxmox-village/scripts/village-mcp.py "$@"`.
`admin_only` 서버는 띄우지 않습니다. 다른 컨테이너에서는 `"command": "ssh", "args": ["-o","BatchMode=yes","root@<etc>","/usr/local/bin/village-mcp","tautulli"]`.

### 외곽 순찰 주민 — patrol

```json
{ "name": "rclone", "type": "rclone", "char": "ad_animal_cat", "virtual": true, "home": "outside",
  "patrol": { "top_match": ["rclone"] }, "desc": "구글 드라이브로 파일을 실어 나르는 고양이" }
```

호스트 top 프로세스 이름 부분일치(대소문자 무시)로 CPU 합을 구해 그만큼 빠르게 외곽 순환 길을 돕니다(0.5% 미만이면 멈춰 쉼). 자동 주민 숨김(SHOW_AUTO)과 무관하게 항상 동작하며, 외곽은 평소 화면 밖이라 축소(−)하면 보입니다. 다른 주민도 멀리 갈 때는 이 길로 걷습니다. 순찰 주민은 끌어 옮길 수 없습니다.

`"patrol": { "host_cpu": true }` 로 두면 특정 프로세스 대신 **호스트 전체 CPU** 만큼 같은 규칙으로 돕니다(강아지 `ad_animal_dog`).

### 서버 주민 — `guest`

`{ "name": "plex01", "type": "proxmox", "char": "ad_paladin", "virtual": true, "guest": "plex01" }` — 컨테이너·호스트 자체를 주민으로 둡니다.
상태는 그 구역이 쓰는 CPU(서버 전체 대비 %, 호스트는 전체 CPU)이고, 이름이 같아 부하 회의 발언도 이 캐릭터가 합니다.

### 마을 배경 — `village`

기본 배경 "다섯 마을"(`web/art/background-villages.webp`)은 성을 가운데 두고 네 마을을 이은 그림입니다. 주민의 `"village"`
(`castle` `office` `theater` `library` `works`)로 사는 마을을 정하고, 위쪽 단추나 마을을 눌러 확대합니다. 단추의 숫자는 일하는·멈춘 주민 수입니다.

배경 메뉴의 "다섯 마을 (현대)"(`background-modern.webp`)는 같은 자리에 현대식 건물과 찻길을 그린 것입니다. 배치가 같아 끌어 둔 자리도 함께 씁니다.
자리표(앞마당, 쉬는 자리, 순찰 길, 날씨판)는 `web/village.js` 의 `SCENES` 에 있고, 구도가 다른 배경을 새로 넣으면 거기에 추가합니다.

### 극장 스크린 — 재생 중인 영상의 포스터

극장 마을에는 흰 스크린이 있습니다. PLEX·샤이니·YM 플레이어(IPTV·텔레그램)에서 영상이 재생되면
그 스크린에 포스터와 제목이 뜨고, 여러 편이면 8초마다 돌아갑니다. 멈추면 다시 흰 스크린이 됩니다. 따로 켤 것은 없고
그 주민의 `status` 에 `live` 가 있으면 됩니다(`theater.py`).

포스터는 서버가 대신 받아 줍니다(`GET /api/poster`). 브라우저에는 번호만 가고 Plex 토큰·원본 주소·사용자 이름은 나가지 않습니다.
성인 보관함(`PROXMOX_VILLAGE_SHYNI_SKIP`, 기본 `🔞,성인`)은 "비공개 영상"으로만 뜹니다.
스크린 자리는 `web/village.js` 의 `SCENES` 에 `screen`(왼쪽 위·오른쪽 위·왼쪽 아래, 마을 영역 %)으로 적습니다.

### 웹 열기 단추 — `web`

주민이 관리하는 웹이 있으면 apps.json 에 `"web": "https://plex.example.com"` 처럼 적습니다. 주민 창 위쪽에 [🌐 웹 열기] 단추가 생기고
새 창으로 엽니다. `http(s)` 주소만 받습니다. 집 안 주소(192.168.… 등)를 적으면 단추에 "집 안에서만"이라고 붙습니다.

### crontab 작업 주민 — `home: "outside"` + `scripts/village-cron`

crontab 작업도 주민으로 둘 수 있습니다. apps.json 에 가상 주민으로 적고, crontab 줄을 `village-cron` 으로 감쌉니다.

```json
{ "name": "살림꾼", "type": "cron", "char": "ad_cook", "virtual": true,
  "home": "outside", "schedule": "매시 20분", "desc": "RAM의 Plex DB를 백업본으로 동기화하고 로그를 정리" }
```
```
20 * * * * /usr/local/bin/village-cron "살림꾼" '/usr/local/bin/village-housekeeper plex-db'
```

- 평소엔 **외곽**에서 지내다가, 작업이 시작되면(`cron_start`) 마을 자기 자리로 걸어 들어와 일하고,
  끝나면(`cron_done`) **비서에게 걸어가 결과(성공/실패·걸린 시간)를 보고**한 뒤 다시 외곽으로 나갑니다.
  보고(무슨 일을 하는 주민인지·호스트·성공/실패·걸린 시간·출력 마지막 줄)는 대화 창과 일지에 남습니다.
- 보고 문장을 바꾸려면 crontab 에서 `VILLAGE_SAY=<명령>` 을 앞에 붙입니다. 작업 출력을 받아 첫 줄에 보고,
  둘째 줄에 비서의 대답을 쓰는 명령입니다(예: `scripts/village-say-naverpaper` — 이번에 주운 금액·합계·잔액).
- 보고는 서버가 `reports.json` 에 7일(최대 300건) 보관하고(`GET /api/reports`), 화면을 열 때와 30초마다
  아직 못 본 보고를 대화 창에 시간순으로 채웁니다. 화면을 안 보고 있을 때 끝난 작업도 나중에 확인할 수 있습니다.
- 래퍼는 원래 명령을 `sh -c` 로 그대로 실행하고 종료 코드를 그대로 돌려줍니다. 마을이 꺼져 있어도
  작업에는 영향이 없습니다(알림 최대 3초, 실패 무시). 마을 주소는 `VILLAGE_URL`(또는 `/etc/village-cron.env`).
- `scripts/village-housekeeper` — "살림꾼"이 쓰는 스크립트. root crontab 용이고 서버마다 `/usr/local/bin/` 에 설치합니다.
  할 일을 골라 적습니다: `logs`(시스템 로그 3일치만 남김, `--rotate /경로/파일.log` 로 로그 파일도 압축),
  `swap`(Proxmox 호스트에서 밀려난 스왑 비우기, 메모리가 넉넉하고 조용할 때만), `plex-db`(램디스크 DB 를 디스크 사본으로.
  램디스크가 비었거나 DB 가 이상하면 사본을 덮지 않고 실패로 알림), `plex-perm`(새 메타데이터 파일 권한),
  `plex-agent`(Plex 에이전트 플러그인 git pull), `playlist`(GitHub 폴더의 채널별 m3u8 을 재생목록 하나로).
  `--dry` 는 바꾸지 않고 상태와 판단만 보여 줍니다. 한 주민이 crontab 여러 줄을 맡아도 됩니다([수동 실행]은 모두 차례로 돌림).

- **[수동 실행] 버튼** — 이 서버의 root crontab 에 같은 이름의 `village-cron` 줄이 있으면 주민 프로필 아래에 버튼이 생깁니다.
  그 crontab 줄을 그대로 지금 한 번 돌립니다(`cronrun.py`, `POST /api/cron/run`). 집 밖 접속은 쓸 수 없고, 화면에서 명령을
  보낼 수도 없습니다. 이미 돌고 있으면 겹쳐 돌리지 않고, `village-stage-ok` 경보 단계 조건도 그대로 지킵니다.
  한 주민이 여러 서버의 일을 하면 apps.json 에 `"run": {"peers": true, "host": "run-logclean"}` 을 적습니다
  (`peers`: 이웃 마을의 같은 이름 작업도, `host`: 호스트 `village-ctl.sh` 의 정해진 명령).

### 앨범 포장꾼 — 낱장 사진을 앨범 zip 으로 (`scripts/zeeps/village-album-zip`)

드라이브의 `SRC/<분류>/<앨범>/사진들`을 `DEST/<분류>/<앨범>/<앨범>.zip` + `kavita.yaml`로 묶어 올립니다. [수동 실행]을 누르면 호스트에서 돌고, 끝나면 비서에게 개수만 보고합니다.

- 받은 사진과 올라간 zip 의 MD5 가 맞을 때만 원본 폴더를 드라이브 **휴지통**으로 옮깁니다.
- 결과 zip 이 이미 있으면 보류, 60분 안에 사진이 들어온 앨범은 다음에, 경보 5단계면 멈춥니다.
- 설치(호스트): `/usr/local/bin/village-album-zip`(같은 파일을 `village-album-zip-say` 로도 링크), `village-ctl.sh`, 설정 `/etc/village/album-zip.conf`(권한 600: `REMOTE`·`SRC`·`DEST`·`RCLONE_CONFIG`, 나머지는 스크립트 머리말).
- 주민: `{ "name": "앨범 포장꾼", "type": "cron", "virtual": true, "home": "outside", "char": "ad_aine", "run": {"host": "run-albumzip"} }`
- 자동: `run`에 `"gas": "이름"`을 더하면, `/api/gas`로 `source: "이름 / 분류"`, `title: 앨범`, `text: "다운로드 완료 (총 N장)"` 보고가 올 때 그 앨범만 바로 묶습니다. 여러 개가 오면 차례대로 하고, 사진이 N장보다 적거나 zip 이 이미 있으면 그대로 둡니다.
- 세어 보기만: `village-album-zip --dry-run`, 몇 개만: `--limit 3`

### 침입 대응 — `scripts/zeeps/village-guard` (담당: 문지기)

Proxmox 호스트에서 상시로 돌며 모든 CT·도커 안의 프로세스를 15초마다 봅니다. 악성이 확실하면(임시 폴더에서 실행 + 실행 파일 삭제,
채굴기 이름, 악성 주소와 통신 등을 점수로 합쳐 70점 이상이 두 번 연속) **얼리고(SIGSTOP), 통신하던 바깥 주소를 막고, 증거를 복사하고, 알립니다.**
원격 접속용 코드(감싼 코드를 풀어 바로 실행, 바깥 연결에 물린 셸)는 혼자면 건드리지 않고 알리기만 합니다.
되돌릴 수 있는 일만 합니다. 끄기·지우기·키 교체는 사람이 합니다. 서버가 바쁠 때 필요한 일이라 경보 단계와 상관없이 돕니다.

```
village-guard scan            # 지금 점수 보기(바꾸지 않음)
village-guard list            # 얼려 둔 것
village-guard kill <번호>     # 악성이 맞음
village-guard release <번호>  # 잘못 잡음: 다시 움직이고 막은 주소도 풀림
```
설치: `/usr/local/sbin/village-guard` 와 `village-guard.service` 를 넣고 `systemctl enable --now village-guard`.
디스코드 웹훅은 `/etc/malware-watch/config` 의 것을 같이 씁니다. 한계: 이름 있는 정상 프로그램 안에 숨은 코드와 커널 루트킷은 못 잡습니다.

### 등대지기 · 문지기 · 추이 기록 (`scripts/zeeps/village-lighthouse`, `village-doorman`, `village-recorder`)
호스트에서 10분마다 도는 읽기 전용 스크립트가 CT102 `data/*.json` 에 결과를 쓰고, 주민은 `status.http` 의 `file://` 로 보여 줍니다.

- **등대지기**: 집 밖(구글 앱스 스크립트 감시자의 웹앱)이 본 서버 상태. 꺼졌을 때의 알림은 바깥 스크립트가 바로 보내고, 마을은 복구 뒤 끊긴 시간과 바깥 감시 자체가 멈췄는지를 알립니다. 주소는 `/etc/village-lighthouse.env` 의 `LIGHTHOUSE_URL`(권한 600).
- **문지기**: Nginx Proxy Manager 의 인증서 만료일(14일 남으면 알림)과 10분 동안의 접속·서버 오류(30건 이상이면서 20% 이상이면 알림).
- **과열 대응**(`village-cooling`): 마을 의사 항목에 `"cooling": true` 를 적으면 창에 [과열] 탭이 생깁니다. 켜 두면 CPU 5분 평균이 기준(85·90·93°C)을 넘을 때 최근 7일 동안 덜 쓴 앱부터 하나씩 멈추고, 15도 낮게 식으면 거꾸로 다시 켭니다. 처음에는 꺼져 있습니다. 멈출 수 있는 앱은 스크립트의 `APPS` 에 고정돼 있고, 지금 쓰는 중이거나 CPU 를 거의 안 쓰는 앱은 건너뜁니다. 설치: `village-cooling` 을 `/usr/local/sbin/` 에, `village-cooling.service`·`.timer` 를 `/etc/systemd/system/` 에 복사하고 `systemctl enable --now village-cooling.timer`. 지금 판단만 보기: `village-cooling --dry`.
- **공유기 원격 관리 포트**: 문지기 항목에 `"router": true` 를 적으면 창에 [공유기] 탭이 생깁니다. ipTIME(새 화면, 펌웨어 15.x)의 원격 관리 포트를 보고, 승인번호를 넣어 켜고 끕니다. 비서의 [업무]와 같은 호스트 서비스(`village-work`)·로그인·승인번호·잠금을 씁니다. 설치: `scripts/iptime_remote.py` 를 `village-work.py` 옆에 복사하고, 호스트 `/root/.config/iptime-login`(권한 600)의 첫 줄에 공유기 아이디, 둘째 줄에 암호를 적습니다. 암호는 마을로 보내지 않습니다. 터미널에서는 `iptime_remote.py status|on|off`.
- **추이 기록**(`village-recorder`, 따로 주민은 없음): CPU 온도·열 제한·CPU·메모리·경보 단계를 14일 보관. 마을 의사처럼 보여 줄 주민의 설정에 `"trend": {"file": "/…/data/trend.json"}` 을 넣으면 창에 [추이] 탭이 생깁니다(`/api/trend`). 온도는 호스트의 마을 의사(`village-doctor`)가 잰 값을 씁니다.
- **주민 순찰**(`village-rounds`, 10분): 앱은 쓰이는데 보고가 없던 주민(litellm 프록시·vaultwarden·디스코드봇·rclone·FlaskFarm·3D 도서관·강아지·Tautulli)이 제 이름으로 살피고, 두 번 이어서 이상하면 보고합니다. 23:50 에 하루 살핀 결과를 하루 로그에만 남깁니다. 읽기만 합니다.
- **AI 사용량**(`village-ai-usage`): 클로드 구독, 코덱스 계정, 제미나이 무료 키의 사용량과 남은 양을 `data/ai_usage.json` 에 씁니다. 파일이 있으면 화면 위쪽에 [🔋 API 잔량] 버튼이 생기고, 누르면 남은 양과 초기화 시각이 보입니다(`/api/ai-usage`).
- 설치: 스크립트를 `/usr/local/sbin/`, `.service`·`.timer` 를 `/etc/systemd/system/` 에 복사하고 `systemctl enable --now <이름>.timer`. 확인만 할 때는 `--dry`.

### 대응 문서와 하루 로그 — `PROXMOX_VILLAGE_DAYLOG=1`

메인 마을 한 곳에서만 켭니다. 주민 창에 **[일지]** 와 **[대응]** 탭이 생깁니다.

- **대응 문서** `data/runbooks/<주민 이름>.md`: 그 주민에게 문제가 생겼을 때 볼 명령과 순서. 서버 주소·경로가 들어가므로 저장소에 올리지 않습니다. 고치면 재시작 없이 바로 반영됩니다. `별명: YM_PLAYER, ym_player` 줄로 감시 목록의 이름과 이어 주면, 비서의 "응답 없음" 알림에 담당 주민과 `## 먼저 할 일` 절이 함께 붙습니다. `00_` 으로 시작하는 파일은 공통 문서(비상 연락망)입니다.
- **지휘 체계** `chain.py`: 문서 앞머리에 `상관: media` 처럼 적으면 그 주민의 경보·실패가 앱 → 서버 관리자 → 비서 순서로 올라가고, 모두에게(디스코드 포함)는 비서가 한 번 알립니다. 비서가 서비스를 다시 시작하거나 경보 단계를 바꾸면 거꾸로 지시한 것으로 남습니다. 평소의 완료 보고는 올리지 않습니다. 실행을 기다리게 하지 않으므로 안전 조치는 늦어지지 않습니다. 체계 보기 `python3 chain.py`. 호스트 스크립트는 `village-tell say --from "마을 의사" --icon ⚠️ "…"` 로 제 이름을 달아 보고합니다.
- **하루 로그** `data/daylog/YYYY-MM-DD/<주민 이름>.log`: 시작·완료·실패·조치·상태 변화·말을 한 줄씩 남깁니다. 90일 보관(`PROXMOX_VILLAGE_DAYLOG_DAYS`).
- 마을이 다시 켜지면 최근 로그를 읽어, 시작만 하고 끝나지 않은 일을 `[이어받기]` 로 잇습니다. 6시간 안에 완료 보고가 없으면 `[확인필요]` 로 닫습니다. 작업을 다시 실행하지는 않습니다.
- 집 안이거나 로그인한 사람이 주민과 대화하면 이 문서와 최근 기록을 근거로 답합니다(대화 모델에 함께 보내므로 문서에 비밀값을 적지 마세요).
- 보기: `python3 daylog.py`, `python3 daylog.py "BOA" 2026-12-27` · 시험: `python3 daylog.py --test`
- **마을일지** `scripts/zeeps/village-diary`: 호스트에서 매일 00:05에 전날 로그를 주민별로 요약해 옵시디언 볼트 `100_프로젝트/마을일지/날짜.md` 에 쓰고 비서가 알립니다. 건수는 코드가 세고 문장만 무료 모델이 씁니다. 빠진 날은 7일 안이면 다음에 채웁니다.
  설치: 스크립트를 `/usr/local/sbin/`, `.service`·`.timer` 를 `/etc/systemd/system/` 에 복사하고 `systemctl enable --now village-diary.timer`. 미리 보기 `village-diary --print`, 시험 `--test`.
- **주간 인수인계** `scripts/zeeps/village-handoff`: 호스트에서 매주 토요일 21:00에 한 주를 요약해 옵시디언 볼트 `900_관리/인계/` 에 쓰고, 끝난 Claude 세션을 닫습니다. 세션에만 남은 할 일은 `미결.md` 로 옮깁니다. 하루 넘게 조용하고, 뒤에서 도는 일과 열린 PR 이 없고, 고정하지 않은 끝난 세션만 닫으며 요약에 실패하면 닫지 않습니다. 임시 파일은 `/var/backups/claude-sessions` 에 90일 둡니다.
  프로젝트(서버운영·회사업무)마다 인계를 따로 씁니다. 회사업무 폴더에서 연 세션만 회사업무로 치고, 인계도 그 폴더 안에 둡니다. 비서 업무(`village-work`)는 회사업무 폴더를 읽거나 검색할 수 없습니다.
  설치는 마을일지와 같습니다(`village-handoff`, `.service`, `.timer`). 미리 보기 `village-handoff --print`, 시험 `--test`.

### 로그인 — `PROXMOX_VILLAGE_LOGIN=1`

켜면 화면을 볼 때 아이디·비밀번호가 필요합니다(집 안팎 모두). 계정은 `data/`(또는 `PROXMOX_VILLAGE_DATA`)에 해시로만 저장합니다.

- 처음 열면 **계정 만들기** 화면이 나옵니다. 서버에서 `python3 auth.py code` 로 본 1회용 설치 코드가 있어야 만들 수 있습니다.
- 비밀번호 바꾸기: `python3 auth.py passwd <아이디>` (기존 로그인은 모두 끊깁니다).
- 같은 주소에서 10분에 10번 틀리면 잠시 막습니다.
- 로그인하면 집 밖에서도 [수동 실행]·위치 저장을 쓸 수 있고, 대화도 집 안과 같은 권한입니다.
- 로그인 없이 되는 것: 집 안에서 프록시를 거치지 않고 바로 부르는 `/api/*`(크론 보고·디스코드봇·이웃 마을.
  단 수동 실행·위치 저장은 제외), 토큰으로 지키는 `/api/mail`·`/api/gas`·`/api/plex`, `/api/health`.

### 주민 위치는 모든 화면이 같음 — `/api/layout`

주민의 자리 번호, 끌어다 놓은 위치, 외곽으로 내보낸 주민은 서버의 `layout.json`(경로는 `PROXMOX_VILLAGE_LAYOUT`)에
한 벌만 저장합니다. 브라우저를 새로 열거나 다른 컴퓨터에서 열어도 같은 자리에 있고, 한 화면에서 옮기면 다른 화면도
다음 갱신 때 따라옵니다. 집 밖(인터넷) 접속은 보기만 하고 위치를 저장하지 못합니다.
창이 좁아 자리가 화면 밖이면 그 화면에서만 가까운 빈 곳으로 당겨 보여 줍니다. 순찰 주민은 계속 움직입니다.

### 캐릭터는 마을 전체에서 겹치지 않음

설정의 `char` 가 겹치면 뒤에 나온 주민은 다른 캐릭터를 받고(콘솔에 경고), `char` 가 없는 주민과
자동(top 프로세스) 주민은 아무도 안 쓰는 캐릭터를 **여성 → 성별 모호 → 그 외** 순으로 받습니다.
62종을 다 쓰면 남는 자동 주민은 캐릭터가 빌 때까지 숨깁니다(바쁜 프로세스 우선).
(단, 기본값에선 `char` 없는 주민·자동 주민 자체를 숨깁니다 — 위 "누구를 보일지" 참고.)

### 대화 — `chat` (litellm, OpenAI 호환 프록시)

`chat` 을 넣으면 **대화 탭**이 생겨, 그 캐릭터와 대화할 수 있습니다. 공통 연결(URL·키·기본
모델)은 **환경 변수**로 받습니다(키는 커밋되지 않는 env 에만 두세요):

```bash
PROXMOX_VILLAGE_LITELLM_URL=http://127.0.0.1:4000   # /v1/chat/completions 는 서버가 붙임
PROXMOX_VILLAGE_LITELLM_KEY=sk-...                   # Bearer 키
PROXMOX_VILLAGE_LITELLM_MODEL=gpt-4o-mini            # chat.model 없을 때 기본 모델
```

```json
{ "name": "텔레그램 업로더", "match": ["tgup", "/mnt/telegram-upload"],
  "chat": { "system": "너는 텔레그램 업로드를 돕는 요정이야. 한국어로 친근하게.",
            "model": "gpt-4o-mini", "context_status": true } }
```

- `system`(말투·역할)·`model`(이 캐릭터만 다른 모델)은 선택.
- `reasoning_effort`(`"low"`·`"medium"`·`"high"`): 추론 모델이면 생각을 거쳐 답하게 합니다(litellm 으로 전달).
  생각 토큰도 `max_tokens` 에 들어가므로 함께 `"max_tokens": 2048` 정도로 늘리세요.
  예) 비서: `"chat": {"model": "gemini-free3_1", "reasoning_effort": "high", "max_tokens": 2048, "system": "…"}`
- `context_status: true` 면 **현재 상태(status)**를 대화 맥락에 함께 넘겨, 상태를 아는 채로
  답하게 합니다.
- 대화는 서버가 대신 litellm 에 물어 답만 돌려줍니다. 대화 내역은 브라우저 세션 동안만
  유지되고 서버에 저장하지 않습니다.

### 비서(메신저) — 질문을 담당 주민에게 전해 주기 `role: "secretary"`

전용 **비서** 주민을 두면, 누군가에게 말을 걸 때 비서가 그 담당 캐릭터에게 **직접 걸어가
질문을 전하고 돌아오는** 모습을 보여 줍니다(답은 평소처럼 대화창에 뜹니다). 비서는 보통
실제 프로세스가 없으므로 `virtual: true`(컨테이너 없이 항상 있는 가상 주민)로 둡니다.

```json
{ "name": "비서", "type": "bot", "char": "ad_maid", "virtual": true, "role": "secretary",
  "chat": { "system": "너는 마을의 비서야. 친절히 안내해 줘." } }
```

- `role: "secretary"` 인 주민이 심부름꾼이 됩니다(여럿이면 첫 번째). 비서가 없으면 연출만
  생략되고 대화·답변은 그대로 동작합니다.
- **외부에서 부르기** — 디스코드 봇 등 밖에서 한 번에 "담당에게 묻고 답 받기"를 하려면:

  ```bash
  curl -s -X POST http://<마을호스트>:8770/api/ask \
    -H 'Content-Type: application/json' \
    -d '{"to":"미디어서버","text":"지금 몇 명이 보고 있어?"}'
  # → {"ok":true,"reply":"...","to":"미디어서버","cid":"a#미디어서버"}
  ```

  `to` 는 주민 표시 이름(부분일치 허용) 또는 `cid`. 서버는 그 주민의 답(`reply`)을 돌려주고,
  마을에는 **비서 → 담당** 전달 연출(`/api/event`)을 남겨 화면에서도 비서가 다녀오는 모습이
  보입니다. 대화(`chat`) 설정이 있는 주민만 답할 수 있습니다.

- **다른 봇이 답하게 하기** — `chat.bot` 을 두면 litellm 대신 그 봇이 답합니다(예: discord_bot_v2 의 `core/village_server.py`).

  ```json
  { "name": "디스코드봇", "chat": { "bot": { "url": "http://127.0.0.1:8771/chat" } } }
  ```

  토큰은 env `PROXMOX_VILLAGE_BOT_TOKEN`(봇 `.env` 의 `VILLAGE_CHAT_TOKEN` 과 같은 값)으로 넣습니다. 요청은
  `{"text","guest"}` — `guest` 는 집 밖(인터넷)에서 접속한 사람이면 true 이고, 봇은 그때 기본 도구만 씁니다.

- **클로드 코드 주민(조회 전용)** — Claude Code가 깔린 호스트에서 `scripts/claude-bridge.py` 를 서비스로 띄우면,
  마을에서 "스캔 어디까지 됐어?"처럼 물어볼 수 있습니다.

  ```json
  { "name": "클로드", "chat": { "bot": { "url": "http://<호스트>:8791/chat", "private": true } } }
  ```

  - `private: true` 인 주민은 **마을에 로그인한 화면에서만** 대화할 수 있습니다(`PROXMOX_VILLAGE_LOGIN=1` 필요).
    집 안의 다른 기기, 비서 중계(`/api/ask`), 이웃 마을, 디스코드 중계로는 말을 걸 수 없습니다.
  - Claude Code의 셸·파일·웹 도구는 모두 끄고, 상태·로그·코드를 보는 정해진 도구만 줍니다. 비밀값은 가려서 넘깁니다.
  - "스캔 끝나면 알려줘"라고 하면 지켜보다가 비서에게 보고합니다(서비스가 끝남 / 로그에 글자가 나옴). 1분마다 조건만 확인하고
    모델은 부르지 않습니다. `CLAUDE_BRIDGE_VILLAGE`(마을 주소)가 필요하고, 호스트 터미널에서는 `claude-bridge.py say|watch` 로 씁니다.
  - 설치: 스크립트를 `/usr/local/lib/claude-bridge/` 에, `scripts/claude-bridge.service` 를 `/etc/systemd/system/` 에 두고
    `/etc/claude-bridge.env`(권한 600)에 `CLAUDE_BRIDGE_TOKEN`·`CLAUDE_BRIDGE_ALLOW`(마을 서버 IP)를 적습니다. 나머지 설정은 스크립트 머리말에 있습니다.
    마을 쪽에는 같은 토큰을 `PROXMOX_VILLAGE_CLAUDE_TOKEN` 으로 넣습니다.
- **메타구조대원** — 북오아시스 "메타 구조대"(`meta_filler`) 플러그인이 찾아 채운 정보 수를 보여 주는 주민입니다(옛 "플러그인 대장장이" 자리).
  호스트의 `scripts/zeeps/village-metarescue`(10분 타이머)가 플러그인의 기록 표를 읽기 전용으로 세어 `data/metarescue.json` 에 넣고, `apps.json` 의 `status.http` 가 그 파일을 읽습니다.
  책 한 권의 한 칸(저자·소개·표지 …)이 정보 1개입니다. `village-metarescue --dry` 로 미리 봅니다.
- **플러그인 대장장이(지금은 마을에 없음)** — 같은 `claude-bridge.py` 를 설정만 바꿔 하나 더 띄운 주민입니다(`scripts/claude-bridge-plugins.service`, `/etc/claude-bridge-plugins.env`).
  북오아시스 플러그인의 코드·버전·열린 PR 을 읽고 답하며, 고쳐 달라고 하면 비서 업무(`village-work`)로 넘겨 초안 PR 까지만 만듭니다.
  - 성격과 일하는 법은 시스템 md `scripts/residents/plugin-smith.md`(`CLAUDE_BRIDGE_PROMPT_FILE`)에 있습니다. 설치한 파일을 고치면 다음 질문부터 반영됩니다.
  - `scripts/zeeps/village-plugins`(30분 타이머)가 저장소 최상위에 `VERSION` 과 `__init__.py` 가 있는 것을 플러그인으로 보고 `/var/lib/village-plugins` 에 모읍니다. 새 플러그인도 저절로 들어옵니다.
  - `apps.json` 의 `chat.hint` 로 대화창의 첫 안내 문구를 정합니다.
  - `village-work` 가 이 저장소들도 열게 하려면 `/etc/village-work.env` 에 `CLAUDE_BRIDGE_CODE_EXTRA` 를, 호스트의 부탁을 받게 하려면 `VILLAGE_WORK_ALLOW` 에 호스트 IP 를 더합니다.
- **집 PC로 그림 그리기** — 비서 창 [그림] 탭에 내용을 적으면 호스트의 `scripts/village-draw.py`(`/usr/local/bin/village-draw` 에 755 로 복사,
  `village-draw.service`)가 집 PC 의 ComfyUI(Z-Image Turbo)에 맡깁니다. PC 가 꺼져 있으면 깨웁니다(Wake-on-LAN). 디스코드봇도 같은 서비스를 쓰고, 터미널에서는 `village-draw "내용"` 입니다.
  - 모델·시드·부정 프롬프트(Turbo 모델은 못 알아들음)를 고를 수 있습니다: `village-draw "내용" --model klein --negative "사람, 차" --seed 42`, 목록은 `--models`. PC 의 `models/checkpoints` 에 SDXL·SD1.5 를 넣으면 목록에 나옵니다.
  - ComfyUI 는 로그인이 없으므로 PC 방화벽에서 호스트 IP 만 허용합니다. 설정은 호스트 `/etc/village-draw.env`(권한 600, 항목은 스크립트 머리말).
  - 마을에는 `PROXMOX_VILLAGE_DRAW_URL`, `PROXMOX_VILLAGE_DRAW_TOKEN`(호스트 `VILLAGE_DRAW_TOKEN` 과 같은 값)을 넣습니다. 로그인을 켠 마을에서만 보입니다.
- **비서에게 업무 지시** — 비서 창 [업무] 탭에 일을 적으면 호스트의 `scripts/village-work.py`(claude-bridge.py 와 같은 폴더에 설치,
  `village-work.service`)가 클로드에게 맡깁니다. 클로드는 코덱스·제미나이에게 나눠 맡기고 검토해 결과를 돌려줍니다.
  - 코드 수정과 시험은 네트워크도 서버 파일도 없는 작업실(권한 없는 사용자 `village-work`)에서만 하고, 깃허브에는 `village-work/번호` 브랜치와 초안 PR 만 올립니다.
  - 병합·배포·재시작·설정 변경은 화면에 뜬 내용을 보고 승인번호를 넣어야 실행됩니다. 번호는 호스트 `/root/.config/village-work/pin` 에만 있고 다섯 번 틀리면 30분 잠깁니다.
  - **AI 토론** — [토론] 탭에 질문을 적으면 코덱스와 제미나이가 서로 보지 않고 답하고, 상대의 답을 반박한 뒤, 클로드가 마지막에 한 번 종합합니다.
    호스트의 `scripts/village_debate.py`(village-work.py 와 같은 폴더에 복사한 뒤 `systemctl restart village-work`)가 순서와 횟수를 정합니다.
    기본은 반박 1번(무료 모델 4번 + 클로드 1번), 심층은 2번까지이고 모두 동의하면 일찍 끝냅니다. `@코덱스`·`@제미나이`·`@클로드` 로 부르면 그 AI 만 답합니다.
    AI 에게 도구를 주지 않아 의견만 내며, 다른 모델이 대신 답한 것은 '불참'으로 버립니다. 비밀값·이메일처럼 보이는 글은 보내지 않습니다. 기록은 호스트 `/var/lib/village-work/debates.json` 에 30개까지 둡니다.
  - 마을에는 `PROXMOX_VILLAGE_WORK_URL`, `PROXMOX_VILLAGE_WORK_TOKEN`(호스트 `VILLAGE_WORK_TOKEN` 과 같은 값)을 넣습니다. 로그인을 켠 마을에서만 보입니다.

### 무엇을 보여줄지 고르기 — 스캔 도우미

각 컨테이너/호스트에서 아래를 돌리면 지금 도는 `docker`·프로세스 목록과 그대로 붙여 쓸
`apps.json` 후보가 나옵니다(읽기 전용):

```bash
python3 scripts/village-scan.py            # 목록 + apps.json 후보 보기
python3 scripts/village-scan.py -o apps.json   # 후보를 바로 저장 → 열어서 보여줄 것만 남김
python3 scripts/village-scan.py --all       # 사소한 프로세스까지 전부
```

IP(컨테이너)마다 한 번씩 돌려 그 컨테이너의 `apps.json` 을 만들고, 호스트 top 노이즈는
위 `only_named` 로 걷어 내면 됩니다.

## 앱 수집기(선택) — 내가 돌린 앱을 주민으로

`top` 은 프로세스 **이름만** 주기 때문에 `python` 으로 돌아가는 내 앱들을 서로 구분할 수 없습니다.
그래서 마을이 도는 컨테이너 안에서 **docker 컨테이너**와 **로컬 `/proc`** 를 읽어 내 앱을 알아보는
**읽기 전용 수집기**를 함께 둡니다. `apps.example.json` 을 `apps.json` 으로 복사해 앱 폴더에 두면 됩니다:

```json
{ "apps": [
  { "name": "litellm 프록시", "type": "web", "match": ["litellm"] },
  { "name": "vaultwarden",   "type": "db",  "match": ["vaultwarden"] },
  { "name": "디스코드봇", "type": "bot",   "match": ["/mnt/discord_bot_v2"] },
  { "name": "YM Player", "type": "media", "match": ["/mnt/ym_player"], "show_down": false }
] }
```

- `match`: **docker 컨테이너 이름/이미지** 또는 **프로세스 명령줄/실행경로**에 대한 부분일치 목록
  (하나라도 맞으면 그 앱). docker 컨테이너면 이름만(예: `"litellm"`), python 앱이면 경로가
  가장 확실합니다(예: `"/mnt/ym_player"`). 각 항목을 docker 에 먼저 맞춰 보고 없으면 /proc 로 찾습니다.
- `show_down`(기본 `true`): 못 찾았을 때 **멈춤(회색)** 으로라도 보일지. 여러 호스트에 같은 목록을
  두고 "여기서 도는 것만" 보이려면 `false`. (docker 는 컨테이너가 이 호스트에 **있으면** 멈춰도 보이고,
  **아예 없으면** 자동으로 숨깁니다 — 그래서 docker 항목엔 보통 필요 없습니다.)
- 마을은 수집기 결과로 앱 주민을 먼저 세우고, `top` 의 일반 프로세스(`python` 등)가 같은 게스트에서
  겹치면 자동으로 숨깁니다. **실행 중/바쁨/쉬는 중/멈춤(회색)** 상태를 자세·색으로 표시합니다.
- docker 는 `docker ps`·`docker stats` 만 부릅니다(읽기 전용). 접근 권한이 없으면 조용히 /proc 만 봅니다.
- 안전: cmdline은 **매칭에만** 쓰고 **밖으로 내보내지 않습니다**(인자에 토큰이 들어갈 수 있음).
  수집기는 `docker ps`·`docker stats` 와 로컬 `/proc` 를 **읽기만** 하고 상태를 바꾸지 않습니다.
- `apps.json` 역시 각자 환경용이라 저장소에 올라가지 않습니다(`.gitignore`).

### 케릭터가 많아지면 — '하는 일'을 별도 파일로 (`config`)

케릭터가 늘면 `apps.json` 한 파일이 길어집니다. 이때 `apps.json` 은 **누가 마을에 있나(신원)**만
두고, 각 케릭터의 **하는 일**(`status`·`chat`·`overlay`·`links`)은 **케릭터별 파일**로 뺄 수 있습니다.
항목에 `"config": "apps.d/<이름>.json"` 를 적으면 그 파일을 읽어 합칩니다(경로는 `apps.json` 위치
기준 상대, 절대경로도 됨).

```jsonc
// apps.json — 신원만 (짧게 유지)
{ "apps": [
  { "name": "텔레그램 업로더", "type": "bot", "char": "ad_fox",
    "match": ["tgup"], "config": "apps.d/텔레그램업로더.json" }
] }
```

```jsonc
// apps.d/텔레그램업로더.json — 하는 일
{ "overlay": { "icon": "📤", "label": "업로드" },
  "status": { "mcp": { "url": "http://127.0.0.1:9100/mcp", "tool": "get_status",
                       "headers": { "Authorization": "Bearer ..." } },
              "narrate": { "watch": ["last_uploaded"] }, "refresh": 5 },
  "chat": { "system": "너는 업로더 요정이야.", "context_status": true } }
```

- 뺄 수 있는 키: **`status`·`chat`·`overlay`·`links`**. `apps.json` 엔 `name`·`type`·`char`·
  `desc`·`match`·`virtual`·`role`·`show_down` 같은 **신원**만 남깁니다.
- 같은 키를 `apps.json` 항목에 **인라인**으로도 두면 그게 **우선**합니다(개별 덮어쓰기).
- `config` 없이 지금처럼 전부 **인라인**으로 둬도 그대로 동작합니다(기존 설정 안 바꿔도 됨).
- **behavior 파일만 고쳐도** 서버가 자동으로 다시 읽습니다(재시작 불필요).
- behavior 파일에도 토큰이 들어가므로 **커밋하지 말고 호스트에만** 두세요. `.gitignore` 에
  `apps.d/*.json`(단, `*.example.json` 제외) 규칙이 있습니다. 예시는 `apps.d/텔레그램업로더.example.json`.

### 앱이 여러 컨테이너에 흩어져 있을 때 — peer

앱이 여러 컨테이너(예: `etc`, `plex01`)에 나뉘어 있으면, **각 컨테이너에서 수집기를 돌리고**(자기
`/proc` 만 봄) 마을이 이들을 합칩니다. 마을이 도는 쪽을 "메인"으로 삼고, 나머지는 peer 로 알려 줍니다:

```bash
# plex01(192.168.0.x)에서: 마을 코드를 그대로 두고 수집기만 노출
PROXMOX_VILLAGE_HOST=0.0.0.0 PROXMOX_VILLAGE_PORT=8770 python3 run.py --no-browser

# etc(메인)에서: plex01 의 /api/apps 를 함께 합침
export PROXMOX_VILLAGE_APP_PEERS="http://192.168.0.105:8770"
PROXMOX_VILLAGE_HOST=0.0.0.0 python3 run.py --no-browser
```

메인은 peer 의 `/api/apps`(읽기 전용 JSON)만 LAN 으로 당겨 와 합칩니다. peer 가 꺼져 있거나 늦으면
조용히 건너뜁니다. 각 컨테이너에는 그 컨테이너에서 도는 앱만 담은 `apps.json` 을 두면 됩니다.

## 생활 연출 — 데이터 흐름(선택)

마을을 "데이터가 흐르는 생태계"처럼 보이게 하는 연출입니다(읽기 전용).

- **전달 애니메이션(`links`)**: `apps.json`/`roster.json` 항목에
  `"links": [{ "to": "대상이름", "icon": "📚", "say": "새 책 왔어요!", "reply": "고마워요!" }]`
  을 넣으면, 그 캐릭터가 **바빠질 때(CPU↑)** 자료(아이콘)를 **손에 들고 대상 주민에게 직접 걸어가**
  건네주고, 전달하면서 **말풍선으로 대사를 주고받은 뒤** 제자리로 돌아옵니다.
  `say`/`reply` 는 선택이며, 없으면 기본 대사가 쓰입니다.
- **머리 위 오버레이(`overlay`)**: `"overlay": "📺"` 또는
  `{ "icon": "📺", "label": "재생중" }` — **활동 중일 때** 머리 위에 작은 화면/아이콘을 띄웁니다.
- **실제 이벤트 훅**: 정확한 사건은 서버에 직접 알릴 수 있습니다(LAN, 읽기 전용 연출).
  ```bash
  curl -s -X POST http://<마을호스트>:8770/api/event \
    -H 'Content-Type: application/json' \
    --data '{"from":"백업요정","to":"BookOasis","kind":"책 1권","icon":"📚","say":"새 책 왔어요!","reply":"고마워요, 정리할게요!"}'
  ```
  `from`/`to` 는 주민의 **표시 이름**. `say`/`reply` 를 넣으면 전달·수령 때 그 대사가
  말풍선으로 뜹니다(생략 가능). 메인 마을은 peer 의 `/api/events` 도 함께 모읍니다.
  (예: rclone 래퍼 스크립트나 봇이 책을 받을 때 이 한 줄을 호출.)

## 아트

- **캐릭터(던전·판타지 치비 62종)**는 프로젝트 소유자가 제공한 레퍼런스 아트에서
  각 캐릭터를 잘라 배경을 투명 처리하고 7자세로 가공한 것입니다.
  가공 스크립트: `scripts/sprites_from_reference.py`
  (`python3 scripts/sprites_from_reference.py <cells_dir> web/art`).
  저작권·라이선스는 `web/art/ATTRIBUTION.md` 참고.
- **마을 배경**(`web/art/background-villages.webp`, `background-modern.webp`) — 이미지 생성 AI(MOSS-Image, 현대판은 Gemini)로 만든 그림을
  이어 붙이고, 둘레 나무는 예전 기본 배경의 것을 썼습니다.
- 일부 소품(`web/art/props/`)은 오픈소스 **agent-village**
  (https://github.com/kangCCCC/agent-village, MIT, 저작자 강C) 아트를 재사용했습니다.
  자세한 고지는 `web/art/ATTRIBUTION.md` 참고.

## 실행

```bash
# 봇과 같은 ssh 대상을 그대로 사용(예: ~/.ssh/config 의 호스트 별칭 "zeeps")
export PROXMOX_VILLAGE_SSH=zeeps
python3 run.py
```

브라우저가 `http://127.0.0.1:8770/` 으로 자동으로 열립니다. 열지 않으려면 `python3 run.py --no-browser`.

### 부팅 시 자동 실행 — systemd 서비스

컨테이너/호스트에서 아래 한 줄이면 설치되고 바로 켜집니다(읽기 전용 앱, 부팅 자동 실행·재시작):

```bash
sudo bash scripts/install-service.sh
```

설치되는 것:
- 코드를 `/opt/proxmox-village` 로 복사(기존 `apps.json`/`roster.json` 은 보존)
- 유닛 `proxmox-village.service` 설치 후 `enable --now`
- 설정 파일 `/etc/proxmox-village.env`(없으면 예시에서 생성 — 열어서 `PROXMOX_VILLAGE_SSH`·포트 등을 맞추세요)

```bash
systemctl status proxmox-village --no-pager     # 상태
journalctl -u proxmox-village -f                # 로그
sudo nano /etc/proxmox-village.env && sudo systemctl restart proxmox-village   # 설정 변경
sudo systemctl disable --now proxmox-village    # 중지/해제
```

각 컨테이너(메인 `etc`, peer `plex01`)에서 각각 설치하면 됩니다. 환경 변수 예시는
`scripts/proxmox-village.env.example` 참고.

호스트 없이 화면만 먼저 보고 싶으면 샘플 데이터로 띄울 수 있습니다:

```bash
PROXMOX_VILLAGE_TOP_CMD="cat sample_top.txt" python3 run.py
```

## 설정 (환경 변수)

| 변수 | 기본값 | 설명 |
|------|--------|------|
| `PROXMOX_VILLAGE_SSH` | — | 호스트에 붙는 ssh 대상 (예: `zeeps`, `user@host`). |
| `PROXMOX_VILLAGE_ENV` | — | 위 값을 읽어올 `.env` 파일 경로(선택). 봇의 `.env`를 가리켜도 됩니다. |
| `PROXMOX_VILLAGE_TOP_CMD` | — | ssh 대신 돌릴 로컬 명령(테스트용). 설정하면 ssh를 쓰지 않습니다. |
| `PROXMOX_VILLAGE_PORT` | `8770` | 수신 포트. |
| `PROXMOX_VILLAGE_HOST` | `127.0.0.1` | 바인드 주소. 기본은 로컬에서만 접속 가능. |
| `PROXMOX_VILLAGE_TTL` | `3` | `top` 캐시 수명(초). 창을 여러 개 열어도 이 간격보다 자주 ssh하지 않습니다. |
| `PROXMOX_VILLAGE_SSH_TIMEOUT` | `5` | ssh 연결 제한(초). |
| `PROXMOX_VILLAGE_SHOW_NO_CHAR` | `0` | `1` 이면 apps.json 의 `char` 없는 주민도 보임(캐릭터 자동 배정). 기본은 숨김. |
| `PROXMOX_VILLAGE_SHOW_AUTO` | `0` | `1` 이면 top 프로세스 자동 주민을 보임. 기본은 숨김. |
| `PROXMOX_VILLAGE_APP_PEERS` | — | 다른 컨테이너 수집기 **베이스 URL** 목록(콤마 구분, 예: `http://192.168.0.31:8770`). `/api/apps` 는 서버가 붙입니다(실수로 붙여 써도 됨). 각 peer 의 앱을 합칩니다. |

`PROXMOX_VILLAGE_SSH`가 없으면 `STATUS_HOST_SSH`, `PORING_LOADSHED_ZEEPS_SSH` 순으로 찾습니다
(봇과 같은 변수 이름이라, 봇의 `.env`를 `PROXMOX_VILLAGE_ENV`로 가리키면 그대로 동작합니다).

## 자율 운영 (선택) — 봇이 꺼져 있어도 마을이 부하 관리

> **단계는 규칙으로 정한다** (`stages.py`, 2026-12-22 재설계). 1분마다 호스트 `probe` 를 읽어:
>
> | 단계 | 이름 | 올라가는 조건 | 호스트가 하는 일 (앞 단계 것 + ) |
> |---|---|---|---|
> | 1 | 경계 | CPU 3분 60%↑, CPU 압력 10%↑, IO 압력 30%↑ | 바이러스 검사 25%, 배경 작업(tgup·BOA·FlaskFarm) cpu.weight 20 |
> | 2 | 양보 | CPU 3분 75%↑, CPU 압력 20%↑, IO 압력 60%↑ | 검사 중단·1단계 타이머 건너뜀, 업로드 2M |
> | 3 | 늦춤 | CPU 5분 85%↑, CPU 압력 30%↑ | 배경 작업 1코어 |
> | 4 | 새 작업 멈춤 | CPU 5분 95%↑, CPU 압력 50%↑, 3단계로 15분 | 업로드 512k, 배경 작업 반 코어, tgup 새 올리기 안 함 |
> | 5 | 메모리 비상 | 남은 메모리 10%↓, 25%↓ 이면서 메모리 압력(full) 5%↑ 또는 스왑 4GB↑, 압력 5%↑ 가 3분 이어짐 | 폐지줍기·크롬 종료, tgup 멈춤 (5 미만이 되면 다시 켬) |
>
> **영상 재생이 먼저다.** 위 1~4단계 조건은 재생 여부를 모를 때만 쓴다. CT105 의 `village-playback` 서비스(`scripts/plex01/`)가
> Plex·YM 플레이어·샤이니의 재생 수를 5초마다 재서 `/run/village/playing` 에 적고, 호스트 `probe` 가 읽는다.
> - 보는 중: 바로 3단계, 재생 서비스의 CPU 대기(cpu.pressure)가 20% 이상이면 4단계. 샤이니 스캔 분석은 5초 안에 멈춘다.
> - 아무도 안 봄(끝나고 5분 뒤부터): CPU 가 꽉 차도 1단계까지만. 내려갈 땐 10분 뒤 한 번에.
> - 메모리 비상(5단계)은 언제나 같다.
>
> **열 제한이 없으면 느슨하게.** `probe` 의 `throttle_ms`(CPU 가 열 때문에 느려진 누적 시간)가 15분 동안 거의 안 늘면(1% 미만) 아래 규칙을 쓴다.
> 최근 3분에 5% 이상 늘면 바로 위의 원래 규칙으로 돌아간다. 값을 모르거나 마을을 막 켠 뒤 15분도 원래 규칙이다.
>
> | 상황 | 열 제한 있음·모름 | 열 제한 없음 |
> |---|---|---|
> | 보는 중 | 3단계, 재생 CPU 대기 20%↑ 4단계 | 2단계(배경 작업 상한 없음), 대기 10%↑ 3단계, 20%↑ 4단계 |
> | 아무도 안 봄 | CPU 5분 85%↑ 또는 압력 30%↑ 이면 1단계 | CPU 5분 95%↑ 또는 압력 50%↑ 이면 1단계 |
> | 재생 여부 모름 | 위 표 | CPU·CPU 압력 조건은 한 단계씩 낮게(최대 3), IO 압력은 그대로 |
>
> 문턱: `PROXMOX_VILLAGE_STAGE_HEAT_ON`(5) · `_HEAT_OFF`(1) · `_COOL_MIN`(15) · `_PLAY3`(10)
>
> 올릴 땐 바로, 내릴 땐 아래 조건이 10분 이어질 때마다 한 칸씩. 5단계는 남은 메모리 20% 이상이 10분 이어져야 4로.
> LLM 회의는 단계가 바뀔 때 설명만 쓴다. 문턱: `PROXMOX_VILLAGE_STAGE_*` (stages.py 맨 위). 예전처럼 LLM 이 고르게 하려면 `PROXMOX_VILLAGE_OPS_RULES=0`.
> 1분마다 잰 숫자와 단계는 `data/stage-log/날짜.csv` 에 30일 보관한다(제한이 필요했는지 따져 볼 자료).
> 마을이 15분 넘게 단계를 안 보내면 호스트 `village-expire.timer` 가 배경 작업 제한을 푼다.
>
> **Plex ↔ 샤이니 싱크.** 같은 곳의 `plex-shyni-sync` 는 두 서버의 영상 목록을 비교해 한쪽에만 있는 새 영상의 폴더를 다른 쪽에 부분 스캔시킨다(추가만, 지우지 않음).
> `*/20 * * * * /usr/local/bin/village-stage-ok 3 && /usr/local/bin/plex-shyni-sync --minutes 15`. Plex 가 꺼져 있으면 Plex 에 넣을 것은 켜진 뒤 처리한다. Plex 는 스캔을 하나씩만 해서, 최대 20개 폴더를 줄에 세워 두고 다음 실행 때 들어갔는지 확인한다.

> 단계 유지: 호스트 게이트는 단계 파일이 600초 넘게 안 바뀌면 무시하고 PSI 로 판단한다. 마을은 정한 단계를
> `PROXMOX_VILLAGE_OPS_KEEPALIVE`(기본 240초)마다 다시 보내고, 다시 켜지면 호스트의 지금 단계(`status`)를 이어받는다.

마을은 이미 호스트에 ssh로 `top`을 돌려 부하를 **읽습니다**. 여기에 '운영자'를 켜면, 부하가
오를 때 마을 주민들이 litellm으로 **부하 대책 회의**를 열어 "원고 운반 같은 짐꾼 작업을 잠깐
늦출지"를 스스로 정하고, 그 대화를 상단 **💬 대화** 창에 남깁니다. 결정은 `GET /api/directive`로도
보이고, 상단 **⚙️ 운영 배지**에 한눈에 뜹니다. 디스코드봇의 부하 관리(`PORING_LOADSHED`)는 꺼도 됩니다.

회의 간격은 평시 `PROXMOX_VILLAGE_OPS_GAP`(기본 600초)마다지만, **부하가 높은데 아직 안 늦춘
상태면 `PROXMOX_VILLAGE_OPS_GAP_HIGH`(기본 120초)로 빨리 재소집**해 단계를 올립니다. 일단 늦추기
시작하면 다시 평시 간격으로 돌아갑니다(불필요한 회의 방지). 더 빨리 반응시키려면 이 값을 줄이세요.

```bash
# 회의·표시만(읽기 전용 그대로). litellm 설정이 있어야 회의가 열립니다.
export PROXMOX_VILLAGE_OPS=1
```

### 실제로 늦추게 하기 — 제어 켜기(선택)

기본은 **읽기 전용**이라 결정을 보여만 줍니다. 마을이 실제로 늦추게 하려면 두 방식이 있습니다.

**① 단계(stage) 모드 — 권장.** 많은 설정에서 호스트 래퍼(`village-ctl.sh`)가 이미 `stage N`(0~5)
하나로 업로드·바이러스검사 같은 '짐꾼' 작업을 조절합니다(재생·열람은 안 건드림). 그러면 **래퍼를
고칠 필요 없이** 회의가 정한 단계를 그대로 보내면 됩니다:

```bash
export PROXMOX_VILLAGE_OPS_MODE=stage
export PROXMOX_VILLAGE_CONTROL=1
# (디스코드봇의 부하관리는 PORING_LOADSHED=0 으로 끄세요 — 단계를 두 곳이 보내지 않게)
```

**② 서비스별(ctl) 모드.** 래퍼에 `stage`가 없거나 서비스 단위로 제어하고 싶으면,
`scripts/village-ctl.sh`를 참고해 **늦춰도 되는 '짐꾼' 서비스만** `ALLOW`에 적고(마을 ssh 키를
`authorized_keys`에 `command="…/village-ctl.sh"`로 고정), 마을에 대상을 알려 줍니다:

```bash
export PROXMOX_VILLAGE_OPS_MODE=ctl
export PROXMOX_VILLAGE_CONTROL=1
export PROXMOX_VILLAGE_OPS_TARGETS='{"짐꾼":{"svc":"importer.service"}}'
```

제어가 켜지면 상단 배지가 **"읽기 전용" → "자율 운영"**으로 바뀝니다. ctl 모드에선 마을이 목록
(`_TARGETS`)에 있는 대상만, 그것도 호스트 래퍼의 `ALLOW`를 통과한 것만 늦출 수 있습니다(이중
방어선). 모든 세부 변수는 `scripts/proxmox-village.env.example` 참고.

### 운영 카드에 '일꾼별 상태' 보여 주기 (선택)

우측 상단 운영 카드는 기본으로 단계·사회자 발언·조치를 보여 줍니다. 여기에 **일꾼별 현재 상태**
(예: `🛡️ 방역  60% → 정지`, `📦 짐꾼  전속력 → 512k`)를 더하려면, `roster.json`(gitignore
됨)에 `ops_controls` 를 적으세요. 단계(`stage_to`)에 따라 `stages` 에서 **그 단계 이하의 가장 큰
키** 값을 골라 `기본값 → 현재`로 표시합니다. 값이 없으면 `✅ 기본값`으로 둡니다.

```json
{
  "only_named": true,
  "residents": [ /* ... 주민 매핑 ... */ ],
  "ops_controls": [
    { "name": "방역", "icon": "🛡️", "base": "60%",    "stages": { "1": "25%", "2": "정지" } },
    { "name": "짐꾼", "icon": "📦", "base": "전속력", "stages": { "2": "2M", "4": "512k" } }
  ]
}
```

`ops_controls` 를 안 적으면, 호스트가 돌려준 실행 결과(`executed.detail`)의 서비스 줄을 그대로
파싱해 보여 줍니다(이름·기본값 없이 현재값만). 실제 서비스 이름·기본값 같은 개인 설정은 이렇게
`roster.json` 에만 두므로 공개 레포에는 남지 않습니다.

## 비서 운영 알림 (선택) — 서비스 응답 확인·원고 대기열·하루 요약

`secretary.py` 가 비서 이름으로 세 가지를 맡습니다 (예전 디스코드 봇의 🛰️ 모니터링·⚙️ 운영 요약·📦 원고 입고를 옮긴 것).
알림은 마을 → 디스코드 웹훅 한 방향이고, 같은 글이 비서 머리 위 말풍선과 대화 창에도 남습니다(`kind=ops_note`, `reports.json` 7일 보관).
한 곳(메인 마을)에서만 켜세요 — 두 곳에서 켜면 알림·재시작이 겹칩니다.

- **서비스 응답 확인** (매분): 3번 연속 응답이 없으면 ⛔ 알림(180분마다 다시), 돌아오면 ✅, 5분 동안 5초 넘게 걸리면 🐢.
  3xx·4xx도 '살아 있음'으로 보고, 5xx·연결 실패·시간 초과만 실패입니다.
  자동 복구 명령이 있으면 3분째 그 서비스만 다시 시작합니다(15분 간격, 하루 3번까지 — 넘으면 🧯 관리자 확인 알림).
- **원고 입고 대기열** (5분마다): bookoasis_assistant MCP `gdw_status` — 대기 30건/150건(또는 60분/180분 기다림), 실패 10건, 워커 멈춤·재가동, 해소를 한 번씩 알립니다.
- **하루 운영 요약** (매일 9시): 서비스(자동 복구·멈춘 시간) · 웹툰(`wtm_history`) · 텔레그램(tgup `tgup_status`) · 원고 입고.

```bash
PROXMOX_VILLAGE_SECRETARY=1
PROXMOX_VILLAGE_DISCORD_WEBHOOK=https://discord.com/api/webhooks/...      # 비우면 마을에만 남김
PROXMOX_VILLAGE_UPTIME="Plex|http://192.168.0.x:32400/identity|Plex 영상 재생;북오아시스|http://192.168.0.x:5930/|책·웹툰 읽기"
PROXMOX_VILLAGE_UPTIME_RESTART="Plex=systemctl restart plexmediaserver;북오아시스=docker restart bookoasis"
PROXMOX_VILLAGE_UPTIME_RESTART_SSH=192.168.0.x       # 재시작 명령을 보낼 곳 (비우면 이 서버에서 sh -c)
PROXMOX_VILLAGE_BOA_URL=http://192.168.0.x:5931  PROXMOX_VILLAGE_BOA_TOKEN=...   # 원고 대기열·웹툰
PROXMOX_VILLAGE_TGUP_URL=http://192.168.0.x:5933 PROXMOX_VILLAGE_TGUP_TOKEN=...  # 텔레그램 (tgup .env 의 MCP_TOKEN)
```
임계값은 `PROXMOX_VILLAGE_UPTIME_{TIMEOUT,FAIL_N,SLOW_SEC,RESTART_N,RESTART_GAP_MIN,RESTART_DAILY_MAX,AUTORESTART}`,
`PROXMOX_VILLAGE_GDW_{CHECK_MIN,WARN,HIGH,FAIL}`, `PROXMOX_VILLAGE_DIGEST{,_HOUR}` 로 바꿉니다 (전체 목록은 `secretary.py` 맨 위).
상태는 `secretary.json`(커밋 안 됨)에 남고, `python3 secretary.py status` / `python3 secretary.py digest` 로 지금 상태·요약을 바로 볼 수 있습니다.

## 대화 창 디스코드 중계 (선택)

`chat_relay.py` — 마을 대화 창에 쌓이는 주민 회의(ask)·혼잣말(narrate)·크론/업데이트 보고(cron_done)·G.A.S통신을
디스코드 웹훅으로 **한 방향**으로 보낸다. 10초씩 모아, 말한 주민의 이름과 캐릭터 초상화(GitHub raw `web/art/<char>/portrait.png`)로 보내고, 멘션은 막는다. 대답은 대답한 주민 이름으로 따로 간다.
마을 화면에서 **직접 주민에게 건 말과 답**도 보낸다(긴 글은 나눠서).
비서 운영 알림(ops_note)은 secretary.py 가 이미 보내므로, 디스코드 `/마을` 질문의 중계(source=ask_relay)는 봇이 그 자리에서 답하므로 뺀다.

| 변수 | 기본 | 설명 |
|---|---|---|
| `PROXMOX_VILLAGE_CHAT_RELAY` | 0 | 1이면 켬 |
| `PROXMOX_VILLAGE_CHAT_WEBHOOK` | (`PROXMOX_VILLAGE_DISCORD_WEBHOOK`) | 보낼 웹훅 |
| `PROXMOX_VILLAGE_CHAT_USER` | 나 | 직접 대화에서 말한 사람의 표시 이름 (집 밖에서 접속하면 "외부 방문자") |
| `PROXMOX_VILLAGE_CHAT_RELAY_SEC` | 10 | 모아 보내는 간격(초) |
| `PROXMOX_VILLAGE_CHAT_RELAY_KINDS` | ask,narrate,cron_done,gas_report | 보낼 종류 |

이웃 마을이 있으면 각 마을이 자기 이벤트만 보낸다(같은 웹훅을 써도 중복 없음).

## 주민 앱 자동 업데이트 (선택)

`updater.py` — apps.json(또는 그 항목의 config 파일)에 `"update"` 가 있는 주민은 맡은 저장소에 새 커밋이 올라오면
스스로 업데이트하고 비서에게 보고(cron_done → 대화 창·디스코드)한다.

```json
"update": {"dir": "/mnt/ym_player", "service": "ym_player", "idle": ["YM 플레이어"]}
```

- 기본 단계: `git merge --ff-only @{u}` → requirements.txt 가 바뀌었으면 venv pip 설치 → `systemctl restart` → 확인(health, 기본 `systemctl is-active`).
  확인이 실패하면 이전 커밋으로 되돌리고 다시 시작한 뒤 알린다. 실패한 커밋은 새 커밋이 오기 전엔 다시 시도하지 않는다.
- `apt` 방식: `apt-get update` → `apt-get install --only-upgrade`. 예: `{"apt": "plexmediaserver", "apt_list": "sources.list.d/plex.list", "service": "plexmediaserver", "idle": ["PLEX"], "pre": "...", "health": "..."}`.
- `run`/`rollback`: 직접 명령(셸, 환경 변수 `OLD`·`NEW`). 예: BookOasis `./update.sh`.
- `health`, `hours`(앱별 시간대), `idle`(이 주민이 재생/사용 중이면 기다림, `idle_max_h`(기본 24)시간 넘게 이어지면 그냥 진행), `dirty_ok`, `notes`(CHANGELOG.md 새 줄을 검사), `self`(마을 자신: 문법 검사 뒤 5초 후 재시작).
- **미루는 경우**(알림 한 번): 로컬 커밋이 있음, 로컬 수정이 있음, 커밋 메시지·변경 기록에 `.env`·마이그레이션·수동·breaking 등 → `python3 updater.py run <이름>` 으로 직접.
- 확인만: `python3 updater.py check` (아무것도 바꾸지 않음). 상태는 `updater.json`.

| 변수 | 기본 | 설명 |
|---|---|---|
| `PROXMOX_VILLAGE_UPDATER` | 0 | 1이면 켬 |
| `PROXMOX_VILLAGE_UPDATER_CHECK_MIN` | 30 | 확인 주기(분) |
| `PROXMOX_VILLAGE_UPDATER_HOURS` | 4-8 | 업데이트하는 시간대(끝 미포함, 빈 값이면 아무 때나) |

## 편지 받기 — 외부 알림을 우체통/대화창으로 (선택)

RSS 게이트웨이 같은 외부가 `POST /api/mail` 로 소식을 보내면, 마을이 **우체통 알림**을 띄우고
**비서가 대화 창에 편지로 올려** 줍니다(링크는 클릭 가능). 아무나 못 넣게 **토큰이 필요**하고,
`PROXMOX_VILLAGE_MAIL_TOKEN` 이 없으면 엔드포인트는 비활성(503)입니다.

```bash
export PROXMOX_VILLAGE_MAIL_TOKEN='길고-무작위한-토큰'   # 커밋되지 않는 env 에만
```

요청 형식 — 토큰은 헤더 `X-Village-Token` (또는 `?token=`), 본문은 배치나 단건:

```bash
curl -X POST https://내빌리지/api/mail \
  -H 'Content-Type: application/json' -H 'X-Village-Token: 토큰' \
  -d '{"items":[{"title":"제목","link":"https://...","source":"c_news"}]}'
```

구글 앱스 스크립트(구글 클라우드)에서 직접 보내려면, 빌리지가 **유효한 인증서의 HTTPS** 로 보여야
합니다. 같은 호스트의 리버스 프록시/터널(nginx·Caddy·Cloudflare Tunnel 등)이
`https://내빌리지도메인/ → 127.0.0.1:8770` 으로 넘기게 하면 됩니다(바인드는 그대로 `127.0.0.1`
로 둬도 됩니다). 그 도메인과 토큰을 앱스 스크립트에 넣어 `.../api/mail` 로 POST 하세요.

> 참고: 이벤트는 서버에 약 120초만 보관되고 브라우저가 폴링해 받습니다. 아무도 마을을 열어 두지
> 않은 동안 온 편지는 그 브라우저에는 안 뜰 수 있습니다(디스코드 등 다른 알림은 그대로 유지).

### G.A.S통신 — 앱스 스크립트 입력을 비서에게 보고

구글 앱스 스크립트(GAS) 등에서 `POST /api/gas` 로 소식을 보내면, "G.A.S통신" 주민이 마을로
걸어 들어와 비서에게 보고하고 대화 창에 기록을 남깁니다.

```bash
curl -X POST https://내빌리지/api/gas \
  -H 'Content-Type: application/json' -H 'X-Village-Token: 토큰' \
  -d '{"title":"알림","text":"내용","source":"GAS","link":"https://..."}'
```

- `apps.json` 에 아래 주민을 추가하세요:
  ```json
  { "name": "G.A.S통신", "type": "bot", "char": "ad_bard", "virtual": true, "desc": "구글 앱스 스크립트 통신 담당" }
  ```
- `PROXMOX_VILLAGE_GAS_NAME` 환경변수로 이름을 바꿀 수 있습니다.
- 보고는 `reports.json` 에 7일간 보관되어, 나중에 마을을 열어도 대화 창에서 확인할 수 있습니다.

### PLEX 새 영상 — Tautulli 가 비서에게 보고

Tautulli 의 '새로 추가됨' 알림을 `POST /api/plex` 로 받으면, "Tautulli" 주민이 비서에게 걸어가 보고합니다.
Tautulli 는 영상마다 하나씩 보내므로 마을이 모아 한 번에 알립니다(3분 동안 새 소식이 없거나 처음 소식 뒤 15분).
대화 창은 디스코드로도 중계되므로 이름에 `🔞`·`성인` 이 든 보관함은 받지 않습니다(`PROXMOX_VILLAGE_PLEX_SKIP`, 설정은 `plexnews.py` 머리말).

Tautulli > Settings > Notification Agents > **Webhook** 추가: URL `http://마을주소:8770/api/plex`, POST, Triggers 는 **Recently Added** 만.
Data 의 Recently Added 칸:

- JSON Headers: `{"X-Village-Token": "PROXMOX_VILLAGE_MAIL_TOKEN 값"}`
- JSON Data: `{"library": "{library_name}", "type": "{media_type}", "title": "{title}", "show": "{show_name}", "season": "{season_num}", "episode": "{episode_num}", "year": "{year}"}`

### 날씨 현황판

동상 왼쪽(우체통 반대편) 나무판에 현재 광주 날씨(기온·상태·오늘 최고/최저)를 보여 줍니다. 판을 누르면 체감·습도·바람·강수가 나옵니다.
서버(`weather.py`)가 [네이버 날씨](https://weather.naver.com) 페이지를 10분에 한 번만 읽어 `GET /api/weather` 로 내줍니다.
공식 API 가 아니라 페이지 파싱이므로, 네이버가 구조를 바꾸면 판에 "(지난 값)"이 뜨고 로그에 `날씨 받기 실패` 가 남습니다.
해돋이·해넘이에 맞춰 밤에는 어두워지고, 비·눈·안개·뇌우면 그 날씨가 보입니다(`web/sky.js`). 배경에만 입히므로 주민과 이름표는
밤에도 그대로 밝고, 현황판을 눌러 나오는 버튼으로 끌 수 있습니다(브라우저별).
다른 지역은 `PROXMOX_VILLAGE_WEATHER_NAME` 과 `_CODE`(네이버 날씨 주소 끝의 숫자)로 바꿉니다(기본 광주 동구 대인동).

### 샤이니 — Shyni 재생 상태

Shyni 의 Plex 호환 웹훅을 받아 "샤이니" 주민의 상태 카드와 머리 위 `재생중` 뱃지로 보여 줍니다(`shyni.py`).
Shyni 비밀번호나 관리자 토큰은 필요 없습니다. 계정 이름·IP·파일 경로는 저장하지 않고, 이름에 `🔞`·`성인` 이 든
보관함은 제목 대신 "비공개 영상"으로만 남깁니다(`PROXMOX_VILLAGE_SHYNI_SKIP`).

1. Shyni 가 도는 서버의 마을에 `PROXMOX_VILLAGE_SHYNI_TOKEN=<긴 임의 문자열>` 을 넣고 다시 켭니다.
2. Shyni 관리자 Web 의 웹훅 주소에 `http://마을주소:8770/api/shyni?token=<같은 값>` 을 등록합니다.
3. 그 서버의 `apps.json` 에 주민을 적습니다. 상태 주소(`GET /api/shyni`)는 같은 서버 안에서만 열립니다.

```json
{ "name": "샤이니", "type": "media", "char": "ad_treyni", "desc": "Shyni 미디어 서버", "match": ["shyni"],
  "overlay": { "icon": "📺", "label": "재생중" },
  "status": { "http": { "url": "http://127.0.0.1:8770/api/shyni" }, "live": { "field": "playing" },
              "label": "Shyni 상태", "refresh": 10 } }
```

마을을 다시 켜면 그때 재생 중이던 기록은 비워지고, 다음 재생·일시정지 소식부터 다시 보입니다.

**새 영상 소식:** 같은 웹훅의 `library.new`(스캔으로 새로 등록된 영화·회차)를 비서가 있는 마을로 넘겨, PLEX 와 따로 묶어 "샤이니" 주민이 보고합니다.
Shyni 가 도는 서버의 마을에 아래를 넣고 다시 켭니다. 성인 보관함은 넘기지 않습니다.

- `PROXMOX_VILLAGE_SHYNI_NEWS_URL=http://비서가-있는-마을:8770`
- `PROXMOX_VILLAGE_SHYNI_NEWS_TOKEN=<그 마을의 PROXMOX_VILLAGE_MAIL_TOKEN 값>`
- `PROXMOX_VILLAGE_SHYNI_NEWS_ONLY` — 알릴 보관함 이름의 일부(기본 `방송중,영화>최신`). 전체 스캔 때 수만 개가 쏟아지지 않게 좁혀 둡니다.

## `top` 데이터 형식

호스트의 `village-ctl.sh top` 이 돌려주는 형식을 그대로 읽습니다 (CPU는 코어 1개 = 100 기준):

```
cores 8
guest ct:101:web 142.0
guest vm:200:nas 33.5
guest host:0:zeeps 12.0
proc ct:101:nginx 120.0
proc vm:200:smbd 18.0
```

## 안전

- 프로세스는 **이름만** 표시합니다. 명령줄 인자(토큰/비밀번호가 들어갈 수 있음)는 가져오지 않습니다.
- **기본은 읽기 전용** — 아무 것도 바꾸지 않습니다. 호스트 제어는 **자율 운영 + 제어**를 명시적으로
  켤 때만(`PROXMOX_VILLAGE_OPS=1`, `PROXMOX_VILLAGE_CONTROL=1`) 동작하고, 그때도 ① 마을이 보낼 수 있는
  대상은 `PROXMOX_VILLAGE_OPS_TARGETS` 목록뿐, ② 호스트 `village-ctl.sh`의 `ALLOW`를 통과한 '짐꾼'
  서비스뿐입니다(이중 방어선). 재생·열람 서비스는 어느 목록에도 넣지 마세요.
- 제어 대상·호스트·SSH·키 같은 개인 설정은 커밋되지 않는 env(`/etc/proxmox-village.env`)에만 두세요.
  저장소 코드에는 일반적인 verb(`ctl throttle …`)만 있고 비밀값은 없습니다.
- 기본 바인드는 `127.0.0.1`(로컬 전용)입니다. 다른 기기에서 열려면 역방향 프록시 뒤에 두고
  별도 인증을 붙이세요.

## 새 버전 자동 새로고침
화면 파일(html·js·css)이 바뀐 채 서버가 다시 켜지면, 열려 있던 화면이 몇 초 안에 스스로 새로고침합니다. 주민 창을 열어 두었거나 화면을 만지는 중이면 끝난 뒤에 합니다. 보던 확대·위치와 대화 창은 그대로 돌아옵니다.
