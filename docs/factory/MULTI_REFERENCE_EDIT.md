# 다중 참조 편집 (MOSS-Image, 2026-12-15)

사용자가 2026-12-15에 연 범위입니다. 로컬 ComfyUI의 MOSS-Image 편집 LoRA로, 편집 원본 1장과
시각 기준 이미지 여러 장을 함께 넣어 편집합니다. 상태는 `EXPERIMENTAL`, `explicit_only`이고
실제 생성 증거가 쌓이기 전까지 자동 선택되지 않습니다.

## Brief 형식

```json
{
  "source": {
    "type": "REFERENCE_IMAGE",
    "paths": ["/game/design/refs/source.png"],
    "references": ["/game/design/refs/uniform.png"]
  },
  "workflow_preferences": {"id": "moss_image_edit", "allow_experimental": true}
}
```

- `paths`에는 편집 원본을 정확히 1장 넣습니다. 출력 크기는 이 원본(1.0MP로 맞춘 크기)을 따릅니다.
- `references`의 이미지는 입력 순서대로 `images.image_1`부터 붙습니다. 프롬프트에서 몇 번째 이미지가
  무엇인지 적어야 합니다. 예: "Change only the jacket to the uniform in image 2."
- 이 규칙은 `source.type: REFERENCE_IMAGE`에만 적용됩니다. `DOCUMENTS`의 `references`는 뜻이 다릅니다.
- `aspectRatio`는 쓸 수 없습니다(`SOURCE_SIZED_OUTPUT`). 납품 크기는 로컬 납품 단계에서 맞춥니다.

## 한도와 차단

`asset_route`와 생성 단계는 같은 검사(`reference_inputs`)를 씁니다. 다음은 생성 호출 전에 막힙니다.

| 경우 | 사유 코드 |
| --- | --- |
| 원본+기준 수가 워크플로 한도 초과 | `REFERENCE_COUNT_UNSUPPORTED` |
| 파일 없음 | `REFERENCE_MISSING` |
| 읽을 수 없거나 PNG/JPEG/WebP가 아님 | `REFERENCE_FORMAT_UNSUPPORTED` |
| 실험 동의 없음 | `EXPERIMENTAL requires explicit opt-in` |

`ROUTED` 응답의 `max_reference_images`는 편집 원본을 포함한 최대 장수입니다.

| 워크플로 | `max_reference_images` |
| --- | --- |
| `moss_image_edit` | 4 |
| `nano_banana_3_edit` (유료) | 14 (실제 생성은 1장 편집만 확인, 여러 장은 검증 전) |
| `codex_imagegen`, `grok_imagine` | 1 (여러 장 첨부는 검증 전) |
| `krea2_style_reference` | 2 (편집이 아니라 화풍 기준, [STYLE_REFERENCE](STYLE_REFERENCE.md)) |
| 텍스트 전용 워크플로 | 0 |

MCP에서 허용 루트 밖 경로는 `asset_route` 호출 자체가 오류로 거부됩니다(BLOCKED 응답이 아님).
프로젝트 참조 편집 컨트랙트(`isekai_examiner`)는 계속 1장만 받습니다.

## 실행 기록

- run manifest `generation.reference_inputs`: 원본과 기준본의 순서(`order`), 역할(`source`/`reference`),
  경로, SHA-256. provider를 부르기 전에 기록합니다.
- ComfyUI `generation.json`의 `reference_images`: 기준본마다 순서, SHA-256, 업로드된 이름.

## 그래프와 러너

`config/workflows/moss_image_edit_api.json`은 설치된 Comfy-Org 템플릿 `image_moss_image_edit.json`
(SHA-256은 파일에 기록)을 API 형식으로 옮긴 것입니다. 비교 노드와 메모를 빼고 참조 칸 3개를 더했습니다.
추가 참조는 0.5MP로 줄입니다. 8GB VRAM을 고려한 값이며 품질 영향은 검증하지 않았습니다.

워크플로 파일의 `reference_slots`는 칸마다 바인딩, 비었을 때 지울 노드, 끊을 입력을 적습니다. 로더는
지운 노드를 다른 노드가 계속 참조하면 거부합니다. 러너는 참조를 순서대로 업로드해 칸을 채우고 빈 칸은
그래프에서 뺍니다.

## 실제 실행 1회 (2026-12-15, 로컬 RTX 5060 Laptop 8GB)

CLI `assetpipe create --brief`로 원본 1장과 기준 1장을 넣어 실행했다. seed 42, 30 steps, 약 13분 걸렸다.
결과와 원본은 `workspace/`에만 있고 git에는 넣지 않았다.

| 항목 | 값 |
| --- | --- |
| 원본(order 0) | 1216×1304, sha256 `f54a6fdc6127…` |
| 기준(order 1) | 갑옷 초상, sha256 `83e118470dcc…` |
| 출력 | 992×1056 RGB, sha256 `ab70e0b180a2b9ba816ea5094b510a286a39d50ba0efc576ed6172cdd5f15cff` |
| 상태 | `CANDIDATE_READY_REVIEW_REQUIRED`, basic QA PASS |

지시는 "교복을 image 2의 갈색 가죽 갑옷과 강철 견갑으로 바꾸고 나머지는 유지"였다. 얼굴, 머리, 구도, 흰 배경은
유지됐고 교복은 리벳 박힌 갈색 가죽 갑옷으로 바뀌었다. 강철 견갑은 가죽으로 나왔다. 출력은 1MP로 줄어 원본보다
작다. 사람 검토 전 후보다.

## 투명 입력과 편집 프롬프트 (2026-12-16)

`TextEncodeMOSSImageEdit`는 VAE로 인코딩할 때 RGB만 쓰고 알파를 버린다(ComfyUI `nodes_moss_image.py`).
투명 PNG를 그대로 올리면 투명 픽셀 밑의 색, 보통 검정이 배경으로 들어간다. 러너는 투명 픽셀이 있는 입력과
참조(RGBA·LA, 팔레트 tRNS)를 순백에 합성한 RGB 사본으로 올린다. 사본은 run 폴더 `_comfy_upload/`에 남는다.
원본 해시는 그대로 기록하고, 사본 해시를 `input_image_flattened_sha256`과 참조 행의 `flattened_sha256`으로
따로 남긴다. 흰색은 파이프라인의 선택이고 공식 권장값은 없다.

`moss-image-edit` 프로필의 `REFERENCE_IMAGE` 편집은 브리프 지시문만 보낸다. T2I용 구도·배경 문단과
`Subject:` 접두어는 붙이지 않는다. 공식 템플릿 문형은 `Change only the X to Y. Keep the character, face, hair,
pose, background and composition unchanged.`이다.

## 표정만 바꾸는 편집 (2026-12-16 실행 13건)

인물 3명으로 표정만 바꾸게 한 13건을 원본과 비교했다. 구도와 머리 모양은 유지됐지만 인상이 달라진 결과가 많았고,
8건에서는 옷, 머리, 피부 색까지 바뀌었다. 같은 얼굴이 꼭 필요한 표정 세트에는 권하지 않는다. 쓴다면 결과마다
원본과 나란히 확인한다.

## 남은 확인

- 편집 LoRA(chinoll/Moss-Image-Edit)는 가중치 라이선스가 적혀 있지 않습니다. 상업 이용 전 원 저작자
  확인이 필요합니다. 베이스 재배포본(Comfy-Org/MOSS-Image)은 apache-2.0으로 표시됩니다.
- LoRA는 1장 편집으로 공개됐습니다. 여러 장일 때의 품질과 역할 해석은 실제 생성으로 확인해야 합니다.
- 결과는 후보이며 사람 검토가 필요합니다. 알파 출력은 없습니다.
