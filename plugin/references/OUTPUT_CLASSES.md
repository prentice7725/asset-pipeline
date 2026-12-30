# Output classes

| Class | Contract |
| --- | --- |
| PIXEL_STATIC | Candidate generation, safe refinement, Pixel Gate (reported), transparent copy; optional Aseprite export. |
| NONPIXEL_IMAGE | Registered provider generation (ComfyUI workflow, or explicitly requested Codex/Grok CLI) → shared basic image QA → visual-review candidate. |

The MCP builder accepts an output type or uses a prepared brief's type. If neither
is supplied it returns BLOCKED instead of guessing. Derive the type from the user's
stated intent when clear; ask if choosing it would change the requested asset.
# SFX 출력 확장

`SFX`는 텍스트 기반 게임 효과음 후보를 생성한다.
`audio.duration_seconds`는 1–30초이며 생략하면 5초다.
`asset_build_brief`에서도 `duration_seconds`를 전달할 수 있다.
등록된 ACTIVE workflow는 `audio_stable_audio_3_medium`이다.
프롬프트는 영어 1–2문장으로 음원(재질), 동작(어택·감쇠), 녹음(마이크 거리·공간)을 쓴다. "no music,
no voice" 같은 부정어는 오히려 그 소리를 부르므로 쓰지 않는다(파이프라인이 빼고 기록한다). 파이프라인이
`TrackType: SFX`와 `Length: N seconds`를 붙인다. 길이는 소리에 맞춘다: 충격·클릭 1–3초, 이동 3–6초, 환경음 6–15초.
기본 오디오 QA를 통과해도 청취 검토가 필수이며 자동 승인하지 않는다.
원본 FLAC과 PCM WAV를 프로젝트별 실행 폴더에 보존한다.

# SFX 합성 경로 (rfxgen)

`sfx_rfxgen`은 사람이 만든 rfxgen `.rfx`를 WAV로 렌더링하는 EXPERIMENTAL·explicit_only 경로다.
prepared brief에 `synth: {engine: rfxgen, params_path, params_sha256}`와 `workflow_id: sfx_rfxgen`을
명시해야 하며, 프롬프트만으로는 선택되지 않는다. 길이는 `.rfx`가 정하므로 `duration_seconds`와
함께 쓰지 않는다. 실제 rfxgen 실행은 아직 검증하지 않았다. 청취 검토는 텍스트 SFX와 같다.

# BGM 출력 확장

`BGM`은 게임 배경음악 후보다. `bgm.duration_seconds`는 10–300초(기본 60),
기본은 연주곡(`instrumental: true`, 빈 `lyrics`)이고 루프(`loop: true`)다.
workflow는 `audio_ace_music_flash_bgm`(ACE Music V1 Flash, 연주곡에 권장)과 `audio_yue2_bgm`(YuE2)이며
둘 다 EXPERIMENTAL이라 `workflow_id`와 experimental 허용을 명시해야 한다.
프롬프트에는 들리는 것(장르, 선율 악기, 반주, 분위기, 템포)을 영어로 쓴다. YuE2 연주곡은 악보를 계획한 뒤
Vocal 선율을 악기 성부로 옮겨 렌더한다. 보컬 유무·분위기·루프 이음매는 청취 검토 항목이며 자동 승인하지 않는다.
끝과 처음이 이어지지 않는다는 경고가 나오면 다시 생성하지 말고 그 `run_id`로 `asset_reprocess`를 불러 같은 곡에서 반복 구간을 자른다.

# MODEL_3D 출력 확장

`MODEL_3D`는 같은 대상을 여러 방향에서 그린 그림으로 만드는 게임용 GLB 후보다. 동작은 만들지 않는다. 뼈대는 끝난 사람형 모델에 `asset_reprocess`의 `rig_model`로 따로 붙인다(실험용).
workflow는 `model_3d_pixal3d`이며 EXPERIMENTAL이라 `workflow_id`와 experimental 허용을 명시해야 한다.
`asset_build_brief`에 `reference_image`(앞, 필수)와 `model_3d`(`left_image`, `back_image`, `right_image`는 선택)를 넘긴다.
왼쪽은 캐릭터 자신의 왼쪽이다. `target_triangles`(기본 10000)와 `texture_size`(기본 1024)도 `model_3d`에 넣는다.
입력 그림은 텍스처에 옮겨 칠한다. 그림의 명암이 텍스처에 남으면 안 될 때만 `view_projection: false`를 넣는다.
역할은 `MODEL_GLB`(후보), `PREVIEW`(원본과 비교하는 검수표), `REPORT`(검사 기록), `MODEL_BAKED`(칠하기 전, 비교용), `MODEL_SOURCE`(원본, 진단용)다.
삼각형, 텍스처, 방향, 열린 모서리, 윤곽 검사가 하나라도 실패하면 실행은 FAILED다. 통과해도 자동 승인하지 않는다.
검수표를 사용자에게 보여 주고 채택은 사용자가 한다. Blender가 없으면 생성 전에 멈춘다.

# NONPIXEL_ANIMATION 출력 확장

`NONPIXEL_ANIMATION`은 비픽셀 캐릭터 그림 한 장으로 만드는 동작 시트 후보다. 한 번 실행에 동작 하나다.
workflow는 `nonpixel_motion_h3`이며 EXPERIMENTAL이라 `workflow_id`와 experimental 허용을 명시해야 한다. 로컬 ComfyUI로
영상을 한 번 만들며 몇 분 걸린다. ComfyUI가 꺼져 있으면 사용자에게 알린다.
`asset_build_brief`에 `reference_image`(온몸이 나온 캐릭터, 투명하거나 단색 배경)와 `motion`을 넘긴다.
`motion.action`은 `idle`, `walk`, `run`, `attack`, `hit`, `downed`다. 셀은 기본 192px, 피벗 `[96, 164]`이며 `cell_size`,
`pivot`, `subject_height`, `frame_count`, `fps`로 프로젝트 규격에 맞춘다. 같은 캐릭터의 동작에는 같은 그림과
`subject_height`를 쓴다. `note`에는 움직임 한 가지를 영어로 쓴다.
`asset_route`의 `motion_reference.enclosed_background`를 생성 전에 본다. 배경이면 `seed_xy`를 `motion.holes`에 넣는다.
역할은 `SHEET`(채택할 파일), `FRAME`, `GODOT`, `PHASER`, `TIMING`, `REPORT`, `PREVIEW`(검수표, GIF, 번호가 붙은 접촉 시트)다.
`technical_qa`가 `NEEDS_REVIEW`면 `REPORT`의 `findings`를 사용자에게 그대로 알린다. 프레임, 셀, 키만 바꿀 때는
`motion.source_video`(이전 실행의 영상)와 `motion.frames`로 다시 자르고 새로 생성하지 않는다.
얼굴·손·장비 변형은 검사하지 않으므로 검수표를 보여 주고, 채택은 사용자가 한다.
