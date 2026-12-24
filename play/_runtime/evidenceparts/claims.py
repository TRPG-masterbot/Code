"""문장 속 주장(상태·시기·출처) 뽑기와, 출처 없는 사건·인식 승격 검사."""
from copy import copy, deepcopy
import hashlib
import re
from copy import deepcopy


SPAN = re.compile(r"(?:지난\s*)?(?:반\s*년|\d+\s*(?:년|개월|달|주|일)|(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(?:년|개월|달|주|일))(?:\s*(?:전부터|전|사이|동안|째))?")
TOPIC = {"water": r"우물(?:물)?|물길|물이|말랐|마르|말라|끊겼|끊긴",
         "missing": r"실종(?:자)?|가족|남편|아내|따님|딸|아들|사라|목격|행방|두\s*(?:사람|분)|그들|그분"}
STATUS = {
    "alive": re.compile(r"살아\s*(?:있|계|돌아)|생존(?:해|했|중)|무사(?:해|합|하오)|목숨.{0,5}붙어|숨을\s*쉬"),
    "dead": re.compile(r"죽(?:었|은|지)|사망(?:했|한|을\s*확인)|숨졌|시신(?:으로)?\s*(?:발견|확인)"),
    "returned": re.compile(r"돌아왔|돌아오셨|귀환했"),
    "search_completed": re.compile(r"(?:수색|가족.{0,4}찾기|의뢰).{0,16}(?:완료|끝났|해결)|찾았|찾아냈|구출했|구출됐"),
}
UNKNOWN = re.compile(r"모르|모릅|알지\s*못|알\s*수\s*없|확인.{0,10}(?:없|않|어렵|못)|단정.{0,10}(?:없|않)|확실.{0,10}(?:없|않)|미확인|미정")
HEARSAY = re.compile(r"소문|추측|전언|(?:라고|다고|다는).{0,8}(?:들었|하더|전해)|확인되지\s*않은")
NEGATION = re.compile(r"아니(?:고|에|다|라|며|었|$)|아닌|사실.{0,6}(?:아니|없)|맞지\s*않|끊기지\s*않|마르지\s*않|죽지\s*않|않았|없었")
QUOTES = re.compile(r'“[^“”]*”|"[^"\n]*"|‘[^‘’]*’|\'[^\'\n]*\'')


def compact(text):
    return re.sub(r"\s+", "", text or "")


def unquoted_text(text):
    """인용된 발언과 현재 화자의 직접 주장을 분리하되 위치는 유지한다."""
    return QUOTES.sub(lambda m: " " * len(m.group()), text)


def clauses(text, aliases=()):
    subjects = r"우물|물길|물이|가족|실종자|남편|아내|따님|딸|아들|두\s*(?:사람|분)|그들|그분"
    if aliases:
        subjects += "|" + "|".join(map(re.escape, aliases))
    boundary = (r"[.!?。！？;\n]+|[,，]\s*|(?:하지만|그러나|반면|다만)\s*|(?<=지만)\s*"
                r"|(?<=[가-힣])(?:고|며)\s+(?=(?:" + subjects + r"))")
    return [s.strip() for s in re.split(boundary, text) if s.strip()]


def period_key(value):
    text = compact(value)
    words = {"한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6,
             "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}
    if "반년" in text:
        amount, unit = 6, "months"
    else:
        match = re.search(r"(\d+|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)(년|개월|달|주|일)", text)
        if not match:
            return None
        amount = int(match[1]) if match[1].isdigit() else words[match[1]]
        unit = {"년": "months", "개월": "months", "달": "months", "주": "weeks", "일": "days"}[match[2]]
        if match[2] == "년": amount *= 12
    scope = "window" if "사이" in text or "지난" in text else "past" if "전" in text else "duration"
    return amount, unit, scope


def modality(text, *, match=None, metadata=None):
    """부정·유보·소망·전언을 확정 주장과 구분한다. 다른 절은 여기 들어오지 않는다."""
    tail = text[match.end():] if match else text
    if match and (re.search(r"^(?:기를|길\s*바라|으면|다면|는다면|을\s*수도|을지도)", tail)
                  or re.search(r"(?:바라|희망|빌고|좋겠)", text)):
        return "hypothetical", "affirmed"
    if UNKNOWN.search(text):
        # '살아 있는지는 모른다' 같은 명제 자체의 미정. 소문은 별도로 남긴다.
        if not HEARSAY.search(text): return "unknown", "unknown"
    evidence = (metadata or {}).get("evidence") or {}
    tags = " ".join(str(x) for x in [(metadata or {}).get("kind"), evidence.get("type"), evidence.get("certainty")])
    if HEARSAY.search(text) or re.search(r"rumor|hearsay|unconfirmed|소문|전언", tags, re.I):
        return "hearsay", "negated" if NEGATION.search(text) else "affirmed"
    if NEGATION.search(text): return "asserted", "negated"
    return "asserted", "affirmed"


def period_claims(text, *, fallback_topic=None, aliases=()):
    result = []
    for clause in clauses(text, aliases):
        for span in SPAN.finditer(clause):
            anchors = []
            for topic, pattern in {"water": r"마르|말랐|말라|끊겼|끊긴|끊겨", "missing": r"실종|사라|목격"}.items():
                if topic == "water" and not re.search(r"우물|물길|물이|물은|물의", clause): continue
                for anchor in re.finditer(pattern, clause):
                    anchors.append((max(span.start()-anchor.end(), anchor.start()-span.end(), 0), topic))
            if not anchors:
                for topic, pattern in TOPIC.items():
                    for anchor in re.finditer(pattern, clause):
                        anchors.append((max(span.start()-anchor.end(), anchor.start()-span.end(), 0), topic))
            distance = min((x[0] for x in anchors), default=None)
            nearest = {topic for d, topic in anchors if d == distance}
            topic = next(iter(nearest)) if len(nearest) == 1 else fallback_topic if not nearest else None
            certainty, polarity = modality(clause)
            normalized = period_key(span.group())
            result.append({"topic": topic, "value": span.group(), "normalized_value": list(normalized) if normalized else None,
                           "polarity": polarity, "certainty": certainty, "clause": clause})
    return result


def subjects_in(text, people, *, default_group=False, aliases=None):
    matched = [person for person in people if person in text]
    if matched: return matched
    roles = [person for alias, person in (aliases or {}).items() if alias in text]
    if roles: return list(dict.fromkeys(roles))
    # '실종자 가렌'처럼 다른 사람을 명시했으면 가족 전체의 근거로 확대하지 않는다.
    named = re.search(r"실종자\s+([가-힣]{2,6})(?:은|는|이|가|의|을|를|[ ,·])", text)
    if named and named[1] not in people: return []
    explicit = re.match(r"([가-힣]{2,6})(?:은|는|이|가)\s", text)
    if explicit and not re.fullmatch(r"가족(?:분들)?|실종자(?:들)?|두사람|그분(?:들)?|그들|남편|아내|따님|딸|아들", explicit[1]):
        return []
    if re.search(TOPIC["missing"], text) or default_group:
        return list(people) or ["group:missing"]
    return []


def status_claims(text, people, *, question_relevant=False, metadata=None, aliases=None):
    rows = []
    for clause in clauses(text, list(people)+list(aliases or {})):
        for field, pattern in STATUS.items():
            for hit in pattern.finditer(clause):
                subjects = ["quest:family"] if field == "search_completed" else subjects_in(clause, people, default_group=question_relevant, aliases=aliases)
                if field == "search_completed" and not re.search(r"가족|실종|행방|그분|두\s*(?:사람|분)", clause):
                    if not question_relevant: continue
                certainty, polarity = modality(clause, match=hit, metadata=metadata)
                rows.extend({"subject_id": person, "predicate": field, "value": True,
                             "certainty": certainty, "polarity": polarity, "clause": clause} for person in subjects)
        if "시신" in clause and re.search(r"대조|확인|신원|임을", clause) and not UNKNOWN.search(clause) and not HEARSAY.search(clause):
            rows.extend({"subject_id": person, "predicate": "dead", "value": True,
                         "certainty": "asserted", "polarity": "affirmed", "clause": clause}
                        for person in subjects_in(clause, people, aliases=aliases))
    return rows


def canonical_status(field):
    return ("life_state", field) if field in {"alive", "dead"} else (field, True)


def authoritative_values(view, subject, predicate):
    """동일 주체·술어의 권한을 비교한다. 같은 권한의 충돌은 임의로 고르지 않는다."""
    priority = {"engine_event": 3, "received_report": 3, "recorded_quest": 3, "public_source": 1}
    rows = [a for a in view.get("atoms", []) if a["subject_id"] == subject and a["predicate"] == predicate
            and a["certainty"] in {"confirmed", "source_statement"} and a["polarity"] == "affirmed"]
    highest = max((priority.get(a["source_ref"]["authority"], 0) for a in rows), default=-1)
    return [a["value"] for a in rows if priority.get(a["source_ref"]["authority"], 0) == highest]


def received_reports(payload):
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id")
    result = []
    if not speaker: return result
    question = str(payload.get("player_input") or "")
    for row in (payload.get("quest_context") or {}).get("confirmed_reports", []):
        if not (isinstance(row, dict) and row.get("confirmed") is True and row.get("recipient_speaker_id") == speaker
                and isinstance(row.get("public_text"), str) and row["public_text"].strip()): continue
        facts = row.get("facts") if isinstance(row.get("facts"), dict) else {}
        names = [x for x in facts.get("deaths_confirmed", []) if isinstance(x, str) and x]
        relevant = bool(re.search(TOPIC["missing"], question) or any(x in question for x in names)
                        or re.search(r"전해|보고|알려|소식|들으|들었|들어|사망", question))
        result.append({**deepcopy(row), "facts": deepcopy(facts), "question_relevant": relevant})
    return result


_EPI_WITNESS = re.compile(r"목격(?:했|한|하였)|봤(?:다|어|습니다|던|는지)|보았(?:다|어|습니다|던|는지)|본\s*(?:것|건|적|모습|날|때)|(?:보지|목격하지)\s*(?:않|못)")
_EPI_MEMORY = re.compile(r"기억(?:한|하|해|합|했|이|은|을)")
_EPI_HEARSAY = re.compile(r"전해\s*들|전해\s*듣|전해졌|소문|전언|(?:라고|다고|다는).{0,12}(?:들었|듣|하더|해요|합니다)")
_EPI_OVERLAP = re.compile(r"(?:으?면서|던\s*순간|는\s*순간|자마자).{0,50}(?:사라|실종)")
_EVENT_CAUSE = re.compile(r"때문|덕분|탓|원인|초래|야기|불러(?:왔|온|오)|이끌|유인|(?:사라지|실종되)게\s*(?:했|만들)")
_EVENT_LIMIT = re.compile(r"유일(?:한|하|해)|오직|단\s*하나|최소|최대|필수|반드시|없으면.{0,12}(?:불가|안\s*되|못)")
_PERSONAL_EVENT = re.compile(
    r"(?:제가|내가|저는|나는|저도|나도|우리가|우리는|우리도|저희가|저희는)\s*"
    r"(?:(?:그날\s*밤|그날|당시|그때|밤에|이곳에서|거기서|함께|모두|역시|전에|한때)\s*){0,4}"
    r"(?:실종(?:됐|되었)|사라졌|납치(?:됐|되었|당했)|끌려갔|"
    r"(?:실종된|사라진|납치된|끌려간)\s*(?:적|것|건|날|때|상태))")
_OBJECTIVE_SCOPE = re.compile(r"단서|증거|조건|금액|돈|선금|가격|수량|비용|준비물|도구|장비|열쇠|재료|통과|필요|실종|사라|납치|끌려|죽|사망|원인|방법")
_AFFECTIVE_SCOPE = re.compile(r"희망|위안|위로|기쁨|소망|바람|마음|감사|고맙|안심|기뻐|행복|걱정|두렵|불안|최선을|힘이\s*나|최대한\s*(?:돕|도와|도울|노력)")


def _source_bound_event_kinds(text):
    """원문 범위를 넘어가기 쉬운 관계·범위·화자 사건만 한정해 구별합니다."""
    affective = bool(_AFFECTIVE_SCOPE.search(text) and not _OBJECTIVE_SCOPE.search(text))
    cause, limit = _EVENT_CAUSE.search(text), _EVENT_LIMIT.search(text)
    def affective_target(hit):
        tail = text[hit.end():] if hit else ''
        return bool(_AFFECTIVE_SCOPE.search(tail) and not _OBJECTIVE_SCOPE.search(tail))
    emotion_effect = bool(cause and cause.group() in {'때문','덕분','탓'} and affective_target(cause))
    return (["event_causation"] if cause and not (affective or emotion_effect) else []) + (
        ["objective_limit"] if limit and not (affective or affective_target(limit)) else []) + (
        ["personal_event"] if _PERSONAL_EVENT.search(text) else [])


def _source_bound_nonassertion(text):
    if text.rstrip().endswith(("?", "？")):
        return True
    if re.search(r"(?:인지|는지|였는지|었는지).{0,24}(?:모르|알\s*수\s*없|확인.{0,8}(?:못|없)|알려\s*주)", text):
        return True
    if re.search(r"(?:단정|확정|확신|보장|판단|확인).{0,12}(?:없|못|않|어렵)", text):
        return True
    if re.search(r"(?:때문|원인|유일|최소|최대|필수|실종|사라|납치|끌려).{0,22}(?:아니|아닌|아닙|않)", text):
        return True
    if re.search(r"(?:원인|유일|최소|최대|필수).{0,22}(?:라고|다고|이라).{0,8}할\s*수\s*없", text):
        return True
    return bool(not re.search(r"일지도|것\s*같|생각|추측", text)
                and re.search(r"(?:주세요|주십시오|주실래요|해볼게요|해\s*봅시다|가\s*봅시다)[.!。！]*$", text))


def _literal_statement(text):
    value = re.sub(r'\s+', '', text).strip('“”\"‘’\'')
    return value.rstrip('.!?。！？').strip('“”\"‘’\'')


def _source_bound_statements(text):
    # 숫자 사이의 점은 문장 끝이 아닙니다. 소수 값의 뒤쪽을 버리지 않습니다.
    parts = re.split(r'((?<!\d)[.!?。！？]+|[.!?。！？]+(?!\d)|\n+)', text)
    return [parts[i].strip() + (parts[i+1] if i+1 < len(parts) and '\n' not in parts[i+1] else '')
            for i in range(0, len(parts), 2) if parts[i].strip()]


def inspect_source_bound_events(blocks, contract):
    """고위험 관계는 같은 원문 문장을 보존할 때만 허용합니다. 일반 의미 판정은 아닙니다."""
    support = (contract.get('epistemic_sources') or {}).get('source_bound_spans', [])
    codes = {'event_causation':'unsupported_event_causation', 'objective_limit':'unsupported_objective_limit',
             'personal_event':'unsupported_personal_event'}
    issues = []
    roles = contract.get('request_roles') or {}
    purpose = contract.get('request_purpose') or ''
    # 상대에게 해 주겠다는 동사의 어간을 검사해 조건·제안형도 같은 수행 역할로 읽습니다.
    service = r'(?:드리|드릴|드려)'
    tasks = [(r'찾|수색|구출', rf'찾아\s*(?:{service}|주겠)|찾겠|찾을게|찾아\s*나서겠|(?:수색|구출)(?:해\s*{service}|하겠|할게)'),
             (r'조사|확인', rf'조사(?:해\s*{service}|하겠|할게|하기\s*위해)|제가.{{0,20}}확인(?:하겠|할게)'),
             (r'전달|배달|가져|건네', rf'제가.{{0,24}}(?:전달|배달|가져|건네).{{0,12}}(?:{service}|하겠|할게|주겠)')]
    reverse = (roles.get('status') in {'offered','accepted','reported','completed'}
               and roles.get('requester') == 'speaker' and roles.get('performer') == 'listener')
    for block in blocks:
        if block.get('kind') not in (None, 'speech'):
            continue
        raw = block.get('text', '')
        quoted = [match.group()[1:-1] for match in QUOTES.finditer(raw)]
        units = [row for value in quoted+[unquoted_text(raw)] for row in _source_bound_statements(value)]
        for text in units:
            kinds = _source_bound_event_kinds(text)
            if kinds and not _source_bound_nonassertion(text):
                for kind in kinds:
                    statement_sha = hashlib.sha256(_literal_statement(text).encode('utf-8')).hexdigest()
                    supported = any(kind in row.get('kinds', []) and not row.get('nonassertive')
                        and statement_sha == row.get('normalized_statement_sha256')
                        and (kind != 'personal_event' or row.get('owned_by_current_speaker')) for row in support)
                    if not supported:
                        issues.append({'code':codes[kind], 'clause':text,
                            'message':'이 사건 관계·대상·객관적 범위를 뒷받침하는 같은 원문 문장이 없습니다.'})
        if reverse:
            for text in re.findall(r'[^.!?。！？\n]+[.!?。！？]?', unquoted_text(raw)):
                if re.search(rf'하지\s*않|(?:할|드릴|찾을)\s*수(?:는|도)?\s*없|못\s*하|해드렸|찾아드렸|수색했|조사했|{service}(?:지는?|는\s*(?:것|건)(?:이|은)?)\s*(?:않|아니)', text):
                    continue
                if any(re.search(goal, purpose) and re.search(action, text) for goal, action in tasks):
                    issues.append({'code':'request_performer_reversal', 'clause':text,
                        'message':'현재 의뢰를 부탁한 인물이 상대방의 수행 역할을 자신의 일로 바꾸지 마세요.'})
    return issues


def _epistemic_assertion(text):
    """명시적인 부정·유보·전언만 분리한다. 사건의 일반 의미를 추정하지 않는다."""
    if _EPI_HEARSAY.search(text):
        return "hearsay"
    if UNKNOWN.search(text) or re.search(r"기억.{0,8}(?:못|않|없)|(?:봤|보았|본|목격).{0,10}(?:는지|인지|을지)", text):
        return "uncertain"
    if re.search(r"못\s*(?:봤|보았|보|목격)|(?:보지|목격하지)\s*(?:않|못)|(?:본\s*적|목격한\s*적).{0,6}없|(?:본\s*것|봤다는\s*것).{0,8}아니", text):
        return "negated"
    return "affirmed"


def epistemic_source_view(payload, sources):
    """원문에 명시된 기억·전언·목격 유형과 소유자만 보존한다.

    knowledge.direct의 주제 목록은 직접 관찰한 사건 목록이 아니다. 귀속이 없는
    RAG 목격 문장은 현재 NPC의 직접 목격 허가로 사용하지 않는다.
    """
    profile = payload.get("speaker_profile") or {}
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id") or profile.get("speaker_id") or profile.get("card_id")
    units, source_bound_spans = [], []
    for source in sources:
        metadata = source.get("metadata") or {}
        attribution = metadata.get("evidence") or {}
        if not isinstance(attribution, dict):
            attribution = {}
        origin = "npc_profile" if metadata.get("kind") == "npc_profile" else "provided_source"
        owner = (attribution.get("observer_id") or attribution.get("speaker_id") or attribution.get("holder_id")
                 or (metadata.get("speaker_id") if origin == "npc_profile" else None))
        declared = attribution.get("type")
        for text in _source_bound_statements(source.get('text', '')):
            kinds = _source_bound_event_kinds(text)
            if kinds:
                start = source.get('text', '').find(text)
                source_bound_spans.append({'normalized_statement_sha256':hashlib.sha256(_literal_statement(text).encode('utf-8')).hexdigest(), 'kinds':kinds,
                    'nonassertive':_source_bound_nonassertion(text),
                    'owned_by_current_speaker':bool(speaker and owner == speaker),
                    'source_ref':{'id':source.get('label') or source.get('card_id'),
                        'start':start, 'end':start+len(text),
                        'text_sha256':hashlib.sha256(source.get('text', '').encode('utf-8')).hexdigest()}})
        for span in re.finditer(r"[^.!?。！？\n]+[.!?。！？]?", source.get("text", "")):
            text = span.group().strip()
            if not text:
                continue
            if _EPI_HEARSAY.search(text) or declared in {"hearsay", "reported", "rumor"}:
                mode = "hearsay"
            elif _EPI_MEMORY.search(text) or declared == "memory":
                mode = "memory"
            elif declared in {"direct_observation", "direct_witness", "witness"} or _EPI_WITNESS.search(text):
                mode = "direct_observation"
            else:
                continue
            # '기억한다'는 목격 허가도 면제도 아니다. 원문에 긍정적인 시각
            # 경험이 별도로 명시돼 있는 경우만 그 성분을 보존한다.
            visual = bool(_EPI_WITNESS.search(text))
            if origin == "npc_profile":
                name = profile.get("name")
                body = re.sub(r"^\s*" + re.escape(name) + r"(?:은|는|이|가)\s+", "", text, count=1) if isinstance(name, str) and name else text
                observer = re.match(r"([가-힣A-Za-z0-9_]+?)(?:은|는|이|가)\s+(?:(?:그|이|저)\s+)?(?:\S+(?:을|를)\s+)?(?:직접\s*)?(?:본|봤|보았|목격)", body)
                if observer and observer[1] not in {name, "저", "제", "나", "내"}:
                    visual = False
            units.append({"source_id": source.get("label") or source.get("card_id"), "origin": origin,
                "quote": text, "knowledge_mode": mode, "holder_id": owner,
                "explicit_visual_experience": visual,
                "source_ref": {"id": source.get("label") or source.get("card_id"),
                    "authority": "speaker_profile" if origin == "npc_profile" else metadata.get("authority", "public_source"),
                    "card_id": metadata.get("card_id") or source.get("card_id"),
                    "start": span.start() + len(span.group()) - len(span.group().lstrip()),
                    "end": span.start() + len(span.group()) - len(span.group().lstrip()) + len(text),
                    "text_sha256": hashlib.sha256(source.get("text", "").encode("utf-8")).hexdigest()},
                "owned_by_current_speaker": bool(speaker and owner == speaker),
                "assertion": _epistemic_assertion(text),
                "explicit_missing_event_overlap": bool(_EPI_OVERLAP.search(text) or re.search(r"동시에|동시\s*발생", text))})
    return {"schema": "npc_epistemic_sources.v1", "units": units, "source_bound_spans":source_bound_spans,
            "scope": "explicit_source_modality_and_attributed_observation_not_complete_event_semantics"}


def inspect_epistemic_upgrade(blocks, perspective):
    """현재 NPC의 명시적 목격 주장과 실종 동시성 연결만 제한적으로 검사한다.

    모든 사건을 해석하거나 목격 근거 사이의 사건 동일성을 판정하지 않는다.
    보통 대화·질문·부정·유보·전언을 직접 목격 주장으로 처리하지 않는다.
    """
    units = (perspective or {}).get("units") or []
    if not units:
        return []
    owned = [unit for unit in units if unit.get("owned_by_current_speaker")]
    witness_allowed = any(unit["knowledge_mode"] in {"direct_observation", "memory"}
                          and unit.get("explicit_visual_experience") and unit["assertion"] == "affirmed" for unit in owned)
    overlap_allowed = any(unit.get("explicit_missing_event_overlap") and unit["assertion"] == "affirmed"
                          and unit["knowledge_mode"] != "hearsay" for unit in units)
    issues = []
    for block in blocks:
        if block.get("kind") not in (None, "speech"):
            continue
        scoped_text = re.sub(r"(?:하지만|그러나|반면|다만)\s*|(?<=지만)\s*", "\n", unquoted_text(block.get("text", "")))
        for span in re.finditer(r"[^.!?。！？\n]+[.!?。！？]?", scoped_text):
            text = span.group().strip()
            if text.endswith(("?", "？")) or _epistemic_assertion(text) != "affirmed":
                continue
            witness = _EPI_WITNESS.search(text)
            own_claim = (bool(re.search(r"제가|내가|저는|나는|저도|나도", text))
                         or bool(re.match(r"마지막으로\s*.+본\s*(?:것|건)", text))
                         or bool(re.match(r"(?:직접\s*)?(?:봤|보았|목격)", text)))
            if witness and own_claim and not witness_allowed:
                issues.append({"code": "unsupported_first_person_witness", "clause": text,
                    "message": "현재 화자의 직접 목격 근거 없이 기억·전언을 목격담으로 바꾸지 마세요."})
            if _EPI_OVERLAP.search(text) and not overlap_allowed:
                issues.append({"code": "unsupported_missing_event_overlap", "clause": text,
                    "message": "같은 날의 기억이나 전언만으로 실종과 다른 사건이 동시에 일어났다고 연결하지 마세요."})
    return issues


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
