# 그림에서 3D 모델 만들기

`MODEL_3D` 출력 유형은 같은 대상을 여러 방향에서 그린 그림으로 게임용 가벼운 GLB 후보를 만듭니다.
ComfyUI가 큰 원본 모델을 만들고, Blender가 삼각형을 줄여 텍스처를 다시 굽고, 검사와 검수표까지 남깁니다.
뼈대, 관절, 부위 나누기, 동작은 만들지 않습니다.

workflow는 `model_3d_pixal3d` 하나입니다. `EXPERIMENTAL`이라 자동으로 선택되지 않으며 workflow id와
experimental 허용을 명시해야 합니다.

```powershell
assetpipe create --type model-3d --project game-a --asset-id poppy --reference front.png --view-left left.png --view-back back.png --workflow model_3d_pixal3d --allow-experimental --seed 42 --prompt "poppy, the hero"
```

`--prompt`는 기록용 이름입니다. 이 workflow는 글을 받지 않으므로 모델에 보내지 않습니다.

## 입력 그림

| 방향 | CLI | Brief | 필수 |
| --- | --- | --- | --- |
| 앞 | `--reference` | `source.paths[0]` | 예 |
| 왼쪽 | `--view-left` | `source.references` + `model_3d.reference_views`의 `left` | 아니요 |
| 뒤 | `--view-back` | 같은 방식의 `back` | 아니요 |
| 오른쪽 | `--view-right` | 같은 방식의 `right` | 아니요 |

- **왼쪽은 캐릭터 자신의 왼쪽**입니다. 왼쪽 그림에서는 캐릭터가 화면의 왼쪽을 봅니다.
- 한 장에 한 방향만, 같은 자세와 같은 크기로, 단색 배경에 온몸이 들어가게 그립니다.
- `source.references`의 순서와 `reference_views`의 순서가 같아야 합니다.

MCP에서는 `asset_build_brief`에 `requested_output_type: MODEL_3D`, `reference_image`(앞),
`workflow_id`와 `model_3d` 객체(`left_image`, `back_image`, `right_image`와 아래 설정)를 넘깁니다.

## Brief `model_3d` 설정

| 필드 | 기본값 | 설명 |
| --- | --- | --- |
| `target_triangles` | 10000 | 500–100000. CLI `--triangles` |
| `texture_size` | 1024 | 256, 512, 1024, 2048. CLI `--texture-size` |
| `max_silhouette_difference_percent` | 2.0 | 원본과 윤곽이 달라도 되는 한도(0 초과 10 이하) |
| `texture_focus` | 없음 | `box`: 앞모습에서 텍스처를 더 줄 영역 `[왼쪽, 위, 오른쪽, 아래]`(모델 크기 대비 0–1), `density`: 1–4배(기본 2) |
| `view_projection` | true | 입력 그림을 텍스처에 옮겨 칠합니다. 끄려면 `false`, CLI `--no-view-projection` |

얼굴처럼 작지만 자세한 곳이 흐리면 `texture_focus`를 쓰세요. 삼각형 수는 그대로이고 텍스처 자리만 더 차지합니다.

## 하는 일

1. **생성**: Pixal3D가 원본 GLB를 만듭니다. ComfyUI 대기열이 비어 있을 때만 올라와 있던 모델을 내립니다.
   다른 작업이 있으면 내리지 않고 그 사실을 기록합니다. 끝난 뒤에도 같은 규칙으로 내려 Blender가 쓸 메모리를 비웁니다.
2. **줄이기**: 정점 병합(표면에 매달린 낱장 삼각형은 지우고 개수를 기록) → 고르게 축소 → 새 UV → 부드럽게 한 원본의 법선 옮기기(얇은 부분에서 뒤집힌 법선은 되돌리고 개수를 기록) → 원본 색 굽기 → GLB.
   얼굴 쪽만 덜 줄이거나 줄이기 전에 표면을 부드럽게 하면 윤곽이 더 틀어져서 하지 않습니다(2026-12-22 시험).
3. **입력 그림 칠하기**(`view_projection`): 원본을 만들 때와 같은 카메라로 각 그림을 모델에 비춰, 그 방향에서 잘 보이는 텍셀을 그림 색으로 바꿉니다.
   그림과 모델은 몇 픽셀씩 어긋나므로 부분마다 조금씩 옮겨 맞춥니다. 어느 그림에도 안 보이는 곳은 생성된 텍스처를 그림의 색감에 맞춰 둡니다.
   그림과 모델의 윤곽이 85% 넘게 겹치지 않으면 그 그림은 쓰지 않고 `WARNING`을 남깁니다. 칠하기 전 모델은 `<asset_id>_baked.glb`입니다.
4. **검사**: 아래 표의 값을 납품 GLB와 렌더에서 잽니다.
5. **검수표**: 원본, 칠하기 전, 납품 모델을 앞, 왼쪽, 뒤, 오른쪽, 비스듬한 위에서 렌더해 `review_sheet.png` 한 장에 놓습니다.

| 검사 | 통과 조건 |
| --- | --- |
| `triangles` | 목표의 101% 이하 |
| `texture_count` | 1장 |
| `texture_size` | 설정한 크기와 같음 |
| `textures_embedded` | GLB 안에 들어 있음 |
| `front_is_plus_z` | 앞 그림과 가장 닮은 면이 +Z |
| `open_edges` | 0 |
| `silhouette_difference_percent` | 다섯 방향 평균이 한도 이하 |

`color_spill_percent`는 다른 부분의 색이 번진 면적의 비율이며 칠하기 전 모델로 잽니다. 0.03%를 넘으면 `WARNING`과 방향을 검수표에 적을 뿐, 실행을 실패시키지 않습니다.

위 표의 검사가 하나라도 실패하면 실행은 `FAILED`이고 후보가 되지 않습니다. GLB, 검사 기록, 검수표는 원인을 볼 수 있게 남깁니다.
통과해도 자동으로 승인되지 않습니다. 검수표를 보고 사람이 채택하거나 거절합니다.

```powershell
assetpipe adopt <실행 폴더>/020_model/<asset_id>.glb --reason "검수표 확인"
```

## 결과

| 역할 | 파일 | 용도 |
| --- | --- | --- |
| `MODEL_GLB` | `020_model/<asset_id>.glb` | 후보. 채택 대상 |
| `PREVIEW` | `020_model/review_sheet.png` | 검수표 |
| `REPORT` | `020_model/model_qa.json` | 검사 기록 |
| `MODEL_BAKED` | `020_model/<asset_id>_baked.glb` | 그림을 칠하기 전 모델. 비교용 |
| `MODEL_SOURCE` | `010_generation/` 안의 원본 GLB | 진단용. 게임에 넣지 않음 |

`020_model/model_receipt.json`에 입력 그림, workflow, 설정, 결과의 SHA-256이 있습니다.
GLB의 정면은 +Z, 위는 +Y입니다. 텍스처는 WebP라서 `EXT_texture_webp`를 읽는 엔진이 필요합니다(Babylon.js, three.js는 지원).

## 한계

- `color_spill_percent`는 렌더로 추정한 값입니다. 다섯 방향에서 보이지 않는 곳, 작은 얼룩, 비슷한 색의 번짐은 놓칠 수 있으니
  검수표도 확인하세요. 기준은 캐릭터 하나(2026-12-30, poppy)로 정했습니다.
- 입력 그림에 그려진 명암과 윤곽선도 텍스처에 옮겨집니다. 게임 조명으로만 명암을 낼 모델이면 `view_projection`을 끄세요.
- 생성된 텍스처와 색이 크게 다른 곳은 다른 부분으로 보고 칠하지 않습니다. 모델에 아예 없는 짙은 무늬는 살아나지 않습니다.
- 그림을 주지 않은 방향은 선명해지지 않고 색감만 맞춰집니다. 칠하기는 캐릭터 하나(2026-12-30, poppy)로만 확인했습니다.
- 삼각형이 1,500개 정도로 적으면 천이 겹친 곳에 얼룩이 생기기 쉽습니다.
- 몸과 소품이 한 덩어리로 나옵니다.

## 시간과 메모리

RTX 8GB, RAM 32GB PC에서 그림 세 장으로 잰 값입니다(2026-12-30). 생성은 ComfyUI에서 95초 안팎, 줄이기는 약 16초이고,
칠하기·렌더·검사가 20초쯤 더 걸립니다. 생성 시간의 절반 이상은 샘플러 네 개입니다. 게임처럼 GPU를 쓰는 프로그램이
켜져 있으면 전체가 4분까지 늘었습니다. 줄이기 단계는 원본의 기본 색만 읽으므로 노멀·AO는 굽지 않습니다.

2026-12-22 측정에서 VRAM은 최대 7.4GB를 썼습니다. 시작할 때 커밋 여유가 10.7GB였는데 0.12GB까지 줄었으므로, 다른 큰 프로그램을 끄고 실행하세요.

## 준비물

- **ComfyUI 0.49 이상**과 템플릿 `3d_pixal3d_multi_views`가 쓰는 모델 파일. 목록은
  [workflow registry](../config/workflow_registry.yaml)의 `model_3d_pixal3d`에 있습니다. 자동으로 내려받지 않습니다.
- **Blender 5.x**. 환경 변수 `ASSETPIPE_BLENDER`, `config/pipeline.yaml`의 `blender.executable`, `PATH` 순으로 찾습니다.
  앞의 두 값이 없는 파일을 가리키면 다른 Blender로 넘어가지 않고 멈춥니다. Blender는 생성 전에 확인합니다.
- 라이선스: Pixal3D와 TRELLIS.2는 MIT입니다. DINOv3 인코더는 Meta 자체 라이선스이며 상업 사용은 되고 군사 용도 등은 안 됩니다.
