# 캐릭터 그림에서 동작 시트 만들기

`NONPIXEL_ANIMATION` 출력 유형은 비픽셀(손그림·일러스트) 캐릭터 한 장으로 게임용 동작 시트 후보를 만듭니다.
로컬 영상 모델이 동작을 한 번 그리고, 파이프라인이 배경을 빼고 프레임을 골라 정해진 셀에 맞춥니다.
한 번 실행하면 동작 하나가 나옵니다. 64px 픽셀 동작은 [Pixel64 애니메이션](factory/PIXEL64_ANIMATION.md)을 쓰세요.

workflow는 `nonpixel_motion_h3`(MiniMax H3 Ref2VA) 하나입니다. `EXPERIMENTAL`이라 workflow id와 experimental 허용을
명시해야 합니다. ComfyUI가 켜져 있어야 하고 FFmpeg가 필요합니다. 유료 API는 쓰지 않습니다.

```powershell
assetpipe create --type nonpixel-animation --project game-a --asset-id swordsman --reference swordsman.png --motion run --workflow nonpixel_motion_h3 --allow-experimental --seed 42
```

MCP에서는 `asset_build_brief`에 `requested_output_type: NONPIXEL_ANIMATION`, `reference_image`, `workflow_id`,
`motion` 객체를 넘깁니다. 돌려받은 Brief의 `workflow_preferences.allow_experimental`을 `true`로 바꾼 뒤
`asset_route`, `asset_generate`, `asset_inspect_run` 순서로 부릅니다.

## 동작

| `action` | 프레임(기본) | fps | 재생 |
| --- | --- | --- | --- |
| `idle` | 4–10 (6) | 6–10 | 반복 |
| `walk` | 4–12 (8) | 8–12 | 반복 |
| `run` | 4–12 (8) | 10–14 | 반복 |
| `attack` | 4–12 (8) | 12–14 | 한 번. 타격 프레임을 제안 |
| `hit` | 2–6 (4) | 12 | 한 번 |
| `downed` | 3–10 (6) | 10 | 한 번. 마지막 프레임이 누운 자세 |

fps를 정하지 않으면 영상의 원래 속도를 이 범위 안으로 맞추고, 원래 속도는 `natural_fps`로 기록합니다.

## 캐릭터 그림

- 온몸과 무기가 다 들어간 한 장. 게임에서 쓸 방향을 보고 선 자세가 좋습니다.
- 배경은 투명하거나 단색이어야 합니다. 사진이나 풍경 배경은 생성 전에 거부합니다.
- 단색 배경 그림에서 팔과 몸 사이처럼 **캐릭터가 둘러싼 배경**은 하이라이트일 수도 있어 저절로 지우지 않습니다.
  `asset_route`의 `motion_reference.enclosed_background`에 자리가 나옵니다. 배경이면 `seed_xy`를 `motion.holes`에 넣으세요.
  그대로 두면 영상 모델이 흰 망토 같은 것으로 바꿔 그립니다.

## Brief `motion` 설정

| 필드 | 기본값 | 설명 |
| --- | --- | --- |
| `action` | 필수 | 위 표. CLI `--motion` |
| `cell_size` | 192 | 정사각 셀, 64–512. CLI `--cell` |
| `pivot` | 192 셀에서 `[96, 164]` | 두 발 사이의 바닥점. 다른 셀에서는 같은 비율. CLI `--pivot X Y` |
| `subject_height` | 피벗 높이의 80% | 서 있는 키(px). 같은 캐릭터의 모든 동작에 같은 값을 쓰세요. CLI `--subject-height` |
| `frame_count`, `fps` | 위 표 | CLI `--frame-count`, `--fps` |
| `note` | 없음 | 움직임 한 가지를 영어로. 예: `the sword stays in the right hand`. CLI `--motion-note` |
| `holes` | 없음 | 투명하게 비울 갇힌 배경의 좌표 목록. CLI `--hole X Y` |
| `source_video`, `frames` | 없음 | 이미 만든 영상을 다시 자릅니다. 아래 참고 |

## 결과

| 위치 | 내용 |
| --- | --- |
| `040_sprite/sprites.png` | 가로 한 줄 시트(RGBA). **채택할 파일** |
| `040_sprite/frames/` | 프레임별 PNG |
| `040_sprite/<동작>.tres`, `phaser-*.json`, `placement.json` | Godot SpriteFrames, Phaser, 셀·피벗·fps·타격 프레임 제안 |
| `020_motion/review_sheet.png`, `preview.gif` | 어두운 배경과 밝은 배경의 검수표(빨간 선이 피벗), 재생 속도의 미리보기 |
| `020_motion/contact_sheet.png` | 영상 전체 프레임과 번호. 고른 프레임에 별표 |
| `020_motion/motion_receipt.json`, `motion_qa.json` | 입력·출력 해시, 고른 프레임, 측정값, 확인할 점 |

`motion_qa.json`의 `status`는 확인할 점이 없으면 `PASS`, 있으면 `NEEDS_REVIEW`입니다. 후보를 숨기지 않습니다.

| 확인할 점 | 뜻 | 할 일 |
| --- | --- | --- |
| `NO_CLEAR_CYCLE` | 반복 주기가 뚜렷하지 않음 | 접촉 시트에서 프레임을 직접 고르기 |
| `MOTION_JUMPS` | 영상이 중간 자세를 건너뜀. 한 번에 움직인 비율(`share`)이 0.3을 넘음 | `video_frame` 앞뒤를 보고 새로 생성 |
| `STARTS_MID_ACTION` | 한 번짜리 동작이 원래 자세에서 시작하지 않음. 크기도 면적으로 어림함 | 대기 동작과 이어지는지 보고 필요하면 새로 생성 |
| `CUT_BY_CELL` | 무기나 몸이 셀 밖으로 나감 | `subject_height`를 줄이거나 큰 셀로 다시 자르기 |
| `CUT_BY_VIDEO_FRAME` | 영상 화면 밖으로 나감 | 다른 프레임을 고르거나 새로 생성 |
| `FEET_LEAVE_FLOOR` | 제자리 동작에서 발이 2px 넘게 움직임 | 프레임을 바꾸거나 새로 생성 |
| `DETACHED_SHAPES` | 몸과 떨어진 조각(불꽃, 먼지 등) | 그 프레임을 빼고 다시 자르기 |
| `REFERENCE_ENCLOSED_BACKGROUND` | 둘러싸인 배경이 남아 있음 | `holes`를 지정해 새로 생성 |
| `REFERENCE_TOUCHES_EDGE` | 그림이 가장자리에서 잘렸을 수 있음 | 여백이 있는 그림 쓰기 |

이 검사는 얼굴, 장비, 손의 변형을 보지 않습니다. 검수표와 미리보기를 눈으로 확인하세요.

## 생성 없이 다시 자르기

프레임, 셀 크기, 키, fps만 바꿀 때는 영상을 다시 만들지 않습니다. 새 실행으로 기록되고 몇 초면 끝납니다.
캐릭터 그림과 `holes`는 영상을 만들 때와 같은 값을 주세요.

```powershell
assetpipe create --type nonpixel-animation --project game-a --asset-id swordsman --reference swordsman.png --motion attack --source-video <이전 실행>/010_generation/<영상>.mp4 --frames 0 3 8 19 21 26 28 33 --workflow nonpixel_motion_h3 --allow-experimental
```

## 하는 일

1. **참조 그림**: 캐릭터에 없는 색(초록, 자홍, 파랑 중)을 골라 그 배경 위에 캐릭터를 세웁니다.
2. **영상**: 768px, 24fps, 56프레임 영상을 한 번 만듭니다. 실패해도 저절로 다시 하지 않습니다.
3. **배경 빼기**: 가장자리 픽셀을 캐릭터와 배경이 섞인 색으로 보고 투명도를 구한 뒤 배경색을 덜어 냅니다.
4. **프레임 고르기**: 반복 동작은 한 주기를 고르게, 한 번짜리 동작은 움직인 양이 고르게 나뉘도록 고릅니다.
   숨쉬기의 주기가 뚜렷하지 않은 `idle`은 숨의 양 끝 사이를 왕복시켜 이음매를 없앱니다(`THERE_AND_BACK`).
5. **셀에 놓기**: 한 동작의 모든 프레임에 같은 배율과 기준점을 씁니다. 프레임마다 따로 맞추지 않으므로 흔들림은
   숨겨지지 않고 `floor_shift_px`로 보고됩니다. 배율은 영상 첫 프레임이 참조 자세와 같으면 키로, 아니면 면적으로 구합니다.
