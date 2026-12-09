"""공개 시나리오 카드의 후속 장면을 별도 출력 어댑터로 연결합니다.

팀의 game/* 파일과 전달받은 Content는 수정하지 않습니다. extend_campaign이
복사한 정의에 이동·조사·귀환·결말을 추가하고, CampaignProgressionMixin은
원본 엔진의 판정·피해·전투·시간 처리를 호출해 특수 진행만 연결합니다.
근거: drowned-bell_scenario.pdf 15~34쪽 / game/data/cards.json.
"""
from copy import deepcopy

from game.events import Event


EXTENSION_VERSION = "campaign-continuation-20261207"


def _all(*conditions):
    return {"all": list(conditions)}


def _not_var(name):
    return {"not": {"var": name}}


def _var(name, value=True):
    return {"var": name, "value": value}


def _flag(name):
    return {"flag": name}


def extend_campaign(content):
    """한 게임 전용 Content 복사본에 원문 기반 후속 정의를 붙여 반환합니다."""
    if getattr(content, "campaign_extension_version", None) == EXTENSION_VERSION:
        return deepcopy(content)
    c = deepcopy(content)
    c.campaign_extension_version = EXTENSION_VERSION
    scenes = {n: {"scene": n, "title": title, "status": "playable", "rooms": {}, "choices": []}
              for n, title in [(3, "침수된 수도원 회랑"), (4, "필사실"),
                               (5, "종실과 수문"), (6, "종루와 마지막 선택")]}

    def room(identifier, scene, exits, *, source, **extra):
        row = {"name": c.room_names[identifier], "scene": scene, "exits": exits,
               "source": {"type": "output_adaptation", "cards": source}, **extra}
        scenes[scene]["rooms"][identifier] = row
        c.rooms[identifier] = row
        return row

    def choice(identifier, location, label, source, *, effects=None, **extra):
        row = {"id": identifier, "room": location, "label": label, "actor": "any",
               "source": {"type": "output_adaptation", "cards": source}, **extra}
        if effects is not None:
            row["effects"] = effects
        if identifier in c.choices:
            raise ValueError("추가 행동 ID 중복: " + identifier)
        c.choices[identifier] = row
        c._room_choices.setdefault(location, []).append(row)
        if location in c.rooms and c.rooms[location]["scene"] in scenes:
            scenes[c.rooms[location]["scene"]]["choices"].append(row)
        return row

    def clue(identifier, source_id, text, location, *, flag="", after=None):
        source = c.cards[source_id]
        c.cards[identifier] = {"id": identifier, "scene_id": source["scene_id"],
            "reveal_after": source["reveal_after"] if after is None else after,
            "owner": "all", "kind": "clue", "req_flag": flag,
            "room": location, "label": "단서", "text": text, "player_text": text,
            "gm_only_text": "", "source": {"type": "source_disclosure", "card_id": source_id}}
        return identifier

    # 실제로 연결된 길만 등록합니다. 보급 통로의 무너진 끝은 지상 지름길이 아닙니다.
    room("cloister_entry", 3, ["shaft_lower", "cloister_mid"], source=["scn-s3-desc"])
    room("cloister_mid", 3, ["cloister_entry", "cloister_bodies", "scriptorium_door", "infirmary", "monk_cells"],
         source=["scn-s3-desc", "scn-q2-check-door", "scn-v8-cells-desc"],
         exit_requires={"infirmary": {"flag": "opened_infirmary"},
                        "scriptorium_door": {"any": [{"flag": "ooze_noticed"}, {"var": "ooze_avoided"}, {"var": "ooze_resolved"}]}})
    crossing = [{"requires": _not_var("roof_crossed"),
                 "effects": [{"trap": "collapsing_roof"}, _var("roof_crossed")]}]
    room("cloister_bodies", 3, ["cloister_mid"], source=["scn-s3-clue-bodies"], on_enter=deepcopy(crossing))
    room("infirmary", 3, ["cloister_mid", "infirmary_inner"], source=["scn-q2-desc-infirmary"],
         rest="long", exit_requires={
             "cloister_mid": {"not": {"condition": "in_pit"}},
             "infirmary_inner": _all({"var": "infirmary_path_safe"}, {"not": {"condition": "in_pit"}})})
    room("infirmary_inner", 3, ["infirmary", "quarry_passage"], source=["scn-v8-ward-desc"],
         exit_requires={"quarry_passage": {"var": "quarry_door_found"}})
    room("quarry_passage", 3, ["infirmary_inner"], source=["scn-v8-quarry-desc"])
    room("monk_cells", 3, ["cloister_mid"], source=["scn-v8-cells-desc"])
    room("scriptorium_door", 3, ["cloister_mid", "scriptorium_hall"], source=["scn-s3-clue-door"],
         exit_requires={"scriptorium_hall": {"var": "scriptorium_open"}}, on_enter=deepcopy(crossing))
    room("scriptorium_hall", 4, ["scriptorium_door", "scriptorium_desks", "armor_corner", "scriptorium_shelves"],
         source=["scn-s4-desc", "scn-g-hall-paths"],
         on_enter=[{"effects": [{"level_up": 2}, {"show": "scn-g-hall-paths"}]}])
    room("scriptorium_desks", 4, ["scriptorium_hall"], source=["scn-q3-check-rota"])
    room("armor_corner", 4, ["scriptorium_hall"], source=["scn-g-armor-records"])
    room("scriptorium_shelves", 4, ["scriptorium_hall", "stairs_down"], source=["scn-g-shelves-more"])
    room("stairs_down", 4, ["scriptorium_shelves", "bell_chamber"], source=["scn-s4-clue-route"], rest="short")
    room("bell_chamber", 5, ["stairs_down", "bell_underside", "sluice_works", "belfry_stair"],
         source=["scn-s5-desc"], on_enter=[{"effects": [_var("bell_chamber_reached")]}])
    room("bell_underside", 5, ["bell_chamber", "bell_tongue"], source=["scn-s5-desc-underside"])
    room("bell_tongue", 5, ["bell_underside"], source=["scn-v8-tongue-desc"])
    room("sluice_works", 5, ["bell_chamber"], source=["scn-g-sluice-desc"])
    room("belfry_stair", 6, ["bell_chamber", "belfry_platform"], source=["scn-s6-desc-stair"],
         on_enter=[{"effects": [{"level_up": 3}, {"show": "scn-s6-clue-stair-wall"}, {"show": "scn-v8-specter-toll"}]}])
    room("belfry_platform", 6, ["belfry_stair"], source=["scn-s6-desc"])

    # 공개 카드의 판정 결과는 해당 판정 전에는 보이지 않게 나눕니다.
    c.card_views["scn-s3-clue-bodies"] = {"parts": [{"match": "폐에 물", "when": {"var": "bodies_examined"}}]}
    identity = clue("ext-clue-missing-identities", "scn-s3-secret-villagers",
        "토브의 허리띠 버클에는 채석장 각인이 있다. 리나의 손목에는 땋은 끈이, 가렌의 앞치마에는 땜납 막대가 남아 있다. 소지품을 대조해 회랑의 시신이 토브·리나·가렌임을 확인했다.",
        "cloister_bodies", flag="identified_missing")
    sluice = clue("ext-clue-sluice-operation", "scn-s5-secret-sluice", c.cards["scn-s5-secret-sluice"]["text"], "sluice_works")
    breach = clue("ext-clue-sluice-breach", "scn-s5-secret-halvik-truth",
        "수문 바깥쪽 벽의 구멍에는 바깥에서 안으로 파고든 곡괭이 자국이 남아 있다. 물이 들어온 경로다.", "sluice_works")
    voice = clue("ext-clue-living-voice", "scn-s6-secret-voice", c.cards["scn-s6-secret-voice"]["text"], "belfry_platform", flag="knows_living_voice")
    c.items.update({
        "wax_earplugs": {"name": "밀랍 귀마개", "quest": True, "source_card": "scn-q2-clue-loot"},
        "tinkers_tools": {"name": "가렌의 땜장이 도구", "quest": True, "source_card": "scn-q6-clue-garen"},
        "infirmary_key": {"name": "약품실 열쇠", "quest": True, "source_card": "scn-v8-zombie-monk"},
        "cloak_protection": {"name": "보호의 망토 (Cloak of Protection)", "magic": True,
                             "attunement_required": True, "source_card": "scn-e-reward-drain"},
    })
    answered = deepcopy(c.encounters["ending2_hold"])
    answered.update(name="수문 복구: 그림자", room="sluice_works")
    answered["monsters"] = [row for row in answered["monsters"] if row["monster"] != "specter"]
    c.encounters["extension_ending2_answered"] = answered
    # 물을 빼는 동안 양쪽 기어를 잡는 실제 위치를 기록합니다.
    c.encounters["ending2_hold"]["room"] = "sluice_works"
    # 저장 파일은 공개한 카드의 ID와 원문을 대조합니다. 공개 시점에 정의를
    # 동적으로 만들면 새 Content로 복원할 수 없으므로 신뢰 원문에서 미리
    # 등록하고, 실제 열람 여부만 flags/shown으로 관리합니다.
    public_sources = ["scn-v8-diary-last", "scn-s6-ending-toll", "scn-s6-ending-drain", "scn-s6-ending-flee",
                      "scn-e-reward-toll", "scn-e-reward-drain", "scn-e-reward-flee",
                      "scn-q3-ending-rota", "scn-q9-ending-pledge"]
    for source_id in public_sources:
        public = deepcopy(c.cards[source_id])
        public.update(id="ext-public-" + source_id, owner="all", player_text=public["text"],
                      gm_only_text="", kind="clue", label="단서",
                      source={"type": "source_disclosure", "card_id": source_id})
        if source_id in {"scn-s6-ending-toll", "scn-q3-ending-rota", "scn-q9-ending-pledge"}:
            public["req_flag"] = "ending_toll"
        elif source_id.startswith("scn-s6-ending-"):
            public["req_flag"] = "ending_" + source_id.rsplit("-", 1)[1]
        c.cards[public["id"]] = public

    choice("ext_cloister_listen", "cloister_entry", "회랑의 물소리와 발소리를 살핀다", ["scn-g-cloister-echo"],
           once=True, effects=[{"show": "scn-g-cloister-echo"}])
    choice("ext_roof_inspect", "cloister_mid", "천장과 바닥의 철사를 살핀다", ["scn-g-roof-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 11}, once=True,
           success=[_var("roof_trap_seen"), {"say": "삭은 천장 받침과 연결된 가는 철사를 찾아냈다."}],
           failure=[{"say": "물 위로 드러난 부분에서는 철사를 찾아내지 못했다."}])
    choice("ext_roof_avoid", "cloister_mid", "발견한 철사를 피해 안전한 쪽으로 건넌다", ["scn-g-roof-trap"],
           once=True, requires={"var": "roof_trap_seen"}, effects=[{"disarm_trap": "collapsing_roof"}, _var("roof_crossed")])
    choice("ext_ooze_notice", "cloister_mid", "탁한 물속의 움직임을 살핀다", ["scn-s3-monster-ooze"],
           check={"ability": "wis", "skill": "perception", "dc": 15}, once=True,
           success=[_flag("ooze_noticed"), {"say": "물과 다른 회색 덩어리가 느릿하게 움직인다. 물 밖의 높은 쪽으로 거리를 벌릴 수 있다."}],
           failure=[{"combat": "ooze", "on_retreat": [_var("ooze_avoided")], "on_victory": [_var("ooze_resolved")]}])
    choice("ext_infirmary_find", "cloister_mid", "서쪽 이끼 벽에서 문을 찾는다", ["scn-q2-check-door"],
           check={"ability": "wis", "skill": "perception", "dc": 13}, once=True,
           success=[_var("infirmary_door_seen"), {"say": "이끼 뒤에 잠긴 약품실 문이 있다."}],
           failure=[{"say": "이끼가 두꺼워 문 경계를 찾지 못했다."}])
    for identifier, label, chk in [
        ("ext_infirmary_force", "약품실 문을 어깨로 밀어 연다", {"ability": "str", "skill": "athletics", "dc": 15}),
        ("ext_infirmary_pick", "도둑 도구로 약품실 문을 연다", {"ability": "dex", "tool": "thieves_tools", "dc": 15})]:
        choice(identifier, "cloister_mid", label, ["scn-q2-check-door"],
               requires={"var": "infirmary_door_seen"}, check=chk, once=True,
               success=[_flag("opened_infirmary")], failure=[{"say": "잠긴 문이 열리지 않는다."}])
    choice("ext_infirmary_key", "cloister_mid", "관리인의 열쇠로 약품실 문을 연다", ["scn-q2-check-door", "scn-v8-zombie-monk"],
           once=True, requires={"item": "infirmary_key"}, effects=[_flag("opened_infirmary")])
    choice("ext_bodies_inspect", "cloister_bodies", "시신의 옷과 소지품을 확인한다", ["scn-s3-clue-bodies", "scn-s3-secret-villagers"],
           once=True, effects=[{"show": "scn-s3-clue-bodies"}, _flag("identified_missing"), {"show": identity}, _var("family_whereabouts_confirmed")])
    choice("ext_bodies_medicine", "cloister_bodies", "시신에 익사의 흔적이 있는지 살핀다", ["scn-s3-clue-bodies"],
           check={"ability": "wis", "skill": "medicine", "dc": 10}, once=True,
           success=[_var("bodies_examined"), {"say": "폐에 물이 없다. 익사한 것이 아님을 확인했다."}],
           failure=[{"say": "사인을 단정할 만큼 확인하지 못했다."}])
    choice("ext_garen_tools", "cloister_bodies", "가렌의 도구 두루마리를 가져간다", ["scn-q6-clue-garen"], once=True,
           requires={"flag": "identified_missing"}, effects=[{"show": "scn-q6-clue-garen"}, {"give": "tinkers_tools"}, _flag("took_garen_tools")])
    choice("ext_body_wounds", "cloister_bodies", "시신의 상처를 전장의 상처와 비교한다", ["scn-s3-clue-wounds"],
           actor="cls:fighter", once=True, effects=[{"show": "scn-s3-clue-wounds"}])
    choice("ext_body_tools", "cloister_bodies", "물속에 버려진 공구의 각인을 살핀다", ["scn-s3-clue-tools"],
           actor="cls:rogue", once=True, effects=[{"show": "scn-s3-clue-tools"}, _var("halvik_tool_evidence")])
    choice("ext_pit_inspect", "infirmary", "약품실 문턱과 바닥을 살핀다", ["scn-g-pit-trap"],
           requires={"not": {"condition": "in_pit"}},
           check={"ability": "int", "skill": "investigation", "dc": 15}, once=True,
           success=[_var("pit_seen"), {"say": "주변 바닥처럼 꾸민 구덩이 뚜껑을 발견했다."}],
           failure=[{"say": "바닥의 차이를 알아내지 못했다."}])
    choice("ext_pit_secure", "infirmary", "쐐기로 바닥 뚜껑을 고정한다", ["scn-g-pit-trap"], once=True,
           requires=_all({"item": "iron_spikes"}, {"not": {"condition": "in_pit"}}),
           effects=[{"disarm_trap": "hidden_pit"}, _var("infirmary_path_safe")])
    choice("ext_pit_cross", "infirmary", "확인한 구덩이를 피해 안쪽으로 건넌다", ["scn-g-pit-trap"], once=True,
           requires=_all({"var": "pit_seen"}, {"not": {"condition": "in_pit"}}),
           effects=[_var("infirmary_path_safe")])
    choice("ext_pit_step", "infirmary", "바닥을 밟고 안쪽으로 건넌다", ["scn-g-pit-trap"],
           requires=_all(_not_var("infirmary_path_safe"), {"not": {"condition": "in_pit"}}),
           effects=[{"trap": "hidden_pit"}])
    choice("ext_pit_assess", "infirmary", "구덩이 벽과 위쪽 출구를 살핀다", ["scn-g-pit-trap"],
           requires={"condition": "in_pit"},
           effects=[{"say": "입구는 10피트 위에 있고 벽은 매끈하다. 올라가려면 밧줄이나 등반 도구가 필요하다."}])
    choice("ext_pit_escape", "infirmary", "밧줄이나 등반 도구로 구덩이에서 나온다", ["scn-g-pit-trap"],
           requires=_all({"condition": "in_pit"}, {"any": [{"item": "rope"}, {"item": "climbing_gear"}]}),
           effects=[{"remove_condition": "in_pit"}, _var("infirmary_path_safe")])
    choice("ext_infirmary_loot", "infirmary_inner", "마른 선반의 치료 물품을 챙긴다", ["scn-q2-clue-loot", "scn-g-antitoxin"], once=True,
           effects=[{"show": "scn-q2-clue-loot"}, {"give": "potion_healing", "n": 2}, {"give": "wax_earplugs", "n": 4},
                    _flag("got_wax_plugs"), {"show": "scn-g-antitoxin"}, {"give": "antitoxin", "n": 2}])
    choice("ext_infirmary_rest", "infirmary", "문을 닫고 마른 약품실에서 긴 휴식을 한다", ["scn-h-rest-infirmary"],
           requires={"not": {"condition": "in_pit"}}, effects=[{"long_rest": {"cost_cp_per_person": 0}}])
    choice("ext_quarry_find", "infirmary_inner", "선반 뒤 벽의 이중 구조를 살핀다", ["scn-v8-quarry-door"],
           check={"ability": "wis", "skill": "perception", "dc": 13}, once=True,
           success=[_var("quarry_door_found")], failure=[{"say": "벽의 이음새를 찾아내지 못했다."}])
    choice("ext_quarry_records", "quarry_passage", "보급 상자와 위로 이어진 줄을 살핀다", ["scn-v8-quarry-crates", "scn-v8-quarry-cord"], once=True,
           effects=[{"show": "scn-v8-quarry-crates"}, {"show": "scn-v8-quarry-cord"}])
    choice("ext_quarry_collapse", "quarry_passage", "위쪽 통로의 무너진 바위를 조사한다", ["scn-v8-quarry-collapse"],
           check={"ability": "wis", "skill": "perception", "dc": 12}, once=True,
           success=[{"say": "암석은 안쪽에서 바깥쪽으로 밀려 무너졌다. 마을로 나갈 수 있는 길은 아니다."}],
           failure=[{"say": "바위가 통로를 막아 더 올라갈 수 없다."}])
    choice("ext_cells_relics", "monk_cells", "목찰과 남겨진 유품을 살핀다", ["scn-v8-cells-relics", "scn-v8-cells-tally"], once=True,
           effects=[{"show": "scn-v8-cells-relics"}, {"show": "scn-v8-cells-tally"}])
    choice("ext_cells_keeper", "monk_cells", "움직이는 수도사에게 접근한다", ["scn-v8-zombie-monk"],
           requires=_not_var("monk_zombies_resolved"), effects=[{"combat": "zombies", "on_victory": [_var("monk_zombies_resolved"), {"give": "infirmary_key"}]}])
    for identifier, label, chk in [
        ("ext_scriptorium_force", "필사실 문을 힘으로 밀어 연다", {"ability": "str", "skill": "athletics", "dc": 15}),
        ("ext_scriptorium_pick", "도둑 도구로 필사실 빗장을 들어 올린다", {"ability": "dex", "tool": "thieves_tools", "dc": 13})]:
        choice(identifier, "scriptorium_door", label, ["scn-s3-clue-door"], check=chk, path=True,
               success=[_var("scriptorium_open")], failure=[{"say": "빗장이 풀리지 않았다. 문과 쪽창을 다시 확인할 수 있다."}])
    choice("ext_scriptorium_cord", "scriptorium_door", "쪽창으로 늘어진 빗장 줄을 당겨 본다", ["scn-s3-clue-door"],
           once=True, effects=[_var("scriptorium_open"), {"say": "쪽창으로 나온 빗장 줄을 당겨 문을 열었다."}])
    choice("ext_net_notice", "scriptorium_hall", "책상 쪽 철사와 머리 위를 살핀다", ["scn-g-net-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 11}, once=True,
           success=[{"disarm_trap": "falling_net"}, {"say": "철사와 매달린 그물을 찾아 피해 갈 수 있게 했다."}],
           failure=[{"say": "책상 쪽의 철사를 찾지 못했다."}])
    choice("ext_net_escape", "scriptorium_desks", "포박한 그물을 힘으로 벗어난다", ["scn-g-net-trap"],
           requires={"condition": "restrained"}, check={"ability": "str", "skill": "athletics", "dc": 10}, path=True,
           success=[{"remove_condition": "restrained"}], failure=[{"say": "그물이 아직 몸을 묶고 있다."}])
    choice("ext_rota_find", "scriptorium_desks", "서랍의 이중 바닥을 살핀다", ["scn-q3-check-rota", "scn-q4-payoff-lullaby"],
           check={"ability": "int", "skill": "investigation", "dc": 13}, once=True,
           success=[_flag("found_rota"), {"show": "scn-q3-clue-rota"}],
           failure=[{"say": "서랍 아래에서 더 찾지 못했다."}])
    choice("ext_armor_inspect", "armor_corner", "갑옷 발치의 교대 당번 일지를 읽는다", ["scn-g-armor-records"],
           once=True, effects=[{"show": "scn-g-armor-records"}, _var("armor_ritual_seen")])
    choice("ext_armor_ritual", "armor_corner", "기록을 내려놓고 교대 의식의 동작을 취한다", ["scn-q7-check-armor-ritual"],
           requires={"var": "armor_ritual_seen"}, check={"ability": "int", "skill": "history", "dc": 13}, once=True,
           success=[_flag("armor_calmed"), _flag("armor_resolved"), {"say": "갑옷이 천천히 무릎을 꿇고 움직임을 멈춘다."}],
           failure=[{"combat": "armor", "on_victory": [_flag("armor_resolved")], "on_peace": [_flag("armor_resolved")]}])
    choice("ext_ledger_read", "scriptorium_shelves", "살아남은 장부와 평면도를 읽는다", ["scn-s4-clue-ledger", "scn-g-shelves-more"],
           once=True, effects=[{"show": "scn-s4-clue-ledger"}, {"show": "scn-g-shelves-more"}])
    choice("ext_diary_find", "scriptorium_shelves", "서가 아래 밀랍 병을 찾는다", ["scn-v8-diary-find"],
           check={"ability": "int", "skill": "investigation", "dc": 12}, once=True,
           success=[_flag("found_monk_diary"), {"show": "scn-v8-diary-first"}], failure=[{"say": "서가 아래에서 병을 찾지 못했다."}])
    choice("ext_bell_pattern", "stairs_down", "종소리의 박자를 세어 본다", ["scn-v8-sos-pattern"],
           check={"ability": "wis", "skill": "perception", "dc": 12}, once=True,
           success=[_var("sos_pattern_noticed"), {"say": "세 번, 쉼, 세 번의 박자가 되풀이된다."}], failure=[{"say": "박자가 아직 불규칙하게 들린다."}])
    choice("ext_bell_inspect", "bell_underside", "종의 아가리와 사슬을 살핀다", ["scn-s5-clue-bell"],
           once=True, effects=[{"show": "scn-s5-clue-bell"}, {"show": "scn-s5-clue-chain"}])
    choice("ext_shadow_avoid", "bell_chamber", "빛을 끄고 그림자와 거리를 벌린다", ["scn-s5-monster-shadows"],
           effects=[_var("shadows_hidden"), {"say": "빛이 꺼지자 물 위의 그림자들이 어둠 속으로 숨는다."}])
    choice("ext_shadow_fight", "bell_chamber", "다가오는 그림자들과 맞선다", ["scn-s5-monster-shadows"],
           requires=_not_var("shadows_resolved"), effects=[{"combat": "shadows", "on_victory": [_var("shadows_resolved")], "on_avoid": [_var("shadows_hidden")]}])
    choice("ext_doll_call", "bell_chamber", "리나의 이름을 부르며 인형을 보여 준다", ["scn-q1-payoff-doll"],
           requires=_all({"flag": "identified_missing"}, {"item": "rina_doll"}),
           effects=[{"show": "scn-q1-payoff-doll"}, _var("rina_shadow_paused")])
    choice("ext_last_pages", "bell_tongue", "문어를 피해 밀랍 병을 가져온다", ["scn-v8-lastpages-find"],
           check={"ability": "dex", "skill": "stealth", "dc": 14}, once=True,
           success=[_flag("found_last_pages")], failure=[{"combat": "octopus", "on_victory": [_flag("found_last_pages")]}])
    choice("ext_sluice_inspect", "sluice_works", "두 기어와 물이 들어오는 구멍을 조사한다", ["scn-s5-secret-sluice", "scn-s5-secret-halvik-truth"],
           once=True, effects=[{"show": sluice}, {"show": breach}, _var("sluice_understood"), _var("halvik_breach_evidence")])
    choice("ext_darts_notice", "sluice_works", "기어 사이 압력판과 벽의 구멍을 살핀다", ["scn-g-darts-trap"],
           check={"ability": "wis", "skill": "perception", "dc": 15}, once=True,
           success=[_var("darts_seen")], failure=[{"say": "기어 사이에서 장치를 찾아내지 못했다."}])
    choice("ext_darts_secure", "sluice_works", "쐐기로 압력판을 고정한다", ["scn-g-darts-trap"], once=True,
           requires=_all({"var": "darts_seen"}, {"item": "iron_spikes"}), effects=[{"disarm_trap": "poisoned_darts"}])
    choice("ext_gears_service", "sluice_works", "가렌의 도구로 녹슨 기어를 손본다", ["scn-q6-payoff-gears"],
           requires={"flag": "took_garen_tools"}, check={"ability": "dex", "dc": 12}, once=True,
           success=[_var("gears_serviced"), {"say": "녹슨 이를 갈고 기름을 먹여 기어가 부드러워졌다. 동시에 돌리는 조건은 그대로다."}],
           failure=[{"say": "기어가 아직 뻣뻣하다."}])
    choice("ext_earplugs_wear", "bell_chamber", "밀랍 귀마개를 낀다", ["scn-q2-payoff-plugs"],
           requires={"item": "wax_earplugs"}, effects=[_var("wax_plugs_worn")])
    choice("ext_stair_ascent", "belfry_stair", "사슬을 붙잡고 종루 단으로 오른다", ["scn-s6-check-stair-pull"],
           effects=[_var("extension_stair_attempt")])
    choice("ext_final_inspect", "belfry_platform", "타종 장치와 남은 교대 기록을 살핀다", ["scn-s6-secret-voice"], once=True,
           effects=[_flag("knows_living_voice"), {"show": voice}])
    choice("ext_wait_halvik", "belfry_platform", "단의 입구를 살피며 잠시 기다린다", ["scn-s6-npc-halvik-arrives"],
           requires=_not_var("halvik_arrived"), effects=[{"say": "계단 아래의 발소리에 귀를 기울인다."}])
    choice("ext_confront_halvik", "belfry_platform", "지금까지 확인한 증거를 할빅에게 내민다", ["scn-q8-check-confront"],
           target_npc="할빅", interaction="talk",
           requires=_all({"var": "halvik_arrived"}, _not_var("halvik_confessed")), effects=[_var("extension_confront_attempt")])
    choice("ext_answer_call", "belfry_platform", "일지의 마지막 기록을 보여 주고 응답을 부탁한다", ["scn-v8-halvik-neglect", "scn-v8-ending-answer"],
           target_npc="할빅", interaction="talk",
           once=True, requires=_all({"var": "halvik_arrived"}, {"flag": "found_last_pages"}),
           effects=[_flag("answered_the_call"), _flag("halvik_confessed"), _var("halvik_confessed"),
                    {"say": "할빅이 이름을 부른다. ‘칼릭, 내가 왔소. 밧줄을 내리지 못했소.’ 응답을 받은 망령이 타종을 멈춘다."}])
    choice("ext_ending_toll_self", "belfry_platform", "단에 남아 종을 치며 목소리를 겹친다", ["scn-s6-ending-toll"],
           once=True, requires={"flag": "knows_living_voice"}, effects=[_var("extension_ending_toll", "player")])
    choice("ext_ending_toll_halvik", "belfry_platform", "할빅에게 첫 당번을 맡기고 교대를 약속한다", ["scn-s6-ending-toll", "scn-q3-ending-rota"],
           target_npc="할빅", interaction="talk",
           once=True, requires=_all({"flag": "knows_living_voice"}, {"var": "halvik_arrived"},
                                   {"any": [{"var": "halvik_confessed"}, {"flag": "found_rota"}]}),
           effects=[_var("extension_ending_toll", "halvik")])
    choice("ext_ending_toll_sera", "belfry_platform", "세라의 서약을 받아 마을의 교대를 시작한다", ["scn-q9-ending-pledge"],
           target_npc="세라", interaction="talk",
           once=True, requires=_all({"flag": "knows_living_voice"}, {"flag": "sera_pledge"}),
           effects=[_var("extension_ending_toll", "sera")])
    choice("ext_ending_drain", "sluice_works", "갑옷과 양쪽 기어를 동시에 돌려 수문 복구를 시작한다", ["scn-s5-secret-sluice", "scn-q7-payoff-armor", "scn-s6-ending-drain"],
           requires=_all({"var": "sluice_understood"}, {"flag": "armor_calmed"}, {"flag": "knows_living_voice"}),
           effects=[_var("extension_drain_attempt")])
    choice("ext_ending_flee", "belfry_platform", "봉인 복구를 포기하고 지상으로 돌아간다", ["scn-s6-ending-flee"],
           once=True, effects=[_var("extension_ending_flee")])
    choice("ext_report_family", "village_square", "확인한 가족의 생사와 소지품을 세라에게 전한다", ["scn-s3-secret-villagers", "scn-q1-npc-sera"],
           target_npc="세라", interaction="talk", operation="report", report_topic="family_fate",
           report_facts={"deaths_confirmed": ["토브", "리나"], "family_search_completed": True},
           once=True, requires=_all({"flag": "identified_missing"}, {"var": "sera_help_accepted"}),
           effects=[_var("family_search_resolved"), _var("family_search_reported"),
                    {"say": "시신의 소지품을 대조해 토브와 리나의 사망을 확인했다는 사실을 세라에게 전했다."}])
    choice("ext_sera_pledge", "village_square", "봉인을 지킬 교대 계획을 세라와 상의한다", ["scn-q9-npc-sera-arrives", "scn-q9-ending-pledge"],
           target_npc="세라", interaction="talk",
           once=True, requires=_all({"var": "family_search_resolved"}, {"flag": "knows_living_voice"}),
           effects=[_flag("sera_pledge"), {"say": "세라가 교대 약속에 응한다. ‘이 마을에서 한 사람씩 올라가겠어요. 내가 처음이 될게요.’"}])

    # 수색 완료와 초반 물길의 중간 보고를 분리합니다.
    for scene in c.scenes:
        quest = scene.get("quest_log", {}).get("family_search")
        if quest:
            quest["completed_when"] = {"var": "family_search_resolved"}
            quest["scope_note"] = "소지품으로 생사를 확인하고 세라에게 직접 전했을 때 수색 보고가 완료된다. 구출을 뜻하지 않는다."
    for number, scene in scenes.items():
        c.scene_titles[number] = scene["title"]
        c.scene_status[number] = "playable"
        c.scenes.append(scene)
    c._check_trap_refs()
    return c


class CampaignProgressionMixin:
    """원본 엔진에 없는 시나리오 연결만 보조합니다. 규칙 계산은 원본 함수를 씁니다."""

    def _enter(self, room_id):
        previous = self.s.room
        if (getattr(self.c, "campaign_extension_version", None)
                and previous == "belfry_stair" and room_id == "belfry_platform"
                and not getattr(self, "_campaign_stair_crossing", False)):
            # 지도 이동도 명시적인 등반 행동과 같은 판정을 거칩니다. 이 함수는
            # 원본 choose가 행동자·판정 방법을 검증한 뒤에만 호출합니다.
            return self._campaign_stair()
        events = super()._enter(room_id)
        if not getattr(self.c, "campaign_extension_version", None):
            return events
        if room_id == "bell_chamber" and "halvik_arrival_turns" not in self.s.vars:
            self.s.vars["halvik_arrival_turns"] = self.dice.die(4)
        if room_id == "cloister_mid" and previous != "cloister_bodies" and self.s.vars.get("shrieker_alerted"):
            self.s.vars["ooze_awake"] = True
        if room_id == "scriptorium_desks" and self.trap_active("falling_net"):
            events += self._trap("falling_net", self.hero)
        if room_id == "belfry_platform" and self.s.vars.get("halvik_arrived"):
            events += self._show("scn-s6-npc-halvik-arrives")
        if room_id == "belfry_platform" and "sera_pledge" in self.s.flags:
            events += self._show("scn-q9-npc-sera-arrives")
        if room_id == "bell_tongue" and "found_last_pages" in self.s.flags:
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        self._campaign_sync_people()
        if room_id in {"well_side", "village_square"} and self.s.vars.get("campaign_flee_pending"):
            events += self._campaign_finish("flee")
        return events

    def available_choices(self):
        if getattr(self.c, "campaign_extension_version", None):
            self._campaign_sync_people()
            rota = self.c.choices.get("ext_rota_find")
            if rota:
                rota["check"]["dc"] = 10 if "heard_lullaby" in self.s.flags else 13
        choices = super().available_choices()
        if (getattr(self.c, "campaign_extension_version", None)
                and "in_pit" in self.hero.conditions and not self.s.pending and not self.s.combat):
            # 상태를 제거하기 전에는 방 출구나 위쪽 바닥의 행동을 실행할 수 없습니다.
            # 회복 소모품과 구덩이 내부 조사·장비를 이용한 탈출은 계속 가능합니다.
            return [row for row in choices if row.id in {"ext_pit_assess", "ext_pit_escape"}
                    or row.id.startswith("use:")]
        return choices

    def choose(self, choice_id, actor_id=None, method_index=None):
        active = getattr(self.c, "campaign_extension_version", None)
        if not active:
            return super().choose(choice_id, actor_id, method_index)
        # 모든 부가 효과는 원본 choose의 ID·행동자·판정 방법 검증 뒤에만 생깁니다.
        # 통로의 함정도 원본 _enter가 처리하는 on_enter 효과로 정의했습니다.
        events = super().choose(choice_id, actor_id, method_index)
        if self.s.ended == "game_over":
            return events
        if self.s.vars.pop("extension_stair_attempt", False):
            events += self._campaign_stair()
        if self.s.vars.pop("extension_confront_attempt", False):
            events += self._campaign_confront()
        if self.s.vars.pop("extension_drain_attempt", False):
            events += self._campaign_drain()
        keeper = self.s.vars.pop("extension_ending_toll", None)
        if keeper:
            events += self._campaign_finish("toll", keeper)
        if self.s.vars.pop("extension_ending_flee", False):
            self.s.vars["campaign_flee_pending"] = True
            # 전체 경로를 순간이동하지 않습니다. 복귀 선택을 한 뒤 실제 출구와
            # 밧줄/암벽 조건을 따라 지상에 도착해야 포기 결말이 확정됩니다.
            events += self._enter("belfry_stair")
            events.append(Event("say", "복구를 포기하고 돌아가기로 했다. 올라온 길과 준비한 밧줄을 따라 지상으로 돌아가자."))
        if self.s.room == "bell_tongue" and "found_last_pages" in self.s.flags:
            # GM 전용 원문을 임의로 일반 검색에 풀지 않고, 병을 실제 회수했을 때만 공개합니다.
            events += self._campaign_source_disclosure("scn-v8-diary-last")
        if choice_id == "ext_infirmary_rest":
            for event in events:
                if event.kind == "rest":
                    event.text = event.text.replace("여관에서 하룻밤을 보냈다.", "문을 닫은 마른 약품실에서 긴 휴식을 마쳤다.")
        remaining = self.s.vars.get("halvik_arrival_turns")
        if remaining is not None and self.s.scene >= 5 and not self.s.vars.get("halvik_arrived") and not self.s.ended:
            remaining -= 1
            self.s.vars["halvik_arrival_turns"] = remaining
            if remaining <= 0 and self.npc_can_talk("scn-s1-npc-halvik"):
                self.s.vars["halvik_arrived"] = True
                self.s.shown.setdefault("scn-s1-npc-halvik", [self.hero.id])
                if self.s.room == "belfry_platform":
                    events += self._show("scn-s6-npc-halvik-arrives")
        self._campaign_sync_people()
        return events

    def _campaign_sync_people(self):
        """뒤따라온 사람만 현재 장소에 배치합니다. 다른 장소 사람의 원격 대화가 아닙니다."""
        halvik = self.c.cards.get("scn-s1-npc-halvik")
        if halvik:
            halvik["room"] = self.s.room if self.s.vars.get("halvik_arrived") else "halvik_house"
        sera = self.c.cards.get("scn-q1-npc-sera")
        if sera:
            sera["room"] = "belfry_platform" if "sera_pledge" in self.s.flags and self.s.room == "belfry_platform" else "village_square"

    def _campaign_source_disclosure(self, card_id):
        identifier = "ext-public-" + card_id
        if identifier not in self.c.cards:
            raise ValueError("등록되지 않은 비밀 공개 경로입니다: " + card_id)
        return self._show(identifier)

    def _campaign_stair(self):
        events = []
        # 한 번 등반에 성공해도 다음 등반이 안전해지는 것은 아닙니다. 원문상
        # 봉인을 복구해 종이 제 소리를 되찾았을 때에만 끌어당김이 사라집니다.
        self.s.vars["stair_ascent_safe"] = bool(self.s.vars.get("seal_restored"))
        if not self.s.vars["stair_ascent_safe"]:
            ok, event = self.roll_save(self.hero, "wis", 12, advantage=bool(self.s.vars.get("wax_plugs_worn")))
            events.append(event)
            if not ok:
                held, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": 10})
                events.append(check)
                if not held:
                    amount, rolls = self.dice.roll("2d6")
                    events += self._damage(self.hero, amount, "사슬 계단에서 20피트 낙하 2d6(" + "+".join(map(str, rolls)) + ")")
                    if not self.s.ended:
                        events += self._enter("bell_chamber")
                    return events
        self._campaign_stair_crossing = True
        try:
            return events + self._enter("belfry_platform")
        finally:
            self._campaign_stair_crossing = False

    def _campaign_confront(self):
        count = sum(bool(x) for x in [
            self.s.vars.get("halvik_body_evidence") or "hh_hands_alt" in self.s.done or "hh_hands" in self.s.done,
            self.s.vars.get("halvik_tool_evidence") or "scn-s3-clue-tools" in self.s.shown,
            self.s.vars.get("halvik_breach_evidence"),
        ])
        if not count:
            return [Event("say", "내밀 수 있는 증거를 아직 확인하지 못했다. 몸의 흔적·버려진 공구·수문의 구멍을 직접 조사해야 한다.")]
        events = []
        if count < 3:
            ok, check = self.roll_check(self.hero, {"ability": "cha", "skill": "persuasion", "dc": 15 if count == 1 else 12})
            events.append(check)
            if not ok:
                return events + [Event("say", "할빅이 입을 다문다. 더 확인한 증거가 있으면 다시 내밀 수 있다.")]
        self.s.vars["halvik_confessed"] = True
        self.s.flags.add("halvik_confessed")
        return events + self._show("scn-q8-npc-halvik-ally")

    def _campaign_drain(self):
        events = []
        if self.trap_active("poisoned_darts"):
            events += self._trap("poisoned_darts", self.hero)
            if self.s.ended:
                return events
        dc = 12 if self.s.vars.get("gears_serviced") else 15
        ok, check = self.roll_check(self.hero, {"ability": "str", "skill": "athletics", "dc": dc})
        events.append(check)
        # Animated Armor의 STR 14(+2), 원본 몬스터 자료의 해당 수정치만 사용합니다.
        modifier = self.c.monsters["animated_armor"]["saves"]["str"]
        rolled, rolls = self.dice.d20()
        ally_ok = rolled + modifier >= dc
        events.append(Event("check", f"갑옷의 기어 판정: d20 {rolled} {modifier:+d} = {rolled + modifier} vs DC {dc} → {'성공' if ally_ok else '실패'}",
                            {"actor": "campaign_armor_ally", "roll": rolled, "rolls": rolls,
                             "mod": modifier, "total": rolled + modifier, "dc": dc, "success": ally_ok, "source_card": "scn-q7-payoff-armor"}))
        if not (ok and ally_ok):
            return events + [Event("say", "두 기어가 함께 돌아가지 않아 수문 복구가 시작되지 않았다.")]
        self.s.vars["drain_started_at"] = self.s.minutes
        self.s.vars["drain_active"] = True
        encounter = "extension_ending2_answered" if "answered_the_call" in self.s.flags else "ending2_hold"
        return events + self.start_combat(encounter)

    def _hero_turn_start(self):
        if (getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                and self.s.combat and self.s.combat["round"] > 100):
            self.s.combat["round"] = 100
            return self._end_combat("avoid", "10분 동안 버텼다. 물이 빠지고 종이 제 소리를 되찾는다."), False
        return super()._hero_turn_start()

    def _end_combat(self, outcome, text=None):
        draining = bool(getattr(self.c, "campaign_extension_version", None) and self.s.vars.get("drain_active")
                        and self.s.combat and self.s.combat["enc"] in {"ending2_hold", "extension_ending2_answered"})
        events = super()._end_combat(outcome, text)
        if draining:
            self.s.vars["drain_active"] = False
            if outcome in {"victory", "avoid"} and not self.s.ended:
                elapsed = self.s.minutes - self.s.vars["drain_started_at"]
                events += self._pass_time(max(0, 10 - elapsed))
                events += self._campaign_finish("drain")
        return events

    def _campaign_finish(self, kind, keeper=None):
        if self.s.vars.get("campaign_finished"):
            return []
        events = []
        if kind == "flee" and self.s.room not in {"well_side", "village_square"}:
            raise ValueError("포기 결말은 실제 지상에 도착한 뒤에만 확정할 수 있습니다.")
        self.s.flags.add("ending_" + kind)
        self.s.vars.update(campaign_finished=True, campaign_ending=kind, seal_restored=kind != "flee")
        events += self._campaign_source_disclosure("scn-s6-ending-" + kind)
        if kind == "toll":
            self.s.vars["bell_keeper"] = keeper
            if "sera_pledge" in self.s.flags and keeper == "sera":
                events += self._campaign_source_disclosure("scn-q9-ending-pledge")
            elif "found_rota" in self.s.flags and keeper != "player":
                events += self._campaign_source_disclosure("scn-q3-ending-rota")
            events += self._apply([{"gold_cp": 10000}, {"inspiration": True}], self.hero)
            self.s.vars["inn_free_lodging"] = True
        elif kind == "drain":
            events += self._apply([{"gold_cp": 15000}, {"give": "cloak_protection"}], self.hero)
        events += self._campaign_source_disclosure("scn-e-reward-" + kind)
        self.s.ended = "campaign_" + kind
        events.append(Event("end", {"toll": "결말 · 살아 있는 목소리로 종을 잇다", "drain": "결말 · 수문을 복구하다", "flee": "결말 · 마을을 떠나다"}[kind],
                            {"ending": kind, "source_card": "scn-s6-ending-" + kind}))
        return events
