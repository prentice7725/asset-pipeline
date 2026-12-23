# 기준 그림으로 화풍 맞추기 (Krea-2 Style Reference)

그림 1~2장의 화풍으로 새 그림을 만듭니다. 무엇을 그릴지는 프롬프트가, 어떻게 그릴지는 기준 그림이 정합니다.
workflow는 `krea2_style_reference`이고 `EXPERIMENTAL`, `explicit_only`입니다. 로컬 ComfyUI에서 돌며 요금은 없습니다.

```powershell
assetpipe create --type nonpixel-image --workflow krea2_style_reference --allow-experimental --reference refs/style.png --prompt "Bust portrait of a stout old innkeeper, plain white background." --output workspace/innkeeper
```

Brief에서는 기준 그림을 `source`에 넣습니다. 두 번째 그림은 `references`에 적습니다.

```json
{
  "source": {"type": "REFERENCE_IMAGE", "paths": ["refs/style.png"], "references": ["refs/style2.png"]},
  "workflow_preferences": {"id": "krea2_style_reference", "allow_experimental": true}
}
```

- 이 workflow에서는 `paths`의 그림도 편집 원본이 아닙니다. 인물을 유지하는 편집은 [IDENTITY_VARIANT](IDENTITY_VARIANT.md)나
  [MULTI_REFERENCE_EDIT](MULTI_REFERENCE_EDIT.md)를 씁니다. `asset_route`는 `reference_role: STYLE`로 알려 줍니다.
- 크기와 투명 납품은 `krea2_base`와 같습니다. `resolution`과 `transparency`를 그대로 쓸 수 있습니다.
- 실행 기록의 `generation.reference_inputs`에 기준 그림마다 순서, 역할(`style`), 경로, SHA-256이 남습니다.
- 권리가 있는 그림만 기준으로 씁니다. 프로젝트의 채택된 그림을 쓰면 세트의 화풍을 맞추기 쉽습니다.

## 프로젝트에 등록해 두기

기준 그림을 프로젝트에 한 번 등록하면, 그 `project_id`로 글만 보낸 넌픽셀 요청이 모두 그 화풍으로 나옵니다. MCP 요청에도 적용됩니다.

```powershell
assetpipe style-reference set workspace/game/runs/hero/portrait.png --project game
assetpipe create --type nonpixel-image --project game --prompt "A stout old innkeeper, plain white background."
assetpipe style-reference list
assetpipe style-reference clear --project game
```

1. 기존 t2i로 후보를 그리고 사람이 한 장을 고릅니다.
2. 그 그림을 등록합니다. 결과물을 다음 기준으로 넘기지 말고 처음 고른 그림을 계속 씁니다.
3. 인물 그림은 `--asset-type character`로 등록합니다. 종류를 정하지 않으면 배경 요청에도 쓰입니다. Brief의 `asset_type`과 같아야 하고, 전체 등록보다 먼저 적용됩니다.
4. 배경은 기준 그림 없이 `krea2_base`와 [배경 화풍 지시](../style/STYLE_DIRECTION_GUIDE.md#배경)로 먼저 그려 보기를 권합니다.

등록은 사람이 고르는 일입니다. 에이전트는 사용자가 지정한 그림만 등록합니다.

- 등록은 `workspace/style_references.jsonl`에 경로와 SHA-256으로 쌓이고 마지막 줄이 유효합니다. 그림을 복사하지 않으므로 파일을 옮기거나 지우지 않습니다.
- 파일이 바뀌면 `STYLE_REFERENCE_CHANGED`, 없으면 `REFERENCE_MISSING`으로 막힙니다. 다른 화풍으로 대신 그리지 않습니다.
- Brief가 workflow, `model_profile`, `style_id`, `art_style`을 직접 고르거나 프로젝트에 Visual SOT가 있으면 그쪽을 따릅니다.
  등록 없이 그리려면 `krea2_base`처럼 workflow를 지정합니다. Brief에 직접 넣은 그림도 등록보다 우선합니다.
- `asset_route` 응답과 run manifest의 `project_style_reference`에 적용 여부(`APPLIED`/`NOT_APPLIED`), 이유, 그림의 해시가 남습니다.
- 이 workflow는 네거티브 프롬프트를 지원하지 않아 `forbidden_elements`가 있는 요청은 막힙니다. 다른 workflow로 바꾸지 않습니다.

## 확인한 것과 한계

2026-12-22~23에 로컬에서 10장을 만들어 눈으로 확인했습니다. 시드는 101 하나뿐이고, 1장에 약 70~110초 걸렸습니다(RTX 5060 Laptop 8GB).

- 기준 그림 1장: 서로 다른 화풍 3종에서 선과 칠이 따라왔고 기준 인물의 얼굴과 옷은 옮겨 오지 않았습니다.
- 기준 그림 2장: 두 그림이 같은 흰 제복이었을 때 프롬프트의 "dark green work jacket"이 무시되고 흰 제복이 나왔습니다.
  두 장을 쓸 때는 화풍만 같고 옷과 색이 다른 그림을 고르고, 먼저 1장으로 해 보기를 권합니다.
- 인물 초상화를 기준으로 배경과 소품을 그렸더니 색감은 비슷했지만 굵은 윤곽선은 따라오지 않고 사실적인 칠에 가까웠습니다.
- 배경 그림 1장을 기준으로 배경 4장을 그렸더니(시드 101, 202) 실내 2장에 비가 내리고 가구가 깨졌습니다. 같은 장면을 `krea2_base`에 화풍 문장으로
  그린 쪽이 나았습니다. 기준 그림을 1장만 시험했으므로 다른 그림에서는 다를 수 있습니다.
- 같은 기준이라도 선의 거칠기는 결과마다 다릅니다. 여러 장을 그려 고르는 과정은 그대로 필요합니다.
- 세부 지시가 빗나갈 수 있습니다. "curly red hair"가 회색 머리와 빨간 장식으로 나온 예가 있습니다.
- 색이 기준 그림 쪽으로 옅어질 수 있습니다. 결과의 옷과 머리 색을 프롬프트와 비교합니다.

## 필요한 파일

`models/loras/krea2_style_reference.safetensors` (457,111,760바이트,
SHA-256 `f50df5a9e62e4be8aa926a63dd5bb1a64770c4004f763c1208007ae13daa82b8`,
[Comfy-Org/Krea-2](https://huggingface.co/Comfy-Org/Krea-2)). 나머지는 `krea2_base`와 같은 파일입니다.
Krea 2 Community License가 적용됩니다. 상업적 사용은 라이선스의 매출 한도 아래에서만 허용됩니다.

## 공식 템플릿과 다른 점

- INT8 모델(13.49GB) 대신 `krea2_base`가 쓰는 fp8 모델을 씁니다.
- 기준 그림을 먼저 Lanczos로 1.0MP에 맞춥니다. 공식 인코딩 노드는 작은 그림을 픽셀 반복으로 키우고, 모델은
  그때 생긴 계단 모양 윤곽까지 화풍으로 따라 합니다. 512px 기준 그림에서 실제로 나타났습니다.
- 프롬프트 확장기(템플릿 기본값 꺼짐)와 세 번째 그림 입력은 뺐습니다. LoRA는 1~2장으로 학습됐습니다.
