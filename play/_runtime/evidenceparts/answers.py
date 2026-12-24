"""공개 사실 보기, 질문 범위, 답변 계약과 답변의 사실 일치 검사."""
from copy import copy, deepcopy
import hashlib
import json
import re
from copy import deepcopy
from evidenceparts.claims import (
    SPAN, STATUS, TOPIC, UNKNOWN, authoritative_values, canonical_status, clauses, compact,
    epistemic_source_view, inspect_epistemic_upgrade, inspect_source_bound_events, modality,
    period_claims, period_key, received_reports, status_claims, unquoted_text,
)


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
            "epistemic_sources": epistemic_source_view(payload, rows),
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


# ── question_coverage ──
"""독립된 복수 질문의 검색 범위를 보존하는 출력 어댑터입니다.

답이나 카드 ID를 정하지 않습니다. 분명하게 나뉘는 두 질문만 기존 I2/I3
연결을 각각 사용하며, 단일/불명확한 질문은 원래 호출 그대로 둡니다.
"""


_QUESTION_WORD = r"(?:언제|어디|누구|누가|무엇|뭘|얼마|어떤|몇)"


def question_facets(message):
    """명시적 연결부와 각각의 질문 대상이 있는 두 정보 초점만 분리합니다."""
    text = message.strip().strip("*").strip()
    if len(re.findall(_QUESTION_WORD, text)) < 2:
        return []
    separated = re.sub(r"(" + _QUESTION_WORD + r")(?:이고|고|이며|며)\s*[,，]?\s*", r"\1?\n", text)
    parts = re.split(r"[,，;；\n]|\s+(?:그리고|또한|또)\s+|(?<=[가-힣])고\s+(?=[^?？]{0,60}" + _QUESTION_WORD + r")", separated)
    parts = [part.strip(" .!?？。！") for part in parts if part.strip(" .!?？。！")]
    if len(parts) != 2 or any(not re.search(_QUESTION_WORD, part) for part in parts):
        return []
    # '왜 그래, 어떤 뜻이야' 같은 대화 자체의 반문을 두 세계 사건으로 만들지 않습니다.
    # 주어가 생략된 관계를 임의로 채우는 대신 원래 검색 한 번을 유지합니다.
    prefixes = [re.split(_QUESTION_WORD, part, maxsplit=1)[0].strip() for part in parts]
    if any(len(re.sub(r"\s+", "", prefix)) < 2 for prefix in prefixes):
        return []
    return [part + "?" for part in parts]


def _row_key(row, group):
    meta = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
    value = lambda key: row.get(key, meta.get(key))
    scope = {key: value(key) for key in ("owner", "room", "room_id", "scene", "scene_id", "reveal_after", "req_flag", "visibility")
             if value(key) is not None}
    identity = value("card_id") or value("id") or value("title") or value("path")
    digest = hashlib.sha256(str(row.get("text", "")).encode("utf-8")).hexdigest()
    # 알지 못하는 새 팀 메타데이터도 같아야 중복으로 간주합니다. 같은 ID여도
    # 접근 조건/본문이 다르면 하나로 덮어쓰지 않습니다.
    metadata = {key: value for key, value in meta.items() if key not in {"score", "rank"}}
    return (group, str(identity), json.dumps([scope, metadata], ensure_ascii=False, sort_keys=True), digest), identity, scope, digest


def covered_handoff(get_handoff, message, state, *, npc_name="", history=None, enabled=True):
    """원래 검색 API만 사용합니다. 추가 호출은 복합 질문에서 최대 한 번입니다."""
    facets = question_facets(message) if enabled else []
    if not facets:
        return get_handoff(message, state, npc_name=npc_name, history=history)
    payloads, attempts = [], []
    for index, facet in enumerate(facets):
        attempt = {"facet_index": index, "question": facet, "status": "pending"}
        attempts.append(attempt)
        try:
            payload = get_handoff(facet, deepcopy(state), npc_name=npc_name, history=deepcopy(history))
            if not isinstance(payload, dict):
                raise TypeError("팀 검색 연결의 반환값은 dict여야 합니다.")
            payloads.append(deepcopy(payload))
            attempt.update(status="completed", input_trace=deepcopy(payload.get("input_trace")),
                upstream_handoff=deepcopy(payload.get("upstream_handoff")),
                input_metrics=deepcopy(payload.get("input_metrics")))
        except Exception as error:
            attempt.update(status="error", error={"type": type(error).__name__, "message": str(error)})
            if not payloads:
                raise
            break
    result = deepcopy(payloads[0])
    retrieval = deepcopy(result.get("retrieval") or {})
    provenance = []
    for group in ("rule_results", "scenario_results"):
        joined, positions = [], {}
        for facet_index, payload in enumerate(payloads):
            trace = payload.get("input_trace") or {}
            for rank, row in enumerate((payload.get("retrieval") or {}).get(group, []), 1):
                if not isinstance(row, dict) or not isinstance(row.get("text"), str):
                    continue
                key, identity, scope, digest = _row_key(row, group)
                hit = {"facet_index": facet_index, "rank": rank, "retrieval_query": trace.get("retrieval_query")}
                if key in positions:
                    provenance[positions[key]]["hits"].append(hit)
                    continue
                positions[key] = len(provenance)
                provenance.append({"group": group, "source_id": identity, "scope": scope,
                                   "text_sha256": digest, "hits": [hit]})
                joined.append(deepcopy(row))
        retrieval[group] = joined
    result["retrieval"] = retrieval
    # 원본 I3 객체는 각 facet의 upstream_handoff에 그대로 보존합니다. 표시용
    # retrieved_context도 같은 합집합으로 맞춰 진단과 실제 모델 자료가 어긋나지 않게 합니다.
    if any(isinstance(payload.get("retrieved_context"), dict) for payload in payloads):
        context = deepcopy(result.get("retrieved_context") or {})
        for original, normalized in (("rules", "rule_results"), ("scenarios", "scenario_results")):
            context[original] = [{**deepcopy(row.get("metadata") or {}),
                **{key: deepcopy(row[key]) for key in ("source", "text", "score", "card_id", "title", "page") if key in row}}
                for row in retrieval[normalized]]
        result["retrieved_context"] = context
    metrics = {}
    for key in ("search_seconds", "handoff_seconds", "total_seconds"):
        values = [(payload.get("input_metrics") or {}).get(key) for payload in payloads]
        metrics[key] = sum(values) if len(payloads) == len(attempts) and values and all(type(value) in (int, float) for value in values) else None
    coverage = {"schema": "query_coverage.v1", "original_player_input": message,
        "method": "two_explicit_question_facets", "call_count": len(attempts),
        "successful_calls": len(payloads), "extra_calls": len(attempts) - 1,
        "facets": attempts, "source_provenance": provenance, "input_metrics": metrics,
        "semantic_coverage_evaluated": False}
    result["player_input"] = message
    trace = deepcopy(result.get("input_trace") or {})
    trace["original_player_input"] = message
    trace["query_coverage"] = deepcopy(coverage)
    result["input_trace"] = trace
    result["query_coverage"] = coverage
    result["input_metrics"] = metrics
    return result


# ── answer_facts ──
"""단일 공개 사실 보기와 응답 주장을 비교하는 제한된 보호 계약.

출처 정규화는 public_facts 한 곳에서 수행한다. 문맥·검사·안전 대체는 같은
원자를 사용하며, 전체 자연어 의미 정확도나 근거의 진실 자체를 보장하지 않는다.
"""
_SPAN = SPAN; _TOPIC = TOPIC; _STATUS = STATUS; _UNKNOWN = UNKNOWN; _clauses = clauses; _period_key = period_key






_WHEN = re.compile(r"언제|몇\s*(?:년|개월|달|주|일)|시점|기간|얼마나\s*(?:됐|되었|지났)")
_RELATION = re.compile(r"같은\s*날|동시에|한날|함께\s*사라|같이\s*사라")
_MEMORY_LOSS = re.compile(r"기억.{0,12}(?:안\s*나|못|나지\s*않|없)|잊(?:었|어버|고\s*말)")
_REPORT_DENIAL = re.compile(
    r"(?:들은|들어\s*본|들어본|전달\s*받은|전달받은|보고\s*받은|보고받은).{0,8}적.{0,6}없|"
    r"(?:듣지|들어\s*보지|전달\s*받지|보고\s*받지).{0,5}(?:못|않)|"
    r"(?:처음|처음으로)\s*(?:듣|들은|들어)|(?:못|안)\s*(?:들었|들어)|"
    r"(?:전해|전달|보고).{0,12}(?:바|적|일).{0,8}없|"
    r"(?:소식|사망|생사|행방|그런\s*(?:소리|말)|그\s*사실).{0,18}(?:모르|모릅|알지\s*못|알\s*수\s*없)")


def _uncertain_claim(clause, match):
    after = clause[match.end():]
    before = clause[max(0, match.start()-20):match.start()]
    return bool(re.search(r"는지|인지|였는지|었는지|일지|을지", after) and _UNKNOWN.search(after)
        or re.search(r"(?:가능성|말|증거).{0,12}(?:확인되지|없|모르|알\s*수\s*없)", after)
        or re.search(r"(?:확인|확실|단정).{0,10}(?:없|않|못|어렵)", after)
        or re.search(r"(?:혹시|만약).{0,12}$", before)
        or re.search(r"^(?:으면|다면|는다면|기를|길\s*바라|을\s*수도|을지도)", after))


def _report_denial_targets_receipt(clause, denial, report):
    names = report['facts'].get('deaths_confirmed') or []
    target = (_TOPIC['missing'] + r"|사망|생사|두\s*분|그분|"
              r"그(?:런)?\s*(?:말|소리|소식|보고|사실|이야기)|전해|보고|알려")
    if re.search(target, clause) or any(name in clause for name in names): return True
    prefix = re.sub(r"저는|나는|제가|내가|저도|나도|아니요|아뇨|네|아직|전혀|정말|솔직히|[\s,…]", '', clause[:denial.start()])
    return report['question_relevant'] and not prefix


def answer_contract(payload, meaning, disclosures=None):
    question = str(payload.get('player_input') or '')
    temporal = (meaning or {}).get('temporal_facts') or {}
    view = deepcopy((meaning or {}).get('canonical_facts'))
    if not isinstance(view, dict) or view.get('schema') != 'public_fact_view.v1':
        view = build_public_fact_view(payload, temporal=temporal)
    requested = set()
    if _WHEN.search(question):
        if re.search(r'우물|마르|말랐|물.*끊', question): requested.add('water')
        if re.search(r'실종|사라|가족|남편|따님|딸|목격', question): requested.add('missing')
    periods, seen = [], set()
    for atom in view['atoms']:
        topic = atom['subject_id'].removeprefix('event:')
        if (atom['predicate'] != 'event_period' or topic not in requested or atom['polarity'] != 'affirmed'
                or atom['certainty'] not in {'confirmed','source_statement'}): continue
        key = (topic, tuple(atom['value']))
        if key in seen: continue
        periods.append({'topic':topic,'value':atom['literal'],'normalized_value':atom['value'],
            'source_id':atom['source_ref']['id'],'statement':atom['statement'],'fact_id':atom['fact_id']})
        seen.add(key)
    relation_unknown = bool(not temporal.get('explicit_event_relations')
        and (temporal.get('not_established_by_provided_sources') or {}).get('simultaneous_events'))
    quotes = []
    for row in disclosures if disclosures is not None else payload.get('disclosure_obligations', []):
        if row.get('status', 'pending') != 'pending': continue
        for value in re.findall(r'[“"]([^“”"]{8,})[”"]', row.get('public_text','')):
            quotes.append({'disclosure_id':row.get('id'),'text':value})
    profile = payload.get('speaker_profile') or {}
    known = [str(x) for x in (profile.get('knowledge') or {}).get('direct', [])]
    offer = payload.get('confirmed_offer')
    offer = offer if isinstance(offer, dict) else {}
    return {'schema':'protected_answer_facts.v3','required_periods':periods,'required_public_quotes':quotes,
      'protected_event_topics':sorted(requested),
      'unestablished_simultaneity':relation_unknown,
      'unestablished_simultaneity_question':bool(_RELATION.search(question) and relation_unknown),
      'missing_people_status':people_authority(view),'confirmed_report_receipts':view['confirmed_reports'],
      'question_mentions_missing_people':bool(re.search(_TOPIC['missing'],question)),
      'speaker_perspective':{'name':profile.get('name') or payload.get('npc_name') or '',
        'directly_known_topics':[x for x in known if re.search(r'가사|노래|이야기|기억',x)],'failure_is_not_knowledge_loss':True},
      'canonical_facts':view,'scope':'bounded_canonical_event_period_people_state_report_receipt_and_npc_role',
      'epistemic_sources':deepcopy(view.get('epistemic_sources') or {}),
      'request_roles':deepcopy((meaning or {}).get('request_roles') or {}),
      'request_purpose':str(offer.get('purpose') or ''),
      'global_semantic_accuracy_evaluated':False}


def inspect_answer(blocks, contract):
    body = '\n'.join(row.get('text','') for row in blocks)
    flattened, issues = compact(body), []
    people = contract.get('missing_people_status') or {}
    view = contract.get('canonical_facts') or {'atoms':[],'people':[]}
    topics = set(contract.get('protected_event_topics', [])) | {x['topic'] for x in contract.get('required_periods', [])}
    fallback_topic = next(iter(topics)) if len(topics)==1 else None
    observed = period_claims(body, aliases=people.get('subject_aliases', []), fallback_topic=fallback_topic)
    for fact in contract.get('required_periods', []):
        candidates = [row for row in observed if _period_key(row['value'])==_period_key(fact['value'])]
        if not any(row['topic']==fact['topic'] and row['polarity']=='affirmed' and row['certainty']=='asserted' for row in candidates):
            issues.append({'code':'event_period_mismatch' if candidates else 'missing_source_period',
               'message':'질문한 사건·대상·기간의 긍정 사실을 같은 묶음으로 유지해야 합니다.',
               'required_value':fact['value'],'topic':fact['topic'],'source_id':fact.get('source_id')})
    # 필수 사실의 존재는 다른 문장에 추가한 모순을 허가하지 않는다.
    for claim in observed:
        if claim['topic'] not in topics: continue
        allowed = [a['value'] for a in view['atoms'] if a['subject_id']=='event:'+str(claim['topic'])
                   and a['predicate']=='event_period' and a['polarity']=='affirmed'
                   and a['certainty'] in {'confirmed','source_statement'}]
        value = claim['normalized_value']
        if claim['certainty']=='asserted' and (claim['polarity']!='affirmed' or not any(tuple(a)==tuple(value) for a in allowed)):
            issues.append({'code':'contradictory_event_period','message':'제공된 사건 시점을 부정하거나 상충 시점을 덧붙이지 마세요.',
                           'topic':claim['topic'],'clause':claim['clause']})
    for quote in contract.get('required_public_quotes', []):
        if compact(quote['text']) not in flattened:
            issues.append({'code':'missing_public_quote','message':'노래·인용 단서는 공개된 원문 본문을 보존해야 합니다.',
                           'disclosure_id':quote['disclosure_id'],'required_quote':quote['text']})
    unquoted = body
    for quote in contract.get('required_public_quotes', []): unquoted=unquoted.replace(quote['text'],' ')
    relation_seen=False
    for clause in _clauses(unquoted, people.get('subject_aliases', [])):
        if contract.get('unestablished_simultaneity'):
            for hit in _RELATION.finditer(clause):
                relation_seen=True
                if not _uncertain_claim(clause,hit):
                    issues.append({'code':'unestablished_event_relation','message':'동시성의 미정값을 확정하지 마세요.','clause':clause})
    if people.get('active'):
        for claim in status_claims(unquoted,view.get('people', []),question_relevant=contract.get('question_mentions_missing_people',False),aliases=view.get('entity_aliases')):
            if claim['certainty'] in {'hypothetical','unknown'}: continue
            predicate,value=canonical_status(claim['predicate'])
            values=authoritative_values(view,claim['subject_id'],predicate)
            if claim['polarity']=='negated' and predicate=='life_state': value='dead' if value=='alive' else 'alive'
            supported=bool(values) and all(x==value for x in values)
            if claim['certainty']=='hearsay':
                supported=supported or any(a['subject_id']==claim['subject_id'] and a['predicate']==predicate
                    and a['value']==value and a['certainty']=='hearsay' for a in view['atoms'])
            if not supported:
                issues.append({'code':'unconfirmed_missing_person_status','field':claim['predicate'],
                   'subject_id':claim['subject_id'],'message':'이 인물·상태·확실성에 대한 공개 근거가 없습니다.','clause':claim['clause']})
    if contract.get('unestablished_simultaneity_question') and not relation_seen:
        issues.append({'code':'unestablished_event_relation','message':'질문한 동시성의 미정 관계를 구분해 답해야 합니다.'})
    perspective=contract.get('speaker_perspective') or {}
    memory_scope=bool(contract.get('required_periods') or contract.get('unestablished_simultaneity_question'))
    memory_scope|=any(any(term in unquoted for term in re.findall(r'가사|노래|이야기',topic)) for topic in perspective.get('directly_known_topics', []))
    if memory_scope and _MEMORY_LOSS.search(unquoted_text(unquoted)):
        issues.append({'code':'invented_memory_loss','message':'미정 날짜나 행동 실패를 화자가 아는 지식의 상실로 바꾸지 마세요.'})
    for block in blocks:
        if block.get('kind') not in (None,'speech'): continue
        direct=unquoted_text(block.get('text',''))
        name=block.get('speaker') or perspective.get('name')
        if name and re.search(re.escape(name)+r'(?:은|는|이|가)\s',direct):
            issues.append({'code':'npc_self_third_person','message':'NPC 자기 설명은 직접 대사와 GM 서술을 구분해야 합니다.'})
        if re.search(r'플레이어|사용자|유저|\bNPC\b',direct,re.I):
            issues.append({'code':'internal_role_in_npc_speech','message':'NPC 대사에서 내부 역할 이름을 노출하지 마세요.'})
        for report in contract.get('confirmed_report_receipts', []):
            for clause in _clauses(direct,people.get('subject_aliases', [])):
                denial=_REPORT_DENIAL.search(clause)
                if denial and _report_denial_targets_receipt(clause,denial,report):
                    issues.append({'code':'confirmed_report_knowledge_denial','report_id':report['report_id'],
                       'message':'이 화자가 전달받은 확정 보고를 미청취·미인지로 되돌리지 마세요.','clause':clause})
    issues.extend(inspect_epistemic_upgrade(blocks, contract.get('epistemic_sources')))
    issues.extend(inspect_source_bound_events(blocks, contract))
    return {'status':'rejected' if issues else 'passed','issues':issues,'observed_period_bindings':observed,
        'epistemic_validation_scope':(contract.get('epistemic_sources') or {}).get('scope'),
        'protected_fields_checked':len(contract.get('required_periods', []))+len(contract.get('required_public_quotes', []))
           +int(bool(contract.get('unestablished_simultaneity')))+int(bool(people.get('active')))
           +int(bool(perspective.get('name')))+len(contract.get('confirmed_report_receipts', [])),
        'contract':deepcopy(contract),'global_semantic_accuracy_evaluated':False}


def fact_only_text(contract):
    lines=[]
    for report in contract.get('confirmed_report_receipts', []):
        if not report['question_relevant']: continue
        names=report['facts'].get('deaths_confirmed') or []
        if names: lines.append('·'.join(names)+'의 사망 소식은 전해 들었습니다.')
        elif report['facts'].get('family_search_completed') is True: lines.append('가족 수색 결과는 전해 들었습니다.')
    for fact in contract.get('required_periods', []):
        line=('우물물이 끊긴 시점은 ' if fact['topic']=='water' else '실종자들이 마지막으로 목격된 시점은 ')+fact['value']+'입니다.'
        if line not in lines: lines.append(line)
    if contract.get('unestablished_simultaneity_question'):
        lines.append('각각 정확히 언제 사라졌는지, 같은 날이었는지는 확인되지 않았습니다.')
    if contract.get('protected_event_topics') and not contract.get('required_periods') and not lines:
        lines.append('현재 제공된 자료만으로는 그 시점을 확정할 수 없습니다.')
    people=contract.get('missing_people_status') or {}
    if people.get('active') and contract.get('question_mentions_missing_people') and not lines:
        state=people.get('per_person_allowed_claims',{})
        named=[(name,fields) for name,fields in state.items() if not name.startswith('group:')]
        if named and any('alive' in fields or 'dead' in fields for name,fields in named):
            for name,fields in named:
                lines.append(name+('의 사망은 확인됐습니다.' if 'dead' in fields else '의 생존은 확인됐습니다.' if 'alive' in fields else '의 생사는 아직 확인되지 않았습니다.'))
        else: lines.append('그분들의 생사와 현재 행방은 아직 확인되지 않았습니다.')
    return ' '.join(lines) or None


# 원래 모듈이 밑줄 이름까지 그대로 다시 내보내도록
__all__ = [name for name in dir() if not name.startswith("__")]
