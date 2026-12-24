# 화풍 지시 쓰는 법

넌픽셀 이미지가 AI 티가 나는 가장 흔한 이유는 화풍 지시가 비어 있는 것입니다. 빈자리는 모델의 기본 취향인
광택, 림라이트, 예쁜 평균 얼굴, 고른 디테일이 채웁니다. 프롬프트에 아래 여섯 가지를 적습니다.

| 항목 | 약한 지시 | 구체적인 지시 |
| --- | --- | --- |
| 매체 | "beautiful illustration" | "opaque gouache on rough paper" |
| 선 | "clean outline" | "uneven dark brown ink line, thicker on the shadow side" |
| 명암 | "soft lighting" | "two flat shadow tones with hard edges, no gradients" |
| 디테일 | "highly detailed" | "detail concentrated on the face and hands; clothes and background simplified" |
| 색 | "vibrant colors" | "ochre, slate blue, off-white, one dull red accent" |
| 얼굴 | "beautiful woman" | "long face, high cheekbones, narrow eyes, small uneven mouth" |

- 있어야 할 것을 적습니다. Krea2 Turbo는 CFG 1이라 네거티브 프롬프트가 작동하지 않고, 문장 속의 "no glossy"도 자주 무시됩니다.
- 광택을 부르는 말(`rim light`, `3D render`, `cinematic`, `vibrant`, `glossy`, `masterpiece`)은 의도했을 때만 씁니다.
- 프로젝트 정본과 스타일 계약이 이 문서보다 우선합니다. 정본에 없는 얼굴이나 옷을 지어내지 않습니다.
- 말로 화풍이 잡히지 않으면 [기준 그림](../factory/STYLE_REFERENCE.md)을 씁니다.

## 배경

배경은 물건을 나열하면 정면 대칭 구도, 사방이 밝은 빛, 빈틈을 채운 화분과 간판으로 나오기 쉽습니다. 위의 여섯 가지에 더해 장면을 이렇게 적습니다.

| 항목 | 약한 지시 | 구체적인 지시 |
| --- | --- | --- |
| 빛 | "morning light" | "one light source: hard sun through one tall window on the left, falling as a single slanted patch across the floor" |
| 시점 | "wide view" | "seen from standing eye height beside the last bench, looking diagonally toward the counter" |
| 거리 | "benches, plants, a clock" | "near: a dark bench back cropped by the left edge; middle: clear floorboards; far: the counter" |
| 때 | "daytime" | "nine in the morning, just before opening" |
| 물건 | 있을 법한 것을 모두 | 장소를 알려 주는 것 몇 개와 사람이 다녀간 흔적 하나("a folded newspaper left on the bench") |

- 캐릭터가 설 자리가 필요하면 "a clear patch of floor in the middle"처럼 적습니다. 결과는 캐릭터와 대사창을 얹어서 확인합니다.
- 간판은 적게 넣고 "any sign is a plain colour shape"라고 적습니다. 빈 간판이 많으면 그것도 어색합니다.
- 비나 눈은 어디에 내리는지 적습니다("rain outside the window"). 실내에 비가 내린 예가 있습니다.
- Brief의 `asset_type`을 `background`로 적습니다(MCP는 `asset_build_brief`의 `asset_type` 인자). 적지 않으면 `character`가 되어 배경 안내가 나오지 않습니다.

2026-12-23에 `krea2_base`로 장소 2곳을 조건마다 4장씩 그려 비교했습니다. 조건을 모르는 에이전트 1명이 매긴 AI 티(0~10, 낮을수록 좋음)는
물건 나열 8.5, 화풍 문장을 더하면 4.5, 장면까지 다시 쓰면 저녁 3.8, 아침 2.8이었습니다. 화풍 문장의 효과가 가장 컸고, 장면 항목은 한꺼번에
바꿔 각각의 효과는 모릅니다. 사람이 평가한 값이 아니며, 좋은 그림에도 이유 없는 판이나 빛 조각 같은 오류가 남아 골라서 손봐야 합니다.

## style_notes

`asset_route` 응답과 실행 기록의 `compiled_prompt.json`에 `style_notes`가 나옵니다. 막지 않고, 프롬프트를 바꾸지 않으며,
결과 그림을 평가하지도 않습니다. 낱말만 찾으므로 틀릴 수 있습니다.

| 코드 | 뜻 |
| --- | --- |
| `STYLE_MEDIUM_MISSING` | 매체가 없음 |
| `SHADING_METHOD_MISSING` | 명암을 칠하는 방식이 없음 |
| `DETAIL_FOCUS_MISSING` | 디테일을 모을 곳과 비울 곳이 없음 |
| `LIGHT_SOURCE_MISSING` | 배경에 주된 빛과 방향이 없음 |
| `CAMERA_MISSING` | 배경에 시점이 없음 |
| `FOREGROUND_MISSING` | 배경에 가까이 놓인 것이 없음 (평평한 배경판이면 그대로 둠) |
| `GLOSS_TERMS` | 광택을 부르는 말이 있음 (`terms`) |
| `EXCLUSIONS_IN_PROMPT_TEXT` | Krea2 프롬프트에 금지 목록이 문장으로만 들어감 (`terms`) |

`style_id`, 스타일 계약, 기준 그림이 화풍을 정하면 앞의 세 코드는 나오지 않습니다. 배경 코드 셋은 `asset_type`이 `background`, `environment`, `location`, `scene`일 때만 나오고, 스타일 계약이 있으면 나오지 않습니다. 편집 workflow에는 안내가 없습니다.
