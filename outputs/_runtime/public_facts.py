"""현재 화자에게 제공된 보호 사실의 단일 정규화 보기.

사건 기간·실종자 상태·확정 보고만 다루는 제한된 출력 어댑터다. 원본 자료를
변경하지 않으며 임의 한국어의 의미를 판정하는 범용 추론기는 아니다.
"""
from copy import deepcopy
import hashlib
import re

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


def build_public_fact_view(payload, *, sources=(), temporal=None, engine_result=None):
    """한 번 추출한 같은 원자가 프롬프트·검사·대체 응답의 권한이 된다."""
    profile = payload.get("speaker_profile") or {}
    actor = payload.get("actor_context") or {}
    speaker = actor.get("card_id") or actor.get("speaker_id") or profile.get("speaker_id")
    reports = received_reports(payload)
    people = list(dict.fromkeys([row["person"] for row in profile.get("relationships", [])
                                 if isinstance(row, dict) and isinstance(row.get("person"), str)]
                                + [x for report in reports for x in report["facts"].get("deaths_confirmed", [])]))
    aliases = {row['relation_to_me']:row['person'] for row in profile.get('relationships', [])
               if isinstance(row,dict) and isinstance(row.get('person'),str) and isinstance(row.get('relation_to_me'),str)}
    for role, polite in [('딸','따님'),('아들','아드님'),('아내','부인')]:
        if role in aliases: aliases[polite]=aliases[role]
    unknown = " ".join(str(x) for x in (profile.get("knowledge") or {}).get("unknown", []))
    facts_text = " ".join(str(x) for x in profile.get("first_person_facts", profile.get("facts", [])))
    requests = [row for row in (payload.get("quest_context") or {}).get("issued_requests", [])
                if isinstance(row, dict) and re.search(r"실종|가족|행방", str(row.get("purpose", "")))]
    active = bool(re.search(r"실종.{0,15}(?:생사|행방|위치)|가족.{0,15}(?:생사|행방).{0,12}모르", unknown+" "+facts_text)) or bool(requests) or bool(reports)
    entities = people or (["group:missing"] if active else [])
    atoms = []
    def add(subject, predicate, value, *, certainty, polarity="affirmed", source_id=None, statement="", authority="public_source", literal=None):
        item = {"subject_id": subject, "predicate": predicate, "value": value, "polarity": polarity,
                "certainty": certainty, "known_by": [speaker] if speaker else [],
                "source_ref": {"id": source_id, "authority": authority}, "statement": statement[:400]}
        if literal is not None: item["literal"] = literal
        item["fact_id"] = "fact:"+hashlib.sha256(repr((subject,predicate,value,polarity,certainty,source_id)).encode()).hexdigest()[:16]
        if not any(x["fact_id"] == item["fact_id"] for x in atoms): atoms.append(item)
    rows = list(sources) if sources else list((payload.get("retrieval") or {}).get("scenario_results", []))
    source_by_id = {row.get('label') or row.get('card_id'):row for row in rows if isinstance(row,dict)}
    for frame in (temporal or {}).get("event_time_bounds", []):
        statement = frame.get("statement", "")
        combined = str(frame.get("subject_context") or "")+" "+statement
        topic = "missing" if re.search(r"실종|사라|목격|행방", combined) else "water" if re.search(TOPIC["water"], combined) else None
        for claim in period_claims(statement, fallback_topic=topic, aliases=people):
            if claim["topic"] in TOPIC:
                original = source_by_id.get(frame.get('source_id'), {})
                metadata = original.get('metadata') if isinstance(original.get('metadata'),dict) else {}
                metadata = {**metadata,'kind':original.get('kind') or metadata.get('kind')}
                certainty, polarity = modality(claim['clause'], metadata=metadata)
                add("event:"+claim["topic"], "event_period", claim["normalized_value"],
                    certainty="source_statement" if certainty == "asserted" else certainty,
                    polarity=polarity,source_id=frame.get("source_id"),statement=claim["clause"],literal=claim["value"])
    for index, source in enumerate(rows):
        if not isinstance(source, dict) or not isinstance(source.get("text"), str): continue
        if source.get("source") not in (None, "scenario"): continue
        raw_metadata = source.get("metadata") if isinstance(source.get("metadata"), dict) else {}
        metadata = {**raw_metadata, "kind": source.get("kind") or raw_metadata.get("kind")}
        for claim in status_claims(source["text"], entities, metadata=metadata, aliases=aliases):
            if claim["predicate"] == "search_completed": continue  # 완료는 세계 설명이 아니라 실행 상태다.
            predicate, value = canonical_status(claim["predicate"])
            add(claim["subject_id"],predicate,value,polarity=claim["polarity"],
                certainty="source_statement" if claim["certainty"] == "asserted" else claim["certainty"],
                source_id=source.get("label") or source.get("card_id") or "source:"+str(index),statement=claim["clause"])
    confirmed = engine_result if isinstance(engine_result, dict) else payload.get("engine_result") or {}
    if confirmed.get("confirmed") is True:
        for row in confirmed.get("public_event_records", []):
            for claim in status_claims(row.get("text", ""), entities, aliases=aliases):
                if claim["certainty"] == "asserted":
                    predicate, value = canonical_status(claim["predicate"])
                    add(claim["subject_id"],predicate,value,polarity=claim["polarity"],certainty="confirmed",
                        source_id=confirmed.get("event_id"),statement=claim["clause"],authority="engine_event")
    for report in reports:
        add(speaker,"received_report",report.get("report_id"),certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
        for person in report["facts"].get("deaths_confirmed", []):
            add(person,"life_state","dead",certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
        if report["facts"].get("family_search_completed") is True:
            add("quest:family","search_completed",True,certainty="confirmed",source_id=report.get("report_id"),statement=report["public_text"],authority="received_report")
    reported = any(row.get("status") in {"reported","completed"} for row in requests)
    if reported:
        add("quest:family","search_completed",True,certainty="confirmed",source_id="quest:family",authority="recorded_quest")
    return {"schema":"public_fact_view.v1","speaker_id":speaker,"people":entities,"entity_aliases":aliases,"people_active":active,
            "reported_family_search":reported,"atoms":atoms,"confirmed_reports":reports,
            "scope":"event_periods_missing_people_status_and_received_reports_only",
            "global_semantic_accuracy_evaluated":False}


def people_authority(view):
    """요약 allowed_claims는 호환용이며 검사는 반드시 인물별 원자로 한다."""
    by_person = {}
    for person in view["people"]:
        fields = []
        for field in STATUS:
            predicate, value = canonical_status(field)
            values = authoritative_values(view, person, predicate)
            if values and all(x == value for x in values): fields.append(field)
        by_person[person] = sorted(fields)
    allowed = set.intersection(*(set(x) for x in by_person.values())) if by_person else set()
    if any(a["subject_id"] == "quest:family" and a["predicate"] == "search_completed" and a["certainty"] == "confirmed" for a in view["atoms"]): allowed.add("search_completed")
    return {"active":view["people_active"],"subject_aliases":[x for x in view["people"] if not x.startswith("group:")],
            "allowed_claims":sorted(allowed),"unconfirmed_claims":sorted(set(STATUS)-allowed),
            "per_person_allowed_claims":by_person,"reported_family_search":view["reported_family_search"],
            "authority":"canonical_public_fact_atoms_not_global_status_union"}
