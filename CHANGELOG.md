# Changelog

## Unreleased — BGM 반복 구간 자르기, 2026-12-30

- `BGM`: 끝과 처음이 이어지지 않는 곡을 실패로 버리지 않고 이유를 적은 후보로 남긴다.
- `assetpipe bgm-loop`와 MCP `asset_reprocess`(BGM `run_id`): 끝난 곡에서 같은 선율이 되풀이되는 구간을 잘라 이어지는 새 후보를 만든다. 예전에 실패로 남은 곡에도 쓸 수 있다.

## Unreleased — 3D 모델 뼈대 붙이기(실험용), 2026-12-30

- `assetpipe model-3d-rig`: 완성된 GLB에 Mixamo 이름의 뼈대와 가중치를 붙인 새 후보를 만들고, 여섯 자세로 굽힌 검수표와 늘어난 정도를 남긴다. 원본은 바꾸지 않는다. ComfyUI-SkinTokens와 가중치를 따로 설치해야 한다.
- MCP `asset_reprocess`에 `rig_model` 추가: 끝난 3D run이나 GLB 하나에 뼈대를 붙이는 새 run을 시작한다.

## Unreleased — 3D 모델 생성 시간 단축, 2026-12-30

- `MODEL_3D`: 쓰이지 않던 노멀·AO 굽기를 workflow에서 빼고(v1.2.0), UV 배치 방식을 바꿔 한 번에 10초 남짓 줄였다. 같은 여백으로 텍스처 자리를 약 10% 더 쓴다. 진단용 원본 GLB에는 이제 노멀·AO 맵이 없다.

## Unreleased — 3D 모델에 입력 그림 칠하기, 2026-12-30

- `MODEL_3D`: 입력 그림을 모델 텍스처에 옮겨 칠해 얼굴과 무늬를 선명하게 한다. 기본으로 켜지며 `view_projection: false`(CLI `--no-view-projection`)로 끈다. 칠하기 전 모델도 `MODEL_BAKED`로 남긴다.

## Unreleased — 3D 모델 줄이기 품질, 2026-12-30

- `MODEL_3D`: 얇은 부분에서 뒤집힌 법선을 되돌리고 굽기 거리를 삼각형 수에 맞춰, 옆 부분이나 안쪽 색이 얼룩으로 구워지던 문제를 고쳤다.
- `target_triangles` 기본값을 5000에서 10000으로 올렸다. 색 번짐 검사 `color_spill_percent`를 추가했다. 경고만 하고 실행을 막지 않는다.

## Unreleased — 바깥 이미지 배경 제거, 2026-12-27

- `assetpipe reprocess --image`와 `asset_reprocess`의 `external_image`: 다른 도구로 만든 불투명 이미지를 생성 없이 정한 크기의 투명 PNG 후보로 만들고 입출력 해시를 남긴다. `run_id`는 이제 선택 인자이며 둘 중 하나만 준다.

## Unreleased — 비픽셀 동작 시트, 2026-12-26

- 새 출력 유형 `NONPIXEL_ANIMATION`(`nonpixel_motion_h3`, EXPERIMENTAL): 캐릭터 그림 한 장과 로컬 영상 한 번으로 idle·walk·run·attack·hit·downed 시트를 만든다. 기본 셀은 192px, 피벗은 `[96, 164]`이고 Godot·Phaser 파일을 함께 낸다. [안내](docs/NONPIXEL_ANIMATION.md).
- `asset_build_brief`에 선택 인자 `motion`을 추가했다. `source_video`와 `frames`로 이전 영상을 생성 없이 다시 자른다.
- MCP 서버의 `asset_route`가 Windows에서 이 유형에 응답하지 않던 문제를 고쳤다. `numpy`를 서버 시작 때 불러온다.
- 주기 찾기를 `motion/cycle.py`로 옮겨 Pixel64와 함께 쓴다. 동작은 같다.

## Unreleased — Pixel64 애니메이션 배경과 주기 제안, 2026-12-25

- `pixel64-motion-reference --backdrop auto|magenta|green|blue`: 캐릭터에 없는 색을 배경으로 써서 다리 사이처럼 둘러싸인 배경도 투명하게 만든다. 마스터에서 이미 둘러싸인 곳은 `--hole X,Y`로 지정한 영역만 비운다. 기본값은 그대로 마스터 배경이다.
- 불투명하게 남은 둘러싸인 배경을 `pixelize_report.json`과 `animation_manifest.json`에 프레임별로 보고한다. 문서에는 있었지만 보고되지 않던 항목이다.
- `pixel64-motion-frames`가 walk·idle의 한 주기를 제안하고 접촉 시트에 표시한다. 선택은 사람이 한다.

## Unreleased — MCP 사용 안내, 2026-12-24

- MCP 서버 안내에 제작 순서, `project_id`, 기준 그림 등록 명령, `style_notes`, 배경 요청법을 넣어 플러그인이 없는 host에도 전달한다.
- `asset_build_brief`에 선택 인자 `asset_type`을 추가했다. `asset_generate`도 `style_notes`를 돌려준다.
- `DETAIL_FOCUS_MISSING`이 안내문의 표현("detail gathers", "stays simple", "세부는 …에 모으고")을 알아본다.

## Unreleased — 배경 화풍 안내, 2026-12-23

- 배경 Brief(`asset_type`이 `background`, `environment`, `location`, `scene`)에 주된 빛, 시점, 가까이 놓인 것이 없으면 `style_notes`로 알린다. 막거나 프롬프트를 바꾸지 않는다.
- 화풍 안내에 배경 쓰는 법과 비교 결과를 넣고, 배경용 기준 그림을 따로 등록하라던 권고를 시험 결과에 맞게 고쳤다.

## Unreleased — 기준 그림 화풍과 화풍 안내, 2026-12-22

- 그림 1~2장의 화풍으로 새 그림을 만드는 `krea2_style_reference`를 추가했다. `EXPERIMENTAL`·명시 선택 전용이며 기준 그림은 역할 `style`과 해시로 기록된다.
- `assetpipe style-reference set|list|clear`로 프로젝트에 기준 그림을 등록하면 그 프로젝트의 글 요청에 자동으로 쓰인다. 그림이 바뀌거나 없으면 막고, 적용 여부와 해시를 `project_style_reference`로 남긴다.
- `asset_route`와 `compiled_prompt.json`에 `style_notes`를 넣었다. 매체·명암·디테일 지시가 없거나 광택을 부르는 말이 있으면 알리고, 막거나 프롬프트를 바꾸지 않는다.
- 품질 태그 없이 `safe`만 앞에 붙이는 비교용 `anima_base_plain`을 추가했다. 기존 Anima 경로는 그대로다.

## Unreleased — 3D 모델 출력 유형, 2026-12-22

- `MODEL_3D` 출력 유형과 workflow `model_3d_pixal3d`를 추가했다. 앞 그림(필수)과 왼쪽·뒤·오른쪽 그림으로 GLB를 만들고, Blender로 줄여 검사와 검수표까지 남긴다. `EXPERIMENTAL`·명시 선택 전용이며 뼈대와 동작은 만들지 않는다.
- CLI에 `--type model-3d`, `--view-left|back|right`, `--triangles`, `--texture-size`를, MCP `asset_build_brief`에 선택 인자 `model_3d`를 추가했다. 결과 종류는 `MODEL_RUN`이다.
- Blender는 `ASSETPIPE_BLENDER`, `blender.executable`, `PATH` 순으로 찾는다.
- 실제 생성은 1회 돌렸다. 원본에 매달린 삼각형 1개 때문에 열린 모서리 검사에서 실패했고, 줄이기 단계가 그런 삼각형을 지우게 고친 뒤 같은 원본이 모든 검사를 통과했다.

## Unreleased — Gemini API 이미지 provider, 2026-12-22

- 유료 `gemini_api` provider와 workflow `nano_banana_3`(글로 생성), `nano_banana_3_edit`(참조 최대 14장 편집)을 추가했다. `EXPERIMENTAL`·명시 선택 전용이다. 실제 생성은 초상화 표정 편집 1장(1212×1300)으로만 확인했다.
- 키는 `GEMINI_API_KEY` 환경변수나 git에서 제외한 `.env`에서만 읽고, 실행 기록에는 예상 요금과 키를 찾은 위치만 남긴다.
- `isekai_examiner`의 벽·초상화 편집 계약에 `nano_banana_3_edit`을 등록했다.

## Unreleased — 배경 제거 재처리와 누끼 경고, 2026-12-22

- MCP `asset_reprocess`와 CLI `assetpipe reprocess --run <run>`을 추가했다. 생성 없이 배경 제거만 다시 해서 새 run으로 남긴다.
- 재처리 옵션 `clean_enclosed_hair_gaps`(기본 꺼짐)는 윤곽 가까이의 머리카락 사이에 갇힌 흰 배경을 지우고, 지운 영역을 기록한다.
- 투명 납품마다 어두운 체크무늬 미리보기(`preview_dark_checker.png`)를 저장하고, 반투명 비율, 안쪽 반투명, 안쪽 구멍을 QA 경고로 알린다.
- `moss_image_edit`의 표정 편집은 인상과 색을 바꾸기 쉽다고 능력표와 문서에 적었다.

## Unreleased — MCP 런타임 버전 경고, 2026-12-22

- MCP 응답에 `runtime`을 넣었다. 재배포 뒤에도 켜져 있던 서버는 `STALE_MCP_RUNTIME` 경고를 낸다. 호출은 막지 않는다.

## Unreleased — rfxgen 5.0 설정, 2026-12-22

- `rfxgen.executable`을 `workspace/tools/rfxgen_v5.0/`의 공식 5.0 Windows 빌드로 지정했다. 실제 실행과 두 번 렌더링한 WAV의 해시 일치를 확인했다.

## Unreleased — rfxgen 버전 확인 제한, 2026-12-22

- rfxgen 버전 확인 제한을 10초에서 다른 CLI와 같은 45초로 늘렸다. PC가 바쁠 때 버전이 빈 값으로 기록되던 문제를 줄인다.

## Unreleased — 머리카락 틈 누끼 개선, 2026-12-22

- 로컬 누끼 모델을 `u2netp`에서 `isnet-anime`(Apache-2.0, `workspace/local_models/isnet-anime.onnx`, SHA-256 고정)로 바꿨다. 머리카락 사이와 광배 안쪽에 갇힌 흰 배경이 대부분 뚫린다. 자동 다운로드와 대체 모델은 없다.
- 좁은 틈 가장자리에 남던 흰 점은 원본 색으로 알파를 다시 계산해 없앤다(`alpha_processing.json`의 `gap_edges`).

## Unreleased — 후보·채택·거절과 채택 장부, 2026-12-20

- 결과 상태를 후보(CANDIDATE)·채택(ADOPTED)·거절(REJECTED)로 줄였다. 끝난 run은 Pixel Gate·해상도·루프·청취 결과와 상관없이 후보이고, 검사 결과는 `technical_qa`에 보인다. 무결성 차단은 그대로다.
- `assetpipe adopt|reject|adoptions`와 장부 `workspace/adoptions.jsonl`을 추가했다. MCP `asset_inspect_run`도 이 장부를 읽는다. 예전의 유효한 승인 기록은 채택으로 읽는다.
- Pixel64 애니메이션은 `--master <채택한 PNG>`로 시작할 수 있다. 정적 승인 기록 없이도 된다.
- capabilities_v1의 `review_required`는 모두 ADOPTION이고, 정적 승인·청취 행 대신 출력 종류별 ADOPT 행이 있다. 검증 기록이 없어도 끝난 run이 있으면 evidence가 REAL_RUNS다.

## Unreleased — AGENTS.md 한 쪽 정리, 2026-12-20

- AGENTS.md를 한 쪽으로 줄였다. 동결 목록과 날짜별 재개 문단을 빼고, 고정 규칙은 대체 경로 금지·숨은 재시도 금지·입출력 해시 기록 셋과 사람의 채택뿐이다.
- `_ported` 읽기 전용 규칙을 없앴다. 로컬 생성은 추가 승인이 필요 없고, 유료 클라우드 호출만 먼저 묻는다.

## Unreleased — 실험 잔해 보관, 2026-12-20

- `research/`, 추적 중이던 `workspace/` 실험 결과, 날짜별 검증·연구·정비 보고서를 지우고 태그 `archive/pre-cleanup-20261220`(109c91c)에 보관했다.
- 프롬프트 마이닝 원본은 `config/prompt_mining/`, STYLE MENU v1과 Krea1596 카탈로그는 `docs/style_menu/`, 설정이 읽는 근거는 `docs/evidence/`로 옮겼다. Pixel64 설계 문서는 날짜 없는 이름이 됐다.

## Unreleased — 넌픽셀 모션·레거시 walk 제거, 2026-12-20

- 넌픽셀 모션 job과 레거시 blue-tunic walk 경로를 제거했다. 넌픽셀 모션 스프라이트는 나중에 새로 만든다. Pixel64 애니메이션(walk·idle·attack, `pixel64-motion-*` CLI)은 남는다. 브리프 출력 종류는 PIXEL_STATIC·NONPIXEL_IMAGE·SFX·BGM이다.
- MCP 도구 `asset_continue_animation`과 `asset_build_brief`의 `action` 인자를 제거했다(도구 5개). 예전 브리프의 `animation` 블록은 받아서 무시한다.
- CLI의 `motion-*`·`factory motion-*` 명령, `create --motion-job`, `motion` 추가 의존성(opencv)을 제거했다.

## Unreleased — 참조 편집 정확한 크기, 2026-12-19

- 브리프만으로 불투명 참조 편집에 `resolution`을 적을 수 있다. `exact_resolution`이 없는 편집기는 같은 비율일 때만 로컬 리사이즈로 전달하고, 편집 원본 비율이 다르면 과금 전에 차단한다.

## Unreleased — 오디오 모델 사용법 정렬, 2026-12-18

- SFX 프롬프트를 Stable Audio 3 형식(`TrackType: SFX, …. Length: N seconds`)으로 만든다. 부정어와 외형·제약 문구는 보내지 않고 기록만 한다.
- YuE2 BGM은 먼저 ABC 악보를 계획하고, 연주곡이면 Vocal 음표를 Ins로 옮긴 뒤 요청 길이 구간만 렌더한다. 계획이 짧으면 렌더 전에 멈춘다.
- `audio_ace_music_flash_bgm`(ACE Music V1 Flash, EXPERIMENTAL)을 추가했다. 연주곡은 빈 가사로 보낸다.

## Unreleased — 테스트 병렬 실행, 2026-12-18

- `pytest-xdist`를 dev 의존성에 넣고 기본 `-n auto`로 돌린다. 이 PC에서 전체 테스트가 19분 24초에서 6분 31초로 줄었다. `-n 0`으로 끈다.
- 병렬 실행에서만 짧은 임시 기준 폴더를 쓰고(루트 `conftest.py`), 가짜 CLI 테스트의 probe 제한에 하한을 둬 부하로 인한 거짓 실패를 막는다. 운영 제한값은 그대로다.

## Unreleased — MOSS 편집 투명 입력, 2026-12-16

- ComfyUI 러너가 투명 픽셀이 있는 입력·참조 이미지를 순백에 합성해 올린다. 원본 해시와 사본 해시를 따로 기록한다.
- `moss_image_edit` 참조 편집에는 T2I용 구도·배경 문단과 `Subject:` 접두어를 붙이지 않는다.

## Unreleased — Pixel64 모션 H3 프롬프트, 2026-12-16

- Pixel64 walk/idle/attack 영상 프롬프트를 MiniMax H3 Ref2VA 공식 6구역 형식으로 바꿨다. 금지 목록을 빼고 대사 없음·소리 필드 N/A를 넣었다.
- 레퍼런스에 마스터 배경색을 기록하고 배경 문구에 쓴다. 투명 마스터는 레퍼런스로 받지 않는다.

## Unreleased — MOSS-Image 다중 참조 편집, 2026-12-15

- `moss_image_edit`(EXPERIMENTAL, explicit_only)를 추가했다. 편집 원본 1장과 `source.references`의 기준 이미지를 순서대로 붙인다.
- `asset_route`와 생성이 같은 참조 검사를 쓰고, `ROUTED`에 `max_reference_images`를 돌려준다. 실행 기록에 참조 순서·역할·해시를 남긴다.

## Unreleased — asset_inspect_run 대기, 2026-12-15

- `asset_inspect_run`에 선택 인자 `wait_seconds`(0~45)를 추가했다. 실행이 RUNNING인 동안 다시 읽고, 끝나면 바로 돌려준다.
- MCP 도구와 입력 스키마는 더 이상 동결하지 않는다. 바꿀 때는 같은 PR에서 기준 스키마와 테스트를 갱신한다(AGENTS.md).

## Unreleased — Pixel64 부분 편집, 2026-12-12

- 편집 세션, 수정 마스터의 별도 승인과 Pixel64 모션 연동을 추가했다. 장부에서 에이전트 시간과 사람 수정 시간을 구분한다.

## Unreleased — Pixel64 production path, 2026-11-07

- `krea2_pixel64` now applies the k2-pixel64 DoRA LoRA (all 360 tensors) via the experimental
  `integrations/comfyui_dora` node; the stock-loader graph stays as `krea2_pixel64_stock`.
- PIXEL_STATIC runs with `transparent_delivery` write a binary-alpha copy, preview and Aseprite round
  trip to `070_transparent/`; non-background borders stop as `BLOCKED_REVIEW_REQUIRED`.
- Add `pixel-transparent`, `pixel-edit` and `pixel-ledger` commands.
- ComfyUI runs check `required_custom_nodes` before submit: the node's loaded source hash must match
  the repository (`scripts/install_comfyui_dora.py --update --restart` installs and verifies).
- `create --palette-file` (.gpl/.hex/.txt) pins a project palette; transparent-delivery runs keep the
  declared background for keying and report delivery palette conformance.
- `review-resolution` records the size selection; `approve-static --transparent` adds a verified
  transparent delivery copy (master minus background only, Aseprite PASS, holes cleared or accepted).
- `krea2_pixel64` is VALIDATED (explicit_only). A ComfyUI entry stays VALIDATED only while its evidence
  record matches the current graph and custom node hashes; otherwise the loader demotes it to EXPERIMENTAL.
- MCP (same six tools and input schemas): `asset_capabilities` lists `validated_workflows`; `asset_inspect_run`
  adds `transparent_delivery`, `next_human_steps` and a re-verified `static_approval` for PIXEL_STATIC runs.

## Unreleased — rfxgen preset library, 2026-11-03

- Add `config/sfx_library` and `sfx-library list|add|approve`, plus `create --rfx-preset`: human-made
  `.rfx` files are registered as hash-pinned CANDIDATEs and become APPROVED only from a run that rendered
  them with a PASS listening record. Renders stay review-required; no presets are shipped.

## Unreleased — rfxgen synth SFX offline contract, 2026-11-03

- Add EXPERIMENTAL explicit-only `sfx_rfxgen` inside `SFX` (`create --type sfx --rfx`): renders a
  hash-pinned human-made `.rfx` once, validates the file first, 0.02–10 s QA, same listening review.
  Zero real rfxgen executions: OFFLINE_CONTRACT_PASS / GENERATION_NOT_RUN.

## Unreleased — general reference edits, 2026-11-01

- Any asset class may declare `reference_edit_contracts`; opaque classes use `EXACT_RGB` input and
  `LOCAL_RESIZE_SAME_ASPECT` delivery (no crop/pad/stretch). Portrait contracts behave as before.
- New edit kinds `CLEANUP` (remove named text/watermark/artifacts) and `DETAIL_EDIT`; isekai wall layer
  gains Codex/Grok edit contracts. Offline only; no generation was run.

## Unreleased — inspect CLI provider runs, 2026-11-01

- `asset_inspect_run` no longer fails on Codex/Grok runs whose provider record keeps the CLI's
  original save path (e.g. `~/.codex/generated_images`); it shares the Factory exemption, and all
  other references must still be inside configured roots. Existing manifests read unchanged.

## Unreleased — manifest-spec delivery and pixel palette budget, 2026-10-31

- NONPIXEL_IMAGE briefs with `constraints.resolution` + `transparency: true` (and optional new
  `max_file_kb`) get local background removal and exact contain resize without a project SOT;
  QA fails files over `max_file_kb`. Review gates are unchanged.
- PIXEL_STATIC quantizes to the 32-color budget (or brief palette) before Pixel Gate.
- README documents MCP runtime redeploy (`workspace/mcp_runtime/redeploy.py`).

## Unreleased — Grok empty session folder cleanup, 2026-10-31

- Remove Grok session folders a run created in the user's Grok home only when they stay
  empty; session images referenced by provenance `source_path` are kept.

## Unreleased — motion export names per action, 2026-10-31

- Name Godot/Phaser motion exports from the request: `<action>.tres` and Phaser key
  `<asset_id>_<action>` (recorded in `placement.json`), so several actions no longer collide.

## Unreleased — Aseprite output decoding, 2026-10-31

- Decode Aseprite output as UTF-8 with replacement so non-ASCII (e.g. Korean) paths on
  Windows code pages raise the coded Aseprite error path instead of UnicodeDecodeError.

## Unreleased — run status after lost processes, 2026-10-31

- MCP inspection reports FAILED when the generation process exited while its manifest was RUNNING;
  ComfyUI waits fail fast when a prompt is neither queued nor in history.

## Unreleased — low-severity hardening, 2026-10-31

- Report a hung `codex login status` as UNAVAILABLE, not logged out; require factory statuses to
  end in `REVIEW_REQUIRED`; publish listening/style reviews atomically; keep ACTIVE CLI evidence
  inside the repository root.

## Unreleased — motion timing on millisecond containers, 2026-10-31

- Accept constant-rate WebM/MKV motion clips whose timestamps are rounded to the container
  timebase (e.g. 24/30 fps at 1 ms); real frame-interval jitter is still rejected.

## Unreleased — routing and contract gate fixes, 2026-10-31

- Reject attached short CLI options (`-sVALUE`, `-C/tmp`) in registry `cli_args`; check
  equipment `subject_side`/`location` against the source trait even without `visible_count`;
  return PromptSpec schema errors as BLOCKED; record model_profile-based selection as explicit.

## Unreleased — paid-run record preservation, 2026-10-31

- Keep provider/factory records after a generation request was sent: validate variant/factory
  result inputs with the planned allowed roots, parse full CLI output (trim logs only), copy
  orphan outputs into the run, record unexpected post-run errors, check ComfyUI output folders
  before queueing, never leave `generation.json` RUNNING, and record motion child receipts first.

## Unreleased — BGM output class offline contract, 2026-10-30

- Add `BGM` (`create --type bgm`, `bgm-review`) on an EXPERIMENTAL ComfyUI YuE2 workflow
  validated against captured `object_info`: instrumental/loop defaults, duration/clipping/loudness
  QA, whole-file loop point and seam check, explicit listening review. Zero generations run.

## Unreleased — Factory CLI provider provenance, 2026-10-30

- Fix `factory execute` marking successful Codex/Grok candidates FAILED after generation:
  only the provider's original save location (`source_path`) is exempt from root checks.
  Identity variants reuse the same check instead of skipping manifest validation.

## Unreleased — project identity edits and alpha delivery, 2026-10-30

- Add explicit Grok/Codex project reference edits with exact RGBA input, pinned SOT,
  fixed preserve lists, one-attempt execution and local portrait alpha delivery.
- Preserve opaque RGB and verify neutral source backdrops; reject injected image
  arguments and mismatched edit tools. Record real edits and per-output user identity
  acceptance while keeping final art/Golden/Aseprite approval separate.

## Unreleased — same-character expression/pose variants, 2026-10-28

- Add `factory variant-plan/variant-run`: one selected NONPIXEL_IMAGE base, explicit reference-edit
  provider, fixed preserve lists, one authorized attempt in the shared Factory budget. Fake-CLI tests only;
  no real generation. Grok is the only registered edit path; Codex and AGY remain follow-up steps.

## Unreleased — explicit nonpixel motion through create, 2026-10-27

- Connect `create --type nonpixel-animation --motion-job` and the core create API
  to the existing Factory motion coordinator, pinned plan and original budget gates.
- Reject mixed direct overrides, missing job/plan/output and replay generation
  consent before dispatch; keep parent stills and terminal failure evidence intact.
- Preserve prompt/brief-only blocking, default research settings, still/SFX paths,
  six MCP arguments and all review/activation gates. No new live generation authorized.

## Unreleased — nonpixel production priority, 2026-10-27

- Apply the user's decision to prioritize nonpixel still images and animation;
  defer pixel production work to research without deleting existing paths.
- Reconcile the Factory index with implemented explicit motion jobs and dated
  replay/engine evidence. Record remaining entrypoint, quality, game integration
  and separately authorized generation gates. No runtime/default changes.

## Unreleased — existing-image Pixel64 postprocessing A/B, 2026-10-27

- Compare two archived raw images through existing Refiner orders and isolated
  Pixel Art Fixer defaults; re-evaluate eight outputs with the unchanged Gate.
- Record correct automatic 64px detection but 879/853-color external outputs
  failing the 24-color Gate. Do not promote or add automatic postprocessing.
- Preserve zero-change Safe Refiner results, historical CPU replay differences,
  all 104 archive files and explicit review/adapter limitations. Zero generations.

## Unreleased — Pixel64 loader candidate isolation, 2026-10-27

- Execute reviewed InvokeAI grouping/value conversion on the unchanged adapter:
  retain all 120 magnitudes without installing a provider or inferring alpha.
- Compare extracted weight/parameter methods with the pinned ai-toolkit forward:
  54 synthetic CPU cases, 24 within tolerance and 30 different. Record full-strength
  FP32 agreement separately from fractional-strength and BF16 differences.
- Keep candidate adoption blocked; add static-only RunComfy A/B merge inspection.
  Production code, installed loaders, defaults, generation and reviews unchanged.

## Unreleased — Pixel64 distribution/export provenance, 2026-10-27

- Confirm local LoRA full-file hash/size against publisher HF revision and Civitai
  version. Preserve bounded missing-training/config evidence and sample workflow
  widget/download-hint disagreement without installing models or adopting defaults.
- Execute pinned official parser functions with ten byte-identical dependencies:
  120 A/B patches and 120 unloaded magnitude keys; no installed-loader patch.
- Record evidence in docs/research/KREA2_PIXEL64_PROVENANCE_20261027.md/json.
  Production code/config, generation, approval and compatibility state stay unchanged.

## Unreleased — bounded Pixel64 CUDA base compatibility probe, 2026-10-27

- Add explicit CUDA base-projection mode to the existing loader diagnostic;
  keep CPU default and reject GPU use of the CPU-only LoRA hypothesis.
- Execute eight native CUDA input cases across two real FP8 projections with
  unchanged state/flags; reproduce all 24 prior CPU hybrid case records exactly.
- Preserve INCOMPLETE_ADAPTER: 120 magnitude keys remain unloaded. No image
  generation, GPU LoRA/full-model approval, checkpoint or production activation.
- See docs/research/KREA2_GPU_BASE_20261027.md for evidence, limits and rollback.
- Complete required install/CLI and 778 offline tests with one unavailable-data
  skip; GPU base checks do not promote the incomplete LoRA or certify image quality.

## Unreleased — explicit Factory motion jobs, 2026-10-27

- Add additive Factory motion prepare/plan/run/inspect commands, binding request,
  video/prepared inputs and explicit v1/v2 recipes. Reuse the existing package,
  recipe, root/hash and single-attempt generation gates; no default activation.
- Export native Godot SpriteFrames and Phaser atlas/animation resources with
  exact sprite bytes, original frame lineage and pivot placement metadata.
- Replay existing fox/rabbit videos through the installed CLI with exact 20/28
  RGBA results, then consume both native exports in actual engines. Zero new
  generation requests; all candidates remain REVIEW_REQUIRED.
- See docs/factory/MOTION_JOB.md and MOTION_JOB_VALIDATION_20261027.md for scope,
  checks, remaining blocks and rollback.
- Validate required install/CLI checks and 772 offline tests passed with one
  unavailable-data skip; preserve 725 existing source/candidate/evidence files.

## Unreleased — Godot diagnostic startup scheduling, 2026-10-27

- Reproduce early animation wrap caused by pre-start work/current-frame delta
  in the isolated harness. Preserve raw failing control evidence.
- Add a 60Hz validation fixture that waits for stable process/wall intervals,
  starts after animation processing and avoids readback while measuring playback.
- Verify six guarded conditions in headless and actual OpenGL against a declared
  ±22ms cycle tolerance, preserving source assets and production game runtime.
- See docs/factory/GODOT_STARTUP_TIMING_20261027.md for measurements and limits.
- Complete required install/CLI checks and 756 offline tests (one unavailable-data
  skip); verify fail-closed native controls and 241 unchanged source/candidate hashes.

## Unreleased — actual rabbit Godot/Phaser import, 2026-10-27

- Reuse isolated native engine fixtures for the rabbit's 28-frame RGBA candidate.
  Execute actual imports, three playback loops, 56 native rendered captures and
  frame/pivot/readback checks; preserve all 241 source/candidate file hashes.
- Measure a 1..2 screen-pixel boot-bottom/baseline gap on both backgrounds.
  Keep anatomical foot contact and Godot's shortened first-cycle timing open.
- Document evidence and rollback in docs/factory/RABBIT_ENGINE_IMPORT_20261027.md.
  No production source/config change, generation or human/Golden approval.

## Unreleased — rabbit-specific offline loop and alpha recipe, 2026-10-27

- Add optional v2 recipe white-distance input (explicit integer 0..60) while
  preserving fixed v1 behavior and reusing the verified connected-border utility.
  Keep source RGB, alpha monotonicity, provenance and all review gates.
- Reject the rabbit's destructive distance-60 mask. Select source frames 14..41
  and explicit distance 32 after comparison; preserve original frames and failed
  analysis. No generation, inferred cleanup regions or automatic approval.
- See docs/factory/RABBIT_MOTION_RECIPE_20261027.md for evidence and rollback.
- Validate with 756 offline tests passed, one unavailable-data skip, actual
  rabbit v2 and fox v1 CLI replays, 122 source hashes and exact APNG roundtrip.

## Unreleased — source style semantics for motion research, 2026-10-27

- Revalidate styled references against their original still workflow and exact
  historical compilation before deriving natural-language video instructions.
  Preserve style contracts, subject/camera context and source provenance.
- Reject source drift, unsupported capabilities and overrides. Bind shared
  compiler code to the existing one-request research plan. Keep production
  dispatch, six MCP contracts and human/Golden gates unchanged.
- Complete the already authorized rabbit video once: 56 frames at 24fps,
  original/graph/history retained, five package output hashes verified and
  research configuration restored. Rabbit loop/alpha/engine/art review remains pending.
- Validate with 750 offline tests passed, one unavailable migration-data skip,
  and the required editable install/CLI checks.
- See docs/factory/MOTION_SOURCE_STYLE_20261027.md for execution evidence,
  limitations and rollback.

## Unreleased — second-character source and motion blocker, 2026-10-27

- Generate one user-requested white-rabbit reference through the existing six-tool
  Asset Pipeline route; preserve technical QA, actual framing/pose discrepancies
  and pending art review. No repair generation or provider fallback.
- Reproduce STYLE-107 still-workflow binding conflict in the existing motion plan.
  Preserve the style lock and stop before video upload/budget/queue; no second-character E2E PASS.
- Record the explicit motion-style compiler integration gap without production
  code/config changes. See docs/factory/MOTION_SECOND_CHARACTER_20261027.md.

## Unreleased — explicit offline motion review recipes, 2026-10-27

- Add versioned recipe schema and plan/apply/inspect CLI for explicit contiguous
  frame selection, preserved or declared white alpha and local cleanup regions.
- Bind source/code/parameters to a plan hash; preserve intermediates, source
  lineage, failure receipts and separate pending review stages. No generation,
  retry, inferred selection, approval API or production/MCP changes.
- Share existing bounded atlas packing with the video package; retain verified
  algorithms. Replay the real fox asset through installed CLI with all 20 RGBA
  frames matching manual cleanup. See docs/factory/MOTION_REVIEW_RECIPE.md.

## Unreleased — real Godot / Phaser import checks, 2026-10-27

- Import the unchanged 20-frame RGBA candidate into isolated Godot 4.7.2 and
  Phaser 4.2.1 projects; exercise actual native animation/resource/origin APIs.
- Capture real Godot OpenGL and Chromium WebGL renders, verify frame order,
  steady loops and visible imported pixels. Preserve startup-timing limitations.
- Documentation/evidence only; no production/runtime/asset/approval changes.
  See docs/factory/MOTION_ENGINE_IMPORT_20261027.md for methods and remaining gates.

## Unreleased — requested leg-gap and ground cleanup, 2026-10-27

- Make a separate alpha-only candidate removing pale lower-body matte and ground
  remnants in explicit regions; preserve RGB, dark boot cores, timing and pivots.
- Verify all 20 atlas/APNG frames, unchanged source hashes and untouched review
  state. No generation or runtime changes; see docs/factory/MOTION_ALPHA_CLEANUP_20261027.md.

## Unreleased — explicit motion alpha comparisons, 2026-10-27

- Reuse existing local U2NetP and edge-connected white-mask primitives on separate
  copies of the 20-frame loop. Retain masks, RGBA atlases and true-alpha previews.
- Reject the learned mask for white-feature alpha loss; keep the border mask as
  NEEDS_CLEANUP for bright fringe and residual shadow. No quality PASS or fallback.
- Verify RGB/source/timing preservation and decoded APNG frames; leave runtime,
  configuration and human approval unchanged. See docs/factory/MOTION_ALPHA_CANDIDATE_20261027.md.

## Unreleased — derived fox loop candidate, 2026-10-27

- Extract original frames 13..32 as a separate 20-frame/24fps candidate; preserve
  full source lineage and reuse FFV1 plus existing offline motion packaging.
- Verify every raw/aligned pixel, atlas cell, timing and pivot against source;
  record endpoint RGB change without treating it as animation approval.
- Keep original artifacts and human review unchanged; no generation or runtime
  changes. See docs/factory/MOTION_LOOP_CANDIDATE_20261027.md.

## Unreleased — advisory review of existing fox motion, 2026-10-26

- Inspect all 56 preserved frames, loop boundary and top-border contacts; reuse
  existing motion metric/cycle proxies without editing verified algorithms.
- Record loop/headroom/anchor correction priorities and produce separate review
  previews. Preserve 119 artifact hashes and untouched human review state.
- No generation, asset correction, runtime/config change or approval. See
  docs/factory/MOTION_ADVISORY_REVIEW_20261026.md for measurements and limitations.

## Unreleased — one authorized real motion E2E, 2026-10-26

- Run the existing single-reference research executor once after explicit user
  approval: 512x512, 56 frames at 24fps, seed 7725. One reservation/upload/queue
  submission, zero retries; server history exactly matches the submitted graph.
- Preserve original MP4, decoded/raw/aligned frames, 4096x3584 sprite atlas,
  timing/pivots and untouched review package; verify hashes and all atlas cells.
- Restore temporary research configuration byte-for-byte after execution and
  preserve source hashes. No runtime code or production activation changes.
  Candidate remains REVIEW_REQUIRED; see docs/factory/MOTION_REAL_E2E_20261026.md.

## Unreleased — motion pre-generation evidence, 2026-10-26

- Reuse existing preparation, inspection and execution-plan CLI/API with one real
  existing nonpixel candidate; freeze a 512x512/56-frame/24fps/seed-7725 plan.
- Recheck 15 live node schemas, 5 server-listed model names, selected graph inputs
  and SHA-256 of 43.84 GB of local weights. Preserve source bytes and review state.
- Documentation/evidence only: no runtime/config change, authorization, upload,
  queue submission, generation or budget reservation. See
  docs/factory/MOTION_LIVE_PLAN_20261026.md for hashes and remaining gates.

## Unreleased — independent JSON staging, 2026-10-26

- Exclusively create a same-directory temporary file for each manifest write,
  eliminating collisions through the previously shared `.json.tmp` path.
- Serialize short publication calls within the process; distinct sources alone
  still reproduced Windows error 5 under simultaneous replacement.
- Preserve single-attempt atomic replacement, failed staging evidence and previous
  target bytes on denial. No provider/file-publication retries or gate changes.
- Add concurrent publication and real Windows share-delete lock regressions.
  See docs/maintenance/MANIFEST_STAGING_20261026.md for evidence and limits.

## Unreleased — isolated native-FP8 LoRA hypothesis, 2026-10-25

- Extend existing research diagnostics with explicit alpha/source guards and a
  native base-forward callback, preserving dense mode and native quantization flags.
- Exercise real A/B/magnitude values on two actual FP8 projections: 24 exact
  controlled-hybrid comparisons, zero-strength noops and magnitude sensitivity.
- Check native quantized state, input/weight immutability and source/file hashes.
  Reject blocked/mismatched requested probes with exit 2 and preserve evidence.
- No full model integration, installed loader patch, generation or quality claim.
  See docs/research/KREA2_FP8_LORA_ISOLATION_20261025.md.

## Unreleased — unique advisory review directories, 2026-10-25

- Allocate each visual review a UUID directory and retain the clock value as
  `created_at`, so identical timestamps cannot collide on the output directory.
- Preserve source bytes, review/approval state and existing artifacts. Add a
  frozen-clock regression to the existing review-preservation test; no retries
  or generation changes. See docs/maintenance/REVIEW_DIRECTORY_COLLISION_20261025.md.

## Unreleased — Windows Factory reservation namespace race, 2026-10-25

- Fix false configured-root rejection when concurrent directory creation leaves
  an extended Windows prefix on an otherwise equivalent resolved budget path.
- Keep filesystem resolution first, existing successful spellings, configured
  roots, atomic reservation and provider retry behavior unchanged. Restrict
  alias comparison to ordinary DOS/UNC semantics; retain special namespaces.
- Add deterministic budget/reservation alias injection and boundary regression
  tests, including existing/missing symlink and junction escape paths.
  See docs/maintenance/FACTORY_ROOT_NAMESPACE_RACE_20261025.md.

## Unreleased — Krea2 actual base contract probe, 2026-10-25

- Extend the existing loader diagnostic with optional workflow-bound base hashing,
  header/meta-device Krea2 detection and installed native key mapping.
- Verify all 120 actual adapter targets' shapes and FP8 scale metadata. Reproduce
  120 unloaded magnitude keys with that base-derived map; no complete adapter PASS.
- Opt in to two actual base-only FP8 projection loads/dequantizations/CPU forwards;
  preserve native layer flags and report quantized-vs-dense differences explicitly.
- Record conditional PEFT alpha=rank source evidence without inventing authored
  configuration or raw/Turbo base equivalence. Production remains BLOCKED.
  See docs/research/KREA2_BASE_CONTRACT_20261025.md.

## Unreleased — Krea2 ordered dense inference candidate, 2026-10-25

- Extend the existing offline diagnostic with an explicit ordered forward that
  preserves low-rank, scale, normalization, correction and addition ordering.
- Match pinned upstream dense CPU outputs exactly in 960 FP64/FP32/BF16 cases;
  reject twelve unsupported-input cases and verify input tensors are unchanged.
- Keep the old merged candidate and its BF16 failure as a counterexample. Keep
  actual weights, FP8/quantized integration and production compatibility blocked.
- No generation, weight conversion, installed patch or CLI/MCP change. See
  docs/research/KREA2_DORA_ORDERED_20261025.md.

## Unreleased — Krea2 DoRA numeric candidate, 2026-10-25

- Pin a public ai-toolkit commit declaring 0.12.9 and hash-check the inspected
  version interval; the exact author's training checkout remains unverified.
- Add an isolated dense CPU merge candidate and execute pinned upstream method
  bodies on 216 synthetic fixtures, plus eight unsupported-input rejections.
- FP32/FP64 meet the stated tolerances; all 48 nonzero BF16 cases mismatch.
  Exit 2 records that blocked diagnostic instead of reporting full compatibility.
- Preserve production code, weights, workflows, installed loaders and review
  gates. No image generation or model-quality improvement is claimed.
  See docs/research/KREA2_DORA_NUMERIC_20261025.md.

## Unreleased — Krea2 Pixel64 loader audit, 2026-10-25

- Reproduce incomplete parsing with the installed CPU loader: 240 A/B tensors
  consumed, 120 magnitude tensors unloaded, 120 patches without DoRA scale.
- Add a read-only diagnostic and regression coverage preventing partial parser
  results from being called full model compatibility. Record source/weight hashes.
- Document shape and normalization differences that prevent a blind key rename;
  no weights, installed loader, workflow defaults or review gates are changed.
- Generation and image-quality comparison remain NOT_RUN / NOT_MEASURED.
  See docs/research/KREA2_LOADER_COMPATIBILITY_20261025.md.

## Unreleased — single-reference motion research executor, 2026-10-24

- Connect one existing nonpixel parent through the shared prompt compiler,
  explicit ComfyUI workflow, original-video preservation and existing sprite packer.
- Require exact plan-bound one-request probe consent, all configured weight
  hashes, live schema/inventory gates and a durable root-scoped reservation.
- Correlate upload, submitted/history graph and video prefix; preserve failures,
  block retries and revalidate sources after generation and packing.
- Add an explicit natural-language research profile without replacing still/SFX
  defaults. Research execution stays disabled, workflow stays EXPERIMENTAL and
  no real model generation or reference-semantic approval is claimed.

## Unreleased — video preflight and prepared inputs, 2026-10-23

- Add read-only motion preflight with explicit registered workflow, source,
  timing, compiler-profile and optional local installation checks.
- Preserve all ordered reference images and configuration fingerprints in a
  fresh research directory; reject source/configuration/copy/review-state drift.
- Keep PREPARED_BLOCKED, zero uploads/dispatches/reservations and unchanged six
  MCP contracts. Actual generation adapter, role-consumption proof and real I2V
  E2E are still pending. No deleted experimental executor is restored.

## Unreleased — M3 audit and offline motion packaging, 2026-10-23

- Re-audit M3.0–M3.6 against main 4320bf864add; distinguish implementation,
  offline checks, historical generation and outstanding real E2E gates.
- Add an explicit existing-video research package command reusing the decoder,
  extractor, alignment, source validation and manifest writer. Preserve original
  video, chronological frames, FPS, pivots and review-required atlas outputs.
- Add read-only local LoRA/header/loader and ComfyUI inventory evidence collection.
  No provider dispatch, model installation, runtime switch or approval is added.
- Actual I2V generation, alpha removal, Pixel64 comparison and game-engine imports
  remain blocked or not run. See docs/factory/M3_REAUDIT_20261023.md and
  docs/factory/M3_OFFLINE_VALIDATION_20261023.md for evidence and limits.
