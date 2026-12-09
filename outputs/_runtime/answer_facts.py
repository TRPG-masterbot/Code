"""단일 공개 사실 보기와 응답 주장을 비교하는 제한된 보호 계약.

출처 정규화는 public_facts 한 곳에서 수행한다. 문맥·검사·안전 대체는 같은
원자를 사용하며, 전체 자연어 의미 정확도나 근거의 진실 자체를 보장하지 않는다.
"""
from copy import deepcopy
import re
from public_facts import (SPAN as _SPAN, TOPIC as _TOPIC, STATUS as _STATUS, UNKNOWN as _UNKNOWN,
    compact, clauses as _clauses, period_key as _period_key, period_claims,
    build_public_fact_view, people_authority, authoritative_values, canonical_status,
    status_claims, received_reports, unquoted_text)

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
    return {'schema':'protected_answer_facts.v3','required_periods':periods,'required_public_quotes':quotes,
      'protected_event_topics':sorted(requested),
      'unestablished_simultaneity':relation_unknown,
      'unestablished_simultaneity_question':bool(_RELATION.search(question) and relation_unknown),
      'missing_people_status':people_authority(view),'confirmed_report_receipts':view['confirmed_reports'],
      'question_mentions_missing_people':bool(re.search(_TOPIC['missing'],question)),
      'speaker_perspective':{'name':profile.get('name') or payload.get('npc_name') or '',
        'directly_known_topics':[x for x in known if re.search(r'가사|노래|이야기|기억',x)],'failure_is_not_knowledge_loss':True},
      'canonical_facts':view,'scope':'bounded_canonical_event_period_people_state_report_receipt_and_npc_role',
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
    return {'status':'rejected' if issues else 'passed','issues':issues,'observed_period_bindings':observed,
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
