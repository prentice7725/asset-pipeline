# Pixel64 에이전트 수정 지시서, 2026-12-12

**상태:** DIRECTIVE / IMPLEMENTATION_NOT_STARTED. 이 문서는 코드·설치·생성을 바꾸지 않았다.
**작업 위치:** Aseprite가 설치된 사용자 PC의 에이전트(Claude Code 또는 Codex). 클라우드 세션에는 Aseprite가 없다.

## 사용자 결정 (2026-12-12)

픽셀 수정은 에이전트가 하고, 사용자는 **눈으로 검수하고 승인만** 한다. 사용자가 Aseprite에서 직접 점을 찍지 않는다.
수정 도구로 [aseprite-ai-artist](https://github.com/with-pebbly/aseprite-ai-artist)(MIT, MCP 서버 + Aseprite 확장)를 쓴다.

이 작업은 이미 재개된 [Pixel64 생산 경로](PIXEL64_PRODUCTION_PLAN_20261107.md) P3(64px 후처리·부분 편집) 범위다.
32px, 128px, 새 생성기, 새 스타일은 계속 동결이다.

## 왜 코드가 필요한가

도구만 설치하면 에이전트가 고친 결과에 출처 기록이 없고, 지금 승인 경로는 수정본을 받지 못한다.

- `approve-static`(`src/assetpipe/pipelines/pixel_static/approval.py`)은 run의 검증된 export만 승인한다.
  `validate_approval`은 마스터 경로가 그 export와 같아야 통과한다.
- 투명 납품 승인(`validate_delivery`)은 불투명 픽셀이 승인 마스터와 같아야 한다. Pixel64 계획에도
  "`pixel-edit`로 고친 납품본은 마스터와 달라 이 경로로 승인되지 않는다(별도 과제)"로 남아 있다.
- `approve_static`은 `approval_record.json`을 덮어쓴다(`write`). 수정본 승인이 원래 승인을 덮으면
  그 승인 기록 해시를 고정한 motion64 빌드가 깨진다.
- 장부(`src/assetpipe/pixel/ledger`)는 "사람 Aseprite 수정 분"만 있고 에이전트 수정 시간 칸이 없다.

## 지켜야 할 것

- 승인은 사람만 한다. 에이전트는 `--aseprite-reviewed`를 사용자가 직접 확인했다고 말하기 전에 쓰지 않는다.
  aseprite-ai-artist의 비평 점수(pixel-critic 7/10 등)는 참고일 뿐 승인이 아니다.
- 해시로 고정된 파일(승인 마스터, run export, 납품본, 승인된 애니메이션 프레임)을 직접 열어 고치지 않는다.
  수정은 항상 세션 폴더의 복사본에서 한다.
- 수정은 **불투명 마스터**에 한다. 투명 납품본을 직접 고치지 않고, 수정된 마스터로 `pixel-transparent`를 다시 돌린다.
- 수정 범위는 정리와 작은 결함 수정이다(구멍, 잔픽셀, 배경 잔여, 검은 띠, 눈·손 같은 작은 부위, 음영 정돈).
  정체성·옷·장비·실루엣을 바꾸는 재설계는 이 경로가 아니다. 사용자가 그런 변경을 원하면 멈추고 묻는다.
- 세션 하나는 시도 한 번이다. 결과가 마음에 안 들면 새 세션을 연다. 기존 세션·보고서를 덮어쓰지 않는다.
- 레거시 `_ported` 코드, 기존 PIXEL_ANIMATION 경로와 그 경로가 쓰는 `validate_approval`의 동작은 바꾸지 않는다.
- MCP 도구는 여섯 개 그대로이고 입력 스키마를 바꾸지 않는다.
- 실행 산출물은 `workspace/`에만 둔다. 커밋하지 않는다.

## D0. aseprite-ai-artist 운영 규칙 (코드 없음)

설치는 사용자 PC에서 한다. 이 저장소의 의존성이나 설정 파일에 넣지 않는다(`.claude/settings.json` 등 커밋 금지).

```text
npx @pebbly/aseprite-ai-artist install-extension   # 실행 후 Aseprite를 껐다 켠다
/plugin marketplace add with-pebbly/aseprite-ai-artist
/plugin install aseprite@aseprite-ai-artist
npx @pebbly/aseprite-ai-artist doctor               # 모두 통과해야 사용
```

준비물: Aseprite 1.3 이상, Node 22.6 이상. 설치한 플러그인 버전을 세션 기록의 `editor_version`에 적는다.

| 구분 | 스킬 |
| --- | --- |
| 쓴다 | `fix`(부분 수정), `palette`(팔레트 정리, 단 세션 팔레트 안에서만), `shade`(음영 정돈), `review`(참고용) |
| 쓰지 않는다 | `submit`(결과를 공개 갤러리에 PR로 올린다, **금지**), `studio`·`draw`·`concept`(처음부터 그리기는 새 생성기다), `export`(납품은 우리 Aseprite·엔진 내보내기만 쓴다), `tileset`·`rig`·`animate`(이 지시서 범위 밖) |

- Aseprite 창이 연결돼 있지 않으면 도구가 멈춘다. 헤드리스 모드로 대신하지 않는다(사용자가 요청한 경우만).
- 도구 안의 팔레트 프리셋(Lospec 등)으로 색을 바꾸지 않는다. 세션 팔레트 밖 색은 D1 게이트에서 실패한다.

## D1. 수정 세션 기록: `assetpipe pixel-agent-edit begin|finish`

새 모듈 `assetpipe.pixel.agent_edit`. 기존 `assetpipe.pixel.edit`(명세 기반 `pixel-edit`)은 그대로 둔다.
미리보기 생성 등 겹치는 코드는 공유 함수로 빼도 되지만 `pixel-edit`의 동작과 보고서 형식은 바꾸지 않는다.

### begin

```text
assetpipe pixel-agent-edit begin --run <PIXEL_STATIC run 폴더> [--from-report <이전 수정 보고서>]
    --reason "<사용자 지시 원문>" --editor aseprite-ai-artist --editor-version <버전>
    --created-by <이름> [--allowed-rect x0,y0,x1,y1 ...] [--protected x0,y0,x1,y1 ...] [--palette-file <파일>]
```

- 기준 이미지: `--from-report`가 없으면 run의 검증된 export(`run_manifest.json`의 `static_validation.export`).
  `validate_run`이 통과해야 한다. `--from-report`가 있으면 그 보고서가 PASS이고 출력 해시가 맞아야 하며,
  그 출력이 새 세션의 원본이 된다(수정 연결).
- 원본 조건: 64×64, 모든 픽셀 알파 255(불투명 마스터).
- 팔레트: run에 선언 팔레트가 있으면 그 게이트 팔레트(`manifest_gate_palette`), 없으면 원본 불투명 색 집합.
  `--palette-file`은 사용자가 새 색을 명시적으로 허락할 때만 쓴다.
- 폴더: `<run>/080_agent_edit/<NN>_<짧은 이름>/`를 새로 만든다. 이미 있으면 실패한다.
- 쓰는 파일: `session.json`(kind `PIXEL64_AGENT_EDIT_SESSION`, 상태 OPEN, 원본 경로·해시, 이전 보고서 경로·해시,
  사유, 편집기와 버전, 허용·보호 사각형, 팔레트, `started_at`), `work/source.png`(참조용), `work/edit.png`(수정할 파일).
- 에이전트는 Aseprite에서 `work/edit.png`를 열어 고치고 `work/` 안에 `.png`나 `.aseprite`로 저장한다.

### finish

```text
assetpipe pixel-agent-edit finish --session <세션 폴더> --edited <work/ 안의 .png 또는 .aseprite> [--aseprite]
```

- 세션이 OPEN일 때 한 번만 실행된다. 결과가 FAIL이어도 보고서를 쓰고 세션을 닫는다.
- `.aseprite`는 Aseprite CLI로 보이는 레이어를 합쳐 PNG로 만든다(기존 `_ported/aseprite_bridge/runner.py`의
  `--batch ... --save-as` 사용 방식을 따른다. `_ported` 파일은 고치지 않는다). 프레임이 2개 이상이면 실패한다.
  레이어 수와 숨긴 레이어 수를 기록한다.
- 시작 때 기록한 원본 해시와 `work/source.png` 해시가 그대로여야 한다.

게이트(하나라도 어기면 FAIL):

| 게이트 | 조건 |
| --- | --- |
| size | 64×64 |
| fully_opaque | 모든 픽셀 알파 255. 투명이 필요하면 배경색으로 칠하고 나중에 `pixel-transparent`로 지운다 |
| colors_outside_palette | 0 |
| changed_pixels | 1 이상(바뀐 것이 없으면 실패) |
| changed_outside_allowed | 허용 사각형을 선언했으면 0 |
| changed_in_protected | 0 |
| aseprite_roundtrip | `--aseprite`를 주면 기존 `_pixel_aseprite`와 같은 RGBA 왕복 PASS |

쓰는 파일: `result/edited.png`, `result/review_preview.png`(전 | 후 | 바뀐 픽셀 자홍색, 8배, `pixel-edit`과 같은 형식),
`edit_report.json`. 보고서(kind `PIXEL64_AGENT_EDIT`)에는 다음을 남긴다.

- 원본·출력 경로와 해시, 이전 보고서 경로와 해시, 세션 파일 해시
- 사유, 편집기, 버전, `created_by`
- `started_at`, `finished_at`, `agent_session_seconds`(begin–finish 벽시계 시간. 대기가 포함될 수 있는 상한값이며
  추정하지 않는다)
- 바뀐 픽셀 수와 바뀐 영역 상자, 전후 색 수, 게이트, `status`(PASS_REVIEW_REQUIRED 또는 FAIL), `review: HUMAN_REQUIRED`

## D2. 수정된 마스터 승인

```text
assetpipe approve-static --run <run> --edit-report <보고서1> [--edit-report <보고서2> ...]
    --reviewed-by <이름> --reason "<사유>" --aseprite-reviewed [--transparent <납품본>] [--accept-possible-holes]
```

- `--edit-report`는 순서대로 준다. 종류는 `PIXEL64_AGENT_EDIT`와 기존 `PIXEL64_MASKED_EDIT`(`pixel-edit`) 둘 다 받는다.
- 연결 검사: 첫 보고서 원본 해시가 run의 검증된 export 해시와 같고, 다음 보고서 원본 해시가 앞 보고서 출력 해시와
  같다. 모든 보고서가 PASS_REVIEW_REQUIRED이고 보고서·출력 해시가 그대로다.
- 최종 출력에 run과 같은 크기·게이트 팔레트로 Pixel Gate를 다시 돌려 PASS여야 하고, 모든 픽셀 알파가 255여야 한다.
- `--transparent`는 수정된 마스터에서 만든 납품본이어야 한다. 기존 `validate_delivery`를 그대로 쓰되,
  비교 대상을 수정된 마스터로 한다.
- 기록: 상태 `APPROVED_EDITED_STATIC_MASTER`. 기준 export와 해시, 수정 연결(보고서 경로·해시·원본·출력 해시),
  승인 마스터(최종 출력)와 해시, 원본 manifest와 해시, 검토자, 사유, 시각, 납품본.
  **마지막 보고서가 있는 세션 폴더에 `approval_record.json`으로 새로 쓴다(`write_new`).**
  run 폴더의 기존 `approval_record.json`은 건드리지 않는다.

검증 함수:

- 새 함수 `validate_edited_approval(master, approval_path)`: 위 조건을 모두 다시 확인한다. 기준 run의
  `validate_run`도 다시 통과해야 한다.
- 새 함수 `validate_static_master_approval(master, approval_path)`: 상태에 따라 기존 `validate_approval` 또는
  `validate_edited_approval`로 보낸다.
- 기존 `validate_approval`은 바꾸지 않는다. 수정 승인 기록을 받으면 지금처럼 거부해야 한다.
  그래서 레거시 PIXEL_ANIMATION 경로(`pipelines/pixel_animation`)는 수정된 마스터를 받지 않는다.
- Pixel64 애니메이션(`pixel/motion64`의 `build_animation`, `approve_animation`, `validate_animation_approval`,
  `pixel64-motion-reference`)은 새 분기 함수를 쓴다. 수정된 마스터로 걷기·대기·공격을 만들 수 있어야 한다.
- MCP `asset_inspect_run`(`api.static_approval_summary`)은 응답만 늘린다. run 폴더 기록은 그대로 보여 주고,
  `080_agent_edit/*/approval_record.json`을 다시 검증해 `edited_static_approvals` 목록으로 더한다. 입력 스키마는 그대로다.

## D3. 장부

- `pixel-ledger review`에 `--agent-edit-report <보고서>`(여러 번)를 더한다. 첫 보고서의 원본 해시가 그 후보의
  등록 해시와 같아야 하고, 연결 규칙은 D2와 같다.
- `--edit-minutes`는 사람이 직접 고친 분으로 남긴다(이 경로에서는 보통 0). 에이전트가 대신 채우지 않는다.
- 요약: 채택 한 장당 총시간 = 기계 시간(생성·후처리) + `agent_session_seconds` 합 + 사람 수정 분.
  경로별로 `agent_edit_seconds`와 `human_edit_minutes`를 따로 보여 준다.
  시간 기록이 없는 `pixel-edit` 보고서가 끼면 `AGENT_EDIT_TIME_NOT_MEASURED` 사유를 남기고 값을 내지 않는다.
- 장부 스키마를 2로 올린다. 1 버전 장부를 그대로 읽어야 하고, 기존 기록의 요약 값이 바뀌면 안 된다.

## D4. 애니메이션 프레임 수정 (D1–D3이 main에 들어가고 사용자가 확인한 뒤, 별도 PR)

- 기존 빌드 폴더의 프레임을 원본으로 하는 수정 세션(D1과 같은 게이트, 팔레트는 마스터 팔레트).
- 수정 보고서를 받아 **새 빌드 폴더**에 Pixel Gate, Aseprite, 엔진 파일을 다시 만드는 명령. 원본 빌드는 그대로 둔다.
  각 보고서의 원본 해시는 원본 빌드에서 실제로 내보낸 프레임 해시와 같아야 한다.
- `approve_animation`은 실제로 내보낸 프레임과 수정 보고서를 해시로 고정한다.
- 세부 설계는 D1–D3 구현 결과를 보고 이 문서에 덧붙인 뒤 시작한다.

## 테스트 (`tests/unit`, 합성 64px 이미지)

| 대상 | 확인할 것 |
| --- | --- |
| begin | 64×64가 아니거나 투명 픽셀이 있으면 거부, 폴더가 있으면 거부, 사유·편집기·작성자 필수, 검증 안 된 run 거부, FAIL 보고서로 연결 거부 |
| finish | PASS, 무변경 FAIL, 팔레트 밖 색 FAIL, 허용 영역 밖 변경 FAIL, 보호 영역 FAIL, 투명 픽셀 FAIL, 두 번째 finish 거부, `work/` 밖 파일 거부, 시작 후 원본이 바뀌면 거부 |
| .aseprite | Aseprite가 없으면 건너뛰는 테스트. PC에서 실제 실행으로 통과를 확인한 뒤에만 PASS라고 보고한다 |
| 승인 | 정상 연결, 끊긴 연결, 보고서 변경, 마스터 변경, 기준 run 변경, 수정된 마스터 기준 납품본, run 폴더 기존 승인 기록 불변, 같은 세션에 두 번 승인 거부 |
| 경계 | 기존 `validate_approval`이 수정 승인을 거부, 레거시 PIXEL_ANIMATION이 수정 승인을 거부, motion64가 수정 승인을 받음 |
| 장부 | 1 버전 장부 요약 불변, 에이전트 시간 합산, 후보와 이어지지 않는 보고서 거부, 시간 없는 보고서는 NOT_MEASURED |

마지막에 `.venv/Scripts/python -m pip install -e ".[dev,motion,mcp]"`, `.venv/Scripts/python -m pytest`, `assetpipe --help`를 돌린다.

## 실제 확인 (PC)

1. 사용자가 고칠 후보 하나와 고칠 점을 말한다. 에이전트가 고르지 않는다.
2. `begin`(사유에 사용자 말을 그대로) → aseprite-ai-artist `fix`로 수정 → `finish --aseprite`.
3. 사용자에게 `review_preview.png`와 Aseprite 화면을 보여 준다. 사용자가 눈으로 보고 승인하면 `approve-static --edit-report`.
4. 수정된 마스터로 `pixel-transparent`를 돌려 납품본을 만들고 승인 기록과 `validate_static_master_approval`을 확인한다.
5. 장부에 후보와 수정 보고서를 기록한다(사람 수정 분은 사용자가 말한 값).
6. 작은 JSON 요약(해시, 시간, 게이트, 사용자 판정)만 `docs/research/`에 남기고 `docs/factory/README.md`에서 연결한다.
   이미지와 `.aseprite`는 커밋하지 않는다.

멈춤 지점: 실제 확인 1회 후 사용자 판정을 기록하고 멈춘다. 사용자 승인 없이 승인 기록을 쓰지 않는다.

## 작업 방식

- 브랜치·PR 하나에 D1–D3을 넣는다. D4는 별도 브랜치·PR이다.
- 코드 주석과 문서는 한국어로 쓴다. README.md에는 사용법 몇 줄만, CHANGELOG는 몇 줄만 더한다.
- Pixel64 계획 P3 절에 진행 기록을 짧게 남긴다.
- 이 문서의 파일·함수 위치는 2026-12-12 main(`ea9efea`) 기준이다. 시작 전에 코드와 다시 맞춰 본다.
