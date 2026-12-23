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

## style_notes

`asset_route` 응답과 실행 기록의 `compiled_prompt.json`에 `style_notes`가 나옵니다. 막지 않고, 프롬프트를 바꾸지 않으며,
결과 그림을 평가하지도 않습니다. 낱말만 찾으므로 틀릴 수 있습니다.

| 코드 | 뜻 |
| --- | --- |
| `STYLE_MEDIUM_MISSING` | 매체가 없음 |
| `SHADING_METHOD_MISSING` | 명암을 칠하는 방식이 없음 |
| `DETAIL_FOCUS_MISSING` | 디테일을 모을 곳과 비울 곳이 없음 |
| `GLOSS_TERMS` | 광택을 부르는 말이 있음 (`terms`) |
| `EXCLUSIONS_IN_PROMPT_TEXT` | Krea2 프롬프트에 금지 목록이 문장으로만 들어감 (`terms`) |

`style_id`, 스타일 계약, 기준 그림이 화풍을 정하면 앞의 세 코드는 나오지 않습니다. 편집 workflow에는 안내가 없습니다.
