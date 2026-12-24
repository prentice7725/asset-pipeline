"""Report gaps in the art direction that image models fill with their own glossy default look.

The notes are advice for whoever writes the brief. They never block a run, change the prompt or
judge an image: word matching cannot tell whether a result looks AI-generated.
"""
import re

MEDIUM = (r'gouache|water-?colou?r|\boil paint\w*|\boils?\b|acrylic|tempera|\bink(?:ed|wash)?\b|pencil|pastel|charcoal|crayon|marker'
          r'|wood-?(?:block|cut)|lino-?cut|screen-?print|risograph|engraving|etching|lithograph|fresco'
          r'|cel[- ]?(?:shad\w*|paint\w*|anim\w*|look)|flat colou?rs?|vector|pixel art|photo\w*|clay\w*|paper-?cut|felt|diorama|miniature'
          r'|\b3d\b|digital paint\w*|line ?art'
          r'|수채|과슈|유화|아크릴|잉크|먹선|수묵|연필|색연필|파스텔|목탄|마커|목판|판화|셀 ?(?:화|채색|셰이딩)|플랫|벡터|픽셀|사진|점토|미니어처|선화')
SHADING = (r'\bshad(?:e|es|ed|ing|ow|ows|owed)\b|cel[- ]?shad\w*|flat (?:colou?rs?|tones?|fills?)|hatch\w*|gradient|wash(?:es)?\b|chiaroscuro'
           r'|tonal|\b(?:shadow|flat|hard-edged|two|three|mid|light|dark)[- ]?tones?\b|명암|음영|그림자|셰이딩|해칭|그러데이션|단색')
FOCUS = (r'\bfocus (?:is |stays )?(?:on|at)\b|focal|\b(?:most|finest|sharpest) detail|\bfocus of (?:the )?detail|\bdetails? (?:(?:is|are) )?(?:only|gather\w*|concentrat\w*)|simplif\w*|\bloose(?:ly)? (?:brush|wash|paint|sketch|suggest|indicat|background)\w*|\bsparse\w*'
         r'|minimal\w*|uncluttered|negative space|(?:plain|white|empty|blank|solid|transparent)(?: \w+)? (?:background|backdrop)'
         r'|\b(?:concentrat|focus|gather|reserv)(?:e|es|ing)? (?:the )?(?:[\w-]+ )?(?:detail|brushwork)\b'
         # "stays simple", "keep the roofs simple", but not "the left plain wall" or "keep the simple hat".
         r'|\b(?:(?:stays?|kept|left|remains?)|(?:keep|leave)(?: [\w-]+){1,5}) (?:simple|plain)(?=\s*(?:[.,;:]|$|and\b|with\b))'
         r'|초점|(?:디테일|세부|묘사)[^.;]{0,30}(?:모으|모아|모이|모인|집중)|단순|여백|생략|흰 배경|단색 배경|투명 배경')
GLOSS = (r'rim[- ]?li(?:ght|t)\w*', r'\b3d[- ]render\w*', r'cinematic', r'vibrant', r'gloss\w*', r'\bshiny\b', r'octane', r'unreal engine',
         r'(?:hyper|ultra|highly|insanely|intricately)[- ]?detail\w*', r'\b[48]k\b', r'masterpiece', r'best quality', r'artstation',
         r'volumetric', r'\bbokeh\b', r'\bsaturated', r'림 ?라이트', r'시네마틱', r'광택', r'초고화질', r'초정밀')
FIELDS = ('subject', 'pose', 'composition', 'environment', 'lighting', 'mood')

MISSING = (('STYLE_MEDIUM_MISSING', MEDIUM, 'No medium is named; add one, e.g. gouache on paper, inked line art with flat color.'),
           ('SHADING_METHOD_MISSING', SHADING, 'No shading method is named; say how light is painted, e.g. two hard-edged shadow tones.'),
           ('DETAIL_FOCUS_MISSING', FOCUS, 'Nothing says where detail gathers and where it is left out; name the focus and what stays simple.'))

# A background without these tends to come out evenly lit, head-on and filled with props.
SCENE_TYPES = {'background', 'environment', 'location', 'scene'}
LIGHT = (r'\blight source|\b(?:one|single|sole|main|only) (?:[\w-]+ ){0,2}(?:light|lamp|lantern|candle|sun)\b|\blit (?:[\w-]+ ){0,3}window'
         r'|\b(?:sun|sunlight|daylight|moonlight|lamplight|light|glow)\b[^.,;]{0,40}\b(?:from|through|across|onto|falls?|falling|lying)\b'
         r'|\b(?:back|side)-?lit\b|광원|(?:빛|햇살)이|(?:왼쪽|오른쪽|창문?|문틈)에서 (?:들어오|비치|쏟아지)')
CAMERA = (r'\bcamera\b|\bseen (?:from|straight|diagonally)|\beye[- ](?:level|height)|\b(?:low|high|wide)[- ]angle|\btop-down|bird\W?s[- ]eye'
          r'|\bviewpoint|\bview from|\bside view|\blooking (?:up|down|across|along|into|through|toward\w*)|-point perspective|\bdiagonal\w*'
          r'|시점|눈높이|카메라|앵글|내려다|올려다|투시|비스듬')
NEAR = (r'\bforeground\b|\bnear:|\bcropped by\b|\bclose to the (?:camera|viewer)|\bframed by\b|전경|근경|앞쪽|가까이|가까운')
SCENE_MISSING = (('LIGHT_SOURCE_MISSING', LIGHT, 'No light source is named; name one main light and where it lands.'),
                 ('CAMERA_MISSING', CAMERA, 'No viewpoint is named; say where the camera stands and which way it looks, or the view tends to be head-on.'),
                 ('FOREGROUND_MISSING', NEAR, 'Nothing is placed near the viewer; name what is near, in the middle and far, or leave it if a flat backdrop is intended.'))


def style_notes(brief, workflow, spec, *, style_covered=False, instructed_exclusions=()):
    """Return advisory notes for one nonpixel image brief, or an empty list.

    ``style_covered`` means a style catalog entry, contract or reference image already sets the style;
    the missing-direction notes are skipped then. Backgrounds also get light, camera and foreground notes. Edits are skipped: their prompt describes only the change.
    """
    if brief['output_class'] != 'NONPIXEL_IMAGE':
        return []
    style_reference = workflow.get('reference_role') == 'STYLE'
    if brief['source']['type'] == 'REFERENCE_IMAGE' and not style_reference:
        return []
    text = ' '.join([spec[key] for key in FIELDS if spec.get(key)] + spec.get('appearance', []) + spec.get('style', [])
                    + [row['description'] for row in spec.get('styleSources', [])] + spec.get('constraints', []))
    notes = []
    if not (style_covered or style_reference or spec.get('style_contract_id')):
        notes += [{'code': code, 'message': message} for code, pattern, message in MISSING
                  if not re.search(pattern, text, re.IGNORECASE)]
    if brief['asset_type'] in SCENE_TYPES and not spec.get('style_contract_id'):
        notes += [{'code': code, 'message': message} for code, pattern, message in SCENE_MISSING
                  if not re.search(pattern, text, re.IGNORECASE)]
    terms = list(dict.fromkeys(m.group(0).lower() for pattern in GLOSS for m in re.finditer(pattern, text, re.IGNORECASE)))
    if terms:
        notes.append({'code': 'GLOSS_TERMS', 'terms': terms,
                      'message': 'These words pull toward a glossy default look, also when negated; keep them only if intended.'})
    if instructed_exclusions and workflow.get('model_profile') == 'krea2':
        notes.append({'code': 'EXCLUSIONS_IN_PROMPT_TEXT', 'terms': list(instructed_exclusions),
                      'message': 'Krea2 Turbo runs at CFG 1 without a negative prompt, so these exclusions are only text and are '
                                 'often ignored; describe what should be there instead and check the result.'})
    return notes
