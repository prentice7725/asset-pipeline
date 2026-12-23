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
FOCUS = (r'\bfocus (?:is |stays )?(?:on|at)\b|focal|\b(?:most|finest|sharpest) detail|detail (?:only|concentrated|is concentrated)|simplif\w*|\bloose(?:ly)? (?:brush|wash|paint|sketch|suggest|indicat|background)\w*|\bsparse\w*'
         r'|minimal\w*|uncluttered|negative space|(?:plain|white|empty|blank|solid|transparent)(?: \w+)? (?:background|backdrop)'
         r'|초점|디테일을 (?:모|집중)|단순|여백|생략|흰 배경|단색 배경|투명 배경')
GLOSS = (r'rim[- ]?li(?:ght|t)\w*', r'\b3d[- ]render\w*', r'cinematic', r'vibrant', r'gloss\w*', r'\bshiny\b', r'octane', r'unreal engine',
         r'(?:hyper|ultra|highly|insanely|intricately)[- ]?detail\w*', r'\b[48]k\b', r'masterpiece', r'best quality', r'artstation',
         r'volumetric', r'\bbokeh\b', r'\bsaturated', r'림 ?라이트', r'시네마틱', r'광택', r'초고화질', r'초정밀')
FIELDS = ('subject', 'pose', 'composition', 'environment', 'lighting', 'mood')

MISSING = (('STYLE_MEDIUM_MISSING', MEDIUM, 'No medium is named; add one, e.g. gouache on paper, inked line art with flat color.'),
           ('SHADING_METHOD_MISSING', SHADING, 'No shading method is named; say how light is painted, e.g. two hard-edged shadow tones.'),
           ('DETAIL_FOCUS_MISSING', FOCUS, 'Nothing says where detail gathers and where it is left out; name the focus and what stays simple.'))


def style_notes(brief, workflow, spec, *, style_covered=False, instructed_exclusions=()):
    """Return advisory notes for one nonpixel image brief, or an empty list.

    ``style_covered`` means a style catalog entry, contract or reference image already sets the style;
    the missing-direction notes are skipped then. Edits are skipped: their prompt describes only the change.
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
    terms = list(dict.fromkeys(m.group(0).lower() for pattern in GLOSS for m in re.finditer(pattern, text, re.IGNORECASE)))
    if terms:
        notes.append({'code': 'GLOSS_TERMS', 'terms': terms,
                      'message': 'These words pull toward a glossy default look, also when negated; keep them only if intended.'})
    if instructed_exclusions and workflow.get('model_profile') == 'krea2':
        notes.append({'code': 'EXCLUSIONS_IN_PROMPT_TEXT', 'terms': list(instructed_exclusions),
                      'message': 'Krea2 Turbo runs at CFG 1 without a negative prompt, so these exclusions are only text and are '
                                 'often ignored; describe what should be there instead and check the result.'})
    return notes
