# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""게임 상태·인물·전투 정보를 화면용 HTML로 표시합니다."""


# ── interface_view ──
"""공개 게임 상태를 화면 알림과 실행 전 계획 표시로 정리합니다."""
from html import escape
import json


def notification_markup(game, session, discovery):
    """브라우저가 새 항목을 비교하도록 공개 ID·상태·수량만 전달합니다."""
    reader = getattr(game, "request_view", None)
    requests = reader() if callable(reader) else discovery.get("requests", [])
    packet = {"session": session,
              "quests": {str(row.get("request_id", row.get("id", index))): str(row.get("status", "offered"))
                         for index, row in enumerate(requests or []) if isinstance(row, dict)},
              "inventory": {str(key): count for key, count in game.engine.s.inventory.items()
                            if type(count) is int and count > 0},
              "learned": {str(row.get("id", index)): str(row.get("title", ""))
                          for index, row in enumerate(discovery.get("clues", [])) if isinstance(row, dict)}}
    return '<span class="game-interface-state" hidden data-game-interface="' + escape(
        json.dumps(packet, ensure_ascii=False, separators=(",", ":")), quote=True) + '"></span>'


def action_plan(game):
    reader = getattr(game, "action_plan_view", None)
    value = reader() if callable(reader) else None
    return value if isinstance(value, dict) and value.get("status") in {"planning", "ready", "stale"} else None


def _description(value):
    if isinstance(value, str):
        return value
    if isinstance(value, (tuple, list)):
        return " · ".join(filter(None, (_description(row) for row in value)))
    if isinstance(value, dict):
        return next((str(value[key]) for key in ("label", "text", "requirement", "name", "reason")
                     if isinstance(value.get(key), (str, int))), "")
    return ""


def plan_markup(plan):
    if not plan:
        return ""
    stale = plan.get("status") == "stale"
    lines = ['<section class="game-action-plan"><header><b>행동 계획</b><span>'
             + ("다시 확인 필요" if stale else "아직 실행하지 않았습니다") + '</span></header>',
             '<p class="action-plan-goal">' + escape(str(plan.get("goal") or "실행할 방법을 고르세요.")) + '</p>']
    if stale:
        lines.append('<p>게임 상태가 바뀌었습니다. 같은 행동을 다시 입력해 현재 가능한 방법을 확인하세요.</p>')
    for method in plan.get("methods", []):
        if not isinstance(method, dict):
            continue
        selected = method.get("id") == plan.get("selected_method_id")
        details = [_description(method.get("requirements")), _description(method.get("risk")),
                   _description(method.get("check"))]
        lines.append('<div class="action-plan-method' + (' selected' if selected else '') + '"><b>'
                     + escape(str(method.get("label") or "방법")) + '</b><small>'
                     + escape(" · ".join(filter(None, details)) or ("실행 조건 충족" if method.get("satisfied") else "준비 조건을 확인하세요."))
                     + '</small></div>')
    return "".join(lines) + '</section>'


# ── play_view ──
"""현재 게임 상태를 선택 카드·판정·전투 화면으로 표현합니다.

굴림·성공 여부·HP는 계산하지 않고 엔진의 정의와 확정 사건만 읽습니다.
인물·장소의 공개 여부는 gameplay.choices가 결정합니다.
"""
from html import escape
from pathlib import Path
from urllib.parse import quote


def discovery_data(game):
    """진행 연결부가 공개한 정보만 화면에 사용합니다."""
    reader = getattr(game, "discovery_view", None)
    if callable(reader):
        return reader()
    # 초기 준비·이전 저장 파일에서도 새 인물이나 경로를 임의로 노출하지 않습니다.
    locations = game.map_locations()
    people = [{**person, "here": location.get("current") is True,
               "room_id": location["id"], "room_name": location["name"]}
              for location in locations for person in location.get("npcs", [])]
    return {"current_room": {"id": game.engine.s.room,
                             "name": game.content.room_name(game.engine.s.room)},
            "people": people, "routes": locations, "actions": [], "objective": {}}


def discovery_samples(game, data=None):
    """클릭할 문구도 현재 공개 목록에서 만들고, 클릭 때 같은 목록을 다시 확인합니다."""
    data = discovery_data(game) if data is None else data
    routes = [["[이동] " + row["name"]] for row in data.get("routes", [])
              if not row.get("current") and row.get("reachable")]
    people = [[("[대화] " if row.get("here") and row.get("can_meet") else
                "[찾아가기] " if row.get("can_meet") else "[알게 된 인물] ")
               + row["name"] + (" · " + row.get("room_name", "") if row.get("room_name") else "")]
              for row in data.get("people", []) if row.get("can_meet")]
    return routes, people


def discovery_overview(game, data=None):
    """현재 장소·현장의 인물·현재 목표를 짧은 안내로 표시합니다."""
    data = discovery_data(game) if data is None else data
    here = [row["name"] for row in data.get("people", []) if row.get("here")]
    objective = data.get("objective") or {}
    goal = objective.get("summary") or objective.get("title") or "주변을 살피며 이야기를 이어가세요."
    if "requests" in data and not data["requests"]:
        goal = "눈앞의 인물과 이야기를 시작하세요."
    return ('<div class="discovery-overview"><span class="discovery-eyebrow">현재 주변</span>'
            '<b>' + escape(" · ".join(here) if here else "지금 대화할 인물이 없습니다") + '</b>'
            '<span class="discovery-goal">' + escape(goal) + '</span></div>')


def people_panel(game, data=None):
    """알게 된 인물의 공개 위치만 읽기 전용으로 표시합니다. 만남 실행은 별도 선택지입니다."""
    from views import _portrait_url
    rows = []
    data = discovery_data(game) if data is None else data
    for person in data.get("people", []):
        image = _portrait_url(person.get("name", ""), person.get("card_id"))
        portrait = '<img class="known-person-portrait" alt="" src="' + escape(image, quote=True) + '">' if image else ''
        where = "현재 장소에 있음" if person.get("here") else person.get("room_name") or "위치 미확인"
        state = "대화 가능" if person.get("here") and person.get("can_meet") else "알게 된 인물"
        rows.append('<article class="known-person">' + portrait + '<div><h3>'
                    + escape(str(person.get("name", "인물"))) + '</h3><p>' + escape(str(where))
                    + '</p><small>' + state + '</small></div></article>')
    return '<div class="known-people">' + (''.join(rows) or '<p class="empty-note">아직 만난 인물이 없습니다.</p>') + '</div>'


def discovery_actions(game, data=None):
    """실제 공개된 단서와 사건만 표시하며 인물 카드 전문을 다시 내보내지 않습니다."""
    data = discovery_data(game) if data is None else data
    clues = []
    for clue in data.get("clues", []):
        if not isinstance(clue, dict):
            continue
        title = str(clue.get("title") or "발견한 단서")
        text = clue.get("summary") or clue.get("text") or ""
        clues.append('<article class="clue-card"><h3>' + escape(title) + '</h3>'
                     + ('<p>' + escape(str(text)) + '</p>' if text else '') + '</article>')
    body = '<div class="clue-list">' + (''.join(clues) or '<p class="empty-note">아직 기록된 단서가 없습니다. 직접 듣거나 발견한 정보가 여기에 쌓입니다.</p>') + '</div>'
    # 행동 조건도 진행 연결부가 공개한 문장만 사용하며 내부 조건·카드 전문은 읽지 않습니다.
    rows = []
    for action in data.get("actions", []):
        requirements = action.get("requires")
        if isinstance(requirements, str):
            requirements = [requirements]
        elif not isinstance(requirements, (list, tuple)):
            # 진행 연결부의 bool은 조건 유무 표지입니다. 설명 목록처럼 순회하거나
            # True/False를 플레이어에게 출력하지 않고, 전달된 설명이 있을 때만 씁니다.
            requirements = []
        detail = " · ".join(str(value) for value in requirements if type(value) in (str, int, float))
        if isinstance(action.get("check"), str):
            detail = " · ".join(value for value in (detail, action["check"]) if value)
        rows.append('<div class="discovery-action"><b>' + escape(action.get("label", "행동"))
                    + '</b>' + ('<small>' + escape(detail) + '</small>' if detail else '') + '</div>')
    return body + '<details class="known-action-details"><summary>지금 가능한 행동과 조건</summary><div class="discovery-action-list">' + ("".join(rows) or '<p>진행 중인 선택을 먼저 마쳐 주세요.</p>') + '</div></details>'


def scene_background(game, data=None):
    """그림은 생성 문장이 아니라 엔진의 실제 장소와 현재 대화 상대에 연결합니다."""
    room = game.engine.s.room
    if room == "village_square":
        column, line, zone = 0, 0, "village"
    elif room in {"halvik_house", "halvik_study"}:
        column, line, zone = 1, 0, "house"
    elif room == "village_market":
        if data is None:
            reader = getattr(game, "discovery_view", None)
            shown_room = reader().get("current_room", {}).get("id", room) if callable(reader) else room
        else:
            shown_room = data.get("current_room", {}).get("id", room)
        in_inn = shown_room == "village_market:inn" or (shown_room == room and game.npc == "오단")
        column, line, zone = (0, 1, "inn") if in_inn else (2, 0, "forge")
    elif room == "well_side":
        opened = ("ws_open_well" in game.engine.s.done
                  or "well_entrance_known" in game.engine.s.flags)
        column, line, zone = (1, 1, "well") if opened else (0, 0, "village")
    elif room in {"shaft_upper", "ledge_60", "shaft_lower"}:
        column, line, zone = 2, 1, "shaft"
    else:
        column, line, zone = 0, 0, "unknown"
    folder = Path(__file__).resolve().parent / "assets/backgrounds"
    # 우물 안의 세 지점은 같은 좁은 우물 그림을 사용하며 이후 장소를 미리 보여주지 않습니다.
    background = folder / ("well-interior-v12.webp" if zone == "shaft" else "echo_town_scenes.webp")
    style = ""
    if background.is_file() and zone != "unknown":
        url = "./gradio_api/file=" + quote(background.as_posix(), safe="/:")
        placement = "background-size:cover;background-position:center" if zone == "shaft" else "background-position:" + str(column * 50) + "% " + str(line * 100) + "%"
        style = ' style="background-image:url(\'' + escape(url, quote=True) + '\');' + placement + '"'
    return '<div class="scene-art scene-' + zone + '"' + style + '></div><div class="scene-shade"></div>'


def action_entries(game):
    """현재 실행 가능한 행동에 표시용 분류와 판정 설명을 붙입니다."""
    rows = []
    if game.pending or game.engine.s.ended:
        return rows
    for choice in game.shown():
        if choice.id.startswith("npc:attack:"):
            continue  # 자유 입력의 공격 선언과 별도로, 기본 진행 카드는 탐사에 집중합니다.
        definition = game.content.choices.get(choice.id, {})
        tag = ("판정" if choice.check_text else "전투" if choice.id.startswith("cmb:") else
               "이동" if choice.id.startswith("move:") else
               "대화" if choice.id.startswith("talk:") or definition.get("interaction") == "talk" else "행동")
        if choice.id.startswith("meet:"):
            card = game.content.cards.get(choice.id[5:], {})
            tag = "대화" if card.get("room") == game.engine.s.room else "이동"
        title = choice.label.removeprefix("이동: ") if choice.id.startswith("move:") else choice.label
        rows.append({"id": choice.id, "label": f"[{tag}] {title}",
                     "detail": choice.check_text or ("선택 후 주사위를 굴립니다" if game._needs_roll(choice.id) else "")})
    # 추천된 실행 행동도 같은 카드로 보여 줍니다. 원본 선택지나 추천 목록은
    # 바꾸지 않고 표시 순서만 앞당겨, 다음 페이지에 숨은 추천이 생기지 않게 합니다.
    suggested = getattr(game, "suggestions", []) or []
    priority = {}
    for item in suggested[:3]:
        if isinstance(item, dict) and isinstance(item.get("action_id"), str):
            priority.setdefault(item["action_id"], len(priority))
    rows.sort(key=lambda row: priority.get(row["id"], len(priority)))
    return rows


def inventory_panel(game):
    """현재 휴대품만 작은 목록으로 표시합니다. 장착 장비는 캐릭터 탭에 둡니다."""
    rows = [(game.content.items[key]["name"], count)
            for key, count in game.engine.s.inventory.items() if count > 0]
    body = "".join(f'<div class="pack-row"><span>{escape(name)}</span><b>{count}</b></div>'
                   for name, count in rows)
    return '<div class="compact-pack">' + (body or '<p>가방이 비어 있습니다.</p>') + '</div>'


def dice_panel(game):
    """대기 판정·확정 굴림을 표시하고 개발자 지정 결과는 실제 주사위 값과 구분합니다."""
    pending = game.pending
    if pending:
        definition = game.content.choices.get(pending.get("choice"), {})
        check = definition.get("check")
        if pending.get("type") == "free_check":
            check = {"ability": pending["ability"], "dc": 15}
        details = escape(pending.get("check_text") or "선택한 행동을 실행합니다")
        target, formula = "행동 확인", "진행할 준비가 됐습니다"
        if check:
            actor = game.engine.s.member(pending.get("actor_id", game.engine.hero.id))
            selected = game.engine.selected_check(actor, check, pending.get("method_index"))
            bonus, name = game.engine.check_mod(actor, selected)
            target, formula = f"난이도 {selected['dc']}", f"d20 {bonus:+d} · {name}"
            details = "굴림 합계가 난이도 이상이면 성공합니다"
        elif pending.get("roll"):
            target, formula = "전투 판정", "선택한 공격·주문의 규칙을 적용합니다"
        return (f'<div class="dice-stage" aria-label="주사위 판정">'
                f'<div class="dice-glyph">{ "d20" if pending.get("roll") else "◆" }</div>'
                f'<div><div class="dice-eyebrow">{escape(target)}</div>'
                f'<h3>{escape(pending["label"])}</h3><b>{escape(formula)}</b><p>{details}</p></div></div>')
    records = (game.last_result or {}).get("public_event_records", [])
    candidates = [row for row in records if row.get("kind") == "check"
                 and isinstance(row.get("data"), dict)
                 and "roll" in row["data"] and ("success" in row["data"] or "hit" in row["data"])]
    roll = next((row for row in candidates if row["data"].get("side") != "enemy"),
                candidates[0] if candidates else None)
    if not roll:
        return ""
    data = roll["data"]
    success = data.get("success", data.get("hit")) is True
    result = "치명타" if data.get("crit") else "성공" if success else "실패"
    owner = "적의 굴림 · " if data.get("side") == "enemy" else ""
    override = (" · 개발자 결과 지정: " + ("성공" if success else "실패")
                if data.get("developer_override") else "")
    threshold = (f"난이도 {data['dc']}" if "dc" in data else f"방어도 {data['ac']}")
    return (f'<div class="dice-result {"success" if success else "failure"}">'
            f'<span class="dice-result-number">{escape(str(data["roll"]))}</span><div>'
            f'<b>{owner}{result}{override}</b><span>합계 {escape(str(data["total"]))} / {escape(threshold)}</span>'
            f'<small>{escape(roll["text"])}</small></div></div>')


def monster_portrait(enemy):
    """실제 몬스터 종류에 해당하는 작은 공용 그림 한 칸만 표시합니다."""
    # 768px WebP 한 장의 256px 칸 순서입니다. 이름이나 생성 문장으로 추측하지 않습니다.
    kinds = (
        "swarm_of_rats", "shrieker_fungus", "giant_crab",
        "gray_ooze", "zombie", "animated_armor",
        "shadow", "giant_octopus", "specter",
    )
    kind = enemy.get("kind")
    name = str(enemy.get("name") or "몬스터")
    atlas = Path(__file__).resolve().parent / "assets" / "monsters" / "encounter-monsters.webp"
    if kind not in kinds or not atlas.is_file():
        # 알 수 없는 종류나 누락된 파일을 다른 몬스터의 그림으로 대신하지 않습니다.
        return ('<span class="monster-portrait monster-portrait-fallback" role="img" '
                'aria-label="' + escape(name + " 이미지 없음", quote=True) + '">'
                '<span aria-hidden="true">이미지 없음</span></span>')
    index = kinds.index(kind)
    column, row = index % 3, index // 3
    url = "./gradio_api/file=" + quote(atlas.as_posix(), safe="/:")
    style = ("background-image:url('" + url + "');background-size:300% 300%;"
             + f"background-position:{column * 50}% {row * 50}%")
    return ('<span class="monster-portrait" role="img" aria-label="'
            + escape(name + " 모습", quote=True) + '" style="'
            + escape(style, quote=True) + '"></span>')


def encounter_panel(game):
    """전투의 차례 자원과 적의 실제 상태를 별도 전장 요약으로 만듭니다."""
    engine, combat = game.engine, game.engine.s.combat
    if not combat:
        return ""
    turn = combat.get("turn", {})
    # 같은 조우 안에서 쓰러진 대상도 남겨 명중 연출이 실제 대상에 연결되게 합니다.
    # 전투가 완전히 끝나면 위에서 빈 화면을 반환하며 이전 적을 새로 만들지 않습니다.
    roster = combat.get("enemies")
    current_enemies = roster.values() if isinstance(roster, dict) else engine.living_enemies()
    enemy_tokens = []
    for enemy in current_enemies:
        out = str(enemy.get("out") or "")
        wound = ({"dead": "쓰러짐", "fled": "달아남", "unconscious": "의식 없음"}.get(out, "전투에서 벗어남")
                 if out else engine.wound_text(enemy))
        token_class = "enemy-token is-out" if out else "enemy-token"
        maximum = max(1, int(enemy.get("hp_max") or 1))
        health = max(0, min(maximum, int(enemy.get("hp") or 0)))
        if out in {"dead", "unconscious"}:
            health = 0
        health_bar = ('<div class="enemy-health" role="progressbar" aria-label="'
                      + escape(enemy["name"] + " 체력", quote=True)
                      + f'" aria-valuemin="0" aria-valuemax="{maximum}" aria-valuenow="{health}">'
                      + f'<span style="width:{health / maximum * 100:.1f}%"></span></div>'
                      + f'<small class="enemy-health-value">체력 {health} / {maximum}</small>')
        enemy_tokens.append(
            '<div class="' + token_class + '" data-enemy-id="'
            + escape(str(enemy.get("id") or ""), quote=True) + '" data-enemy-kind="'
            + escape(str(enemy.get("kind") or ""), quote=True) + '" data-enemy-state="'
            + escape(out or "active", quote=True) + '">'
            + monster_portrait(enemy) + '<div class="enemy-caption"><b>'
            + escape(enemy["name"]) + '</b>' + health_bar + '<small>' + escape(wound) + '</small></div></div>')
    enemies = "".join(enemy_tokens)
    return (f'<div class="encounter-board"><div class="encounter-heading">'
            f'<b>{escape(game.content.encounters[combat["enc"]]["name"])}</b>'
            f'<span>{combat["round"]} 라운드 · 당신의 차례</span></div>'
            f'<div class="enemy-line">{enemies}</div>'
            f'<div class="turn-budget">행동 <b>{turn.get("action", 0)}</b>'
            f' · 보너스 행동 <b>{turn.get("bonus", 0)}</b>'
            f' · HP <b>{engine.hero.hp}/{engine.hero.max_hp}</b></div></div>')


def journey_panel(game, data=None):
    """공개·수락 사건으로 확인된 의뢰만 진행 중과 완료 이력으로 나눕니다."""
    data = discovery_data(game) if data is None else data
    reader = getattr(game, "request_view", None)
    requests = reader() if callable(reader) else data.get("requests", [])
    requests = requests if isinstance(requests, list) else []
    objective = data.get("objective") or {}
    active, completed = [], []
    states = {"offered": "부탁을 들음", "accepted": "진행 중", "completed": "완료"}
    for request in requests:
        if not isinstance(request, dict) or request.get("status") not in states:
            continue
        status = request["status"]
        issuer = request.get("issuer") or {}
        title = request.get("title") or issuer.get("name", "마을 사람") + "의 부탁"
        purpose = request.get("purpose") or ""
        card = '<article class="quest-card ' + status + '"><div class="quest-card-header"><h3>' + escape(str(title)) + '</h3><span>' + states[status] + '</span></div>'
        if issuer.get("name"):
            card += '<small>' + escape(str(issuer["name"])) + '</small>'
        if purpose:
            card += '<p>' + escape(str(purpose)) + '</p>'
        card += '</article>'
        (completed if status == "completed" else active).append(card)
    if requests:
        title = objective.get("title") or "현재 목표"
        next_step = objective.get("next_step") or objective.get("summary") or "주변에서 다음 단서를 찾아보세요."
    else:
        title, next_step = "이야기를 시작하세요", "눈앞의 인물에게 부탁의 내용을 들어보세요."
    top = '<article class="objective-card"><span>현재 목표</span><h2>' + escape(str(title)) + '</h2><p><b>다음 단계</b> ' + escape(str(next_step)) + '</p></article>'
    history = '<details class="quest-history"><summary>완료한 의뢰 ' + str(len(completed)) + '개</summary>' + (''.join(completed) or '<p class="empty-note">아직 완료한 의뢰가 없습니다.</p>') + '</details>'
    return top + '<div class="quest-list">' + (''.join(active) or '<p class="empty-note">진행 중인 의뢰가 없습니다.</p>') + '</div>' + history


# ── portrait_view ──
"""저장된 대화는 그대로 두고 채팅 화면용 초상화와 안전한 본문을 만듭니다."""
from html import escape
from pathlib import Path
from urllib.parse import quote

from response_guard import contains_han, _language_issue


PORTRAIT_DIR = Path(__file__).resolve().parent / "assets" / "portraits"
# 채팅·인물 목록용 256px WebP입니다. 원본 그림은 이전 배포본에 보관합니다.
PORTRAIT_FILES = {
    "세라": "sera.webp",
    "할빅": "halvik-v12.webp",
    "메라": "mera.webp",
    "그란": "gran-v12.webp",
    "오단": "odan-v12.webp",
}
PORTRAIT_CARD_FILES = {
    "scn-q1-npc-sera": "sera.webp",
    "scn-s1-npc-halvik": "halvik-v12.webp",
    "scn-s1-npc-mera": "mera.webp",
    "scn-m-npc-smith": "gran-v12.webp",
    "scn-m-npc-innkeeper": "odan-v12.webp",
}

# 입력 종류 표시는 저장된 발언을 고치지 않고 화면용 HTML에만 덧붙입니다.
# 고정 SVG만 사용하므로 사용자 입력에서 이미지 주소나 HTML을 실행하지 않습니다.
# 얇은 외곽선 대신 채운 도형을 사용합니다. 파일 다운로드가 없는 작은 SVG입니다.
ACTION_ICON_SVG = ('<svg class="trpg-input-icon" xmlns="http://www.w3.org/2000/svg" '
                   'width="16" height="16" viewBox="0 0 24 24" fill="currentColor" '
                   'aria-hidden="true" focusable="false">'
                   '<path d="M13.49 5.48c1.1 0 2-.9 2-2s-.9-2-2-2-2 .9-2 2 .9 2 2 2z'
                   'M9.89 19.38l1-4.4 2.1 2v6h2v-7.5l-2.1-2 .6-3c1.3 1.5 3.3 2.5 5.5 2.5v-2'
                   'c-1.9 0-3.5-1-4.3-2.4l-1-1.6c-.4-.6-1-1-1.7-1-.3 0-.5.1-.8.1l-5.2 2.2v4.7h2'
                   'v-3.4l1.8-.7-1.6 8.1-4.9-1-.4 2 7 1.4z"/></svg>')
SPEECH_ICON_SVG = ('<svg class="trpg-input-icon" xmlns="http://www.w3.org/2000/svg" '
                   'width="16" height="16" viewBox="0 0 24 24" fill="currentColor" '
                   'aria-hidden="true" focusable="false">'
                   '<path d="M6 17h3l2-4V7H5v6h3zm8 0h3l2-4V7h-6v6h3z"/></svg>')
SEND_ICON_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" '
                 'viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">'
                 '<path d="M2 21 23 12 2 3v7l15 2-15 2z"/></svg>')


class _PresentedText(str):
    """이미 변환한 Python 값만 식별하며 사용자 HTML 문자열은 신뢰하지 않습니다."""


def _image_as_text(tokens, index, *args, **kwargs):
    # 대화에서 제시한 외부 이미지 주소는 브라우저가 요청하지 않습니다.
    return escape(tokens[index].content, quote=True)


def _action_strong_open(tokens, index, *args, **kwargs):
    # 이 앱에서 **표시**는 행동입니다. __강조__와 코드 안의 별표는 구분합니다.
    if tokens[index].markup != "**":
        return "<strong>"
    return ('<span class="trpg-inline-action" role="group" aria-label="행동" title="행동">'
            + ACTION_ICON_SVG + "<strong>")


def _action_strong_close(tokens, index, *args, **kwargs):
    return "</strong></span>" if tokens[index].markup == "**" else "</strong>"


def _build_markdown(mark_actions=False):
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        return None
    renderer = MarkdownIt("commonmark", {"html": False, "breaks": True})
    renderer.enable("table")
    renderer.renderer.rules["image"] = _image_as_text
    if mark_actions:
        renderer.renderer.rules["strong_open"] = _action_strong_open
        renderer.renderer.rules["strong_close"] = _action_strong_close
    return renderer


_MARKDOWN = _build_markdown()
_ACTION_MARKDOWN = _build_markdown(mark_actions=True)


def register_portraits():
    """초상화·장소·몬스터 그림의 정확한 폴더만 정적 경로로 등록합니다."""
    # assets 전체나 실행 폴더를 열지 않고, 표시용 이미지 폴더 세 곳만 허용합니다.
    directories = [str(path.resolve()) for path in (
        PORTRAIT_DIR, PORTRAIT_DIR.parent / "backgrounds", PORTRAIT_DIR.parent / "monsters",
    ) if path.is_dir()]
    if not directories:
        return False
    import gradio as gr
    gr.set_static_paths(directories)
    return True


def _portrait_url(speaker, speaker_id=None):
    filename = PORTRAIT_CARD_FILES.get(speaker_id) or PORTRAIT_FILES.get(speaker)
    if filename is None:
        return None
    directory = PORTRAIT_DIR.resolve()
    image = (directory / filename).resolve()
    # 고정 파일명만 허용하며 링크로 다른 디렉터리를 열어 두지 않습니다.
    if image.parent != directory or not image.is_file():
        return None
    return "./gradio_api/file=" + quote(image.as_posix(), safe="/:")


def _body_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block["text"] for block in content
                         if isinstance(block, dict) and block.get("type") == "text"
                         and isinstance(block.get("text"), str))
    return ""


def _speaker_and_body(message, body):
    if message["role"] == "user":
        kind = message.get("input_kind")
        label = "플레이어 · 말하기" if kind == "speech" else "플레이어 · 행동" if kind == "action" else "플레이어"
        return label, body
    if message.get("kind") == "narration":
        return "게임 마스터", body
    if "speaker" in message:
        # 명시적인 빈 값은 GM/시스템입니다. 본문의 인물 이름으로 바꾸지 않습니다.
        value = message["speaker"]
        speaker = value.strip()[:80] if isinstance(value, str) else ""
    else:
        # 예전 저장 파일의 첫 줄 표지만 읽으며, 본문에서 화자를 추론하지 않습니다.
        first, separator, _ = body.partition("\n")
        candidate = first[2:-2].strip() if first.startswith("**") and first.endswith("**") else ""
        speaker = candidate if separator and candidate in PORTRAIT_FILES else ""
    if speaker:
        first, separator, rest = body.partition("\n")
        if separator and first.strip() == "**" + speaker + "**":
            body = rest
    return speaker or "게임 마스터", body


def _action_marker_state(body):
    """실제 Markdown 행동 표시와 그 밖의 글이 있는지 화면 표시용으로 확인합니다.

    코드·이스케이프·밑줄 강조를 행동으로 오인하지 않습니다. Markdown 라이브러리를
    읽을 수 없는 환경은 완전한 **행동** 한 구간만 예전 저장 이력의 행동으로 봅니다.
    이 판별로 게임 행동을 실행하거나 저장된 input_kind를 바꾸지는 않습니다.
    """
    if _MARKDOWN is None:
        text = body.strip()
        full = (text.startswith("**") and text.endswith("**") and text.count("**") == 2
                and bool(text[2:-2].strip()) and not text.startswith("***"))
        return full, False
    has_action, has_other = False, False
    for block in _MARKDOWN.parse(body):
        depth = 0
        if block.type in {"fence", "code_block", "html_block"} and block.content.strip():
            has_other = True
        for token in block.children or []:
            if token.type == "strong_open" and token.markup == "**":
                has_action = True
                depth += 1
            elif token.type == "strong_close" and token.markup == "**":
                depth = max(0, depth - 1)
            elif depth == 0 and token.content.strip():
                has_other = True
    return has_action, has_other


def _player_input_kind(message, body):
    """명시된 입력 종류를 우선하고, 혼합 입력과 이전 저장 이력만 보완합니다."""
    kind = message.get("input_kind")
    if kind == "action":
        return "action"
    if kind == "mixed":
        return "mixed"
    has_action, has_other = _action_marker_state(body)
    if has_action and has_other:
        return "mixed"
    if kind == "speech":
        return "speech"
    return "action" if has_action else "speech"


def _input_badge(kind):
    label = {"action": "행동", "speech": "말하기", "mixed": "말·행동"}[kind]
    icon = ACTION_ICON_SVG if kind in {"action", "mixed"} else SPEECH_ICON_SVG
    return ('<span class="trpg-input-badge" title="' + label + '">'
            + icon + '<span>' + label + '</span></span>')


def _render_body(body, mark_actions=False):
    if _MARKDOWN is None:
        return "<p>" + escape(body, quote=True).replace("\n", "<br>\n") + "</p>"
    renderer = _ACTION_MARKDOWN if mark_actions else _MARKDOWN
    return renderer.render(body)


def _public_speaker_and_body(message):
    """예전 저장 이력도 같은 언어 정책으로 표시하며 사용자 원문은 유지합니다."""
    speaker, body = _speaker_and_body(message, _body_text(message.get("content", "")))
    language = _language_issue(body)
    if message["role"] == "assistant" and ((language and language["severity"] == "error") or contains_han(speaker)):
        return "게임 마스터", "한국어로 완성되지 않은 이전 응답은 표시하지 않았습니다."
    return speaker, body


def conversation_text(messages):
    """공개된 전체 대화를 복사용 문자열로 만들며 화면 HTML과 진단 자료는 넣지 않습니다."""
    rows = []
    for message in messages or []:
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
            continue
        speaker, body = _public_speaker_and_body(message)
        if message["role"] == "user":
            rows.append("user: " + body)
        else:
            heading = "**" + speaker + "**\n" if speaker != "게임 마스터" else ""
            rows.append("assistant: " + heading + body)
    return "\n\n".join(rows)


def present_messages(messages):
    """원본 메시지를 변형하지 않고 Gradio의 role/content 목록을 반환합니다.

    초상화는 각 메시지에 저장된 화자를 사용합니다. 현재 선택한 NPC가 바뀌어도
    기존 대화의 얼굴은 바뀌지 않습니다. HTML은 서버에서 만든 바깥 틀만 허용합니다.
    """
    rendered = []
    for message in messages or []:
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
            continue
        role = message["role"]
        content = message.get("content", "")
        if isinstance(content, _PresentedText):
            rendered.append({"role": role, "content": content})
            continue
        speaker, body = _public_speaker_and_body(message)
        input_kind = _player_input_kind(message, body) if role == "user" else None
        # 이름과 입력 종류를 서로 다른 요소로 두어 색·아이콘·읽기 순서가 분명해집니다.
        heading = ("플레이어 " + _input_badge(input_kind)) if role == "user" else escape(speaker, quote=True)
        image = _portrait_url(speaker, message.get("speaker_id")) if role == "assistant" and speaker != "게임 마스터" else None
        if image:
            avatar = ('<img class="trpg-avatar" src="' + escape(image, quote=True)
                      + '" alt="' + escape(speaker, quote=True) + '" loading="lazy">')
        else:
            mark = "나" if role == "user" else "◇"
            avatar = '<span class="trpg-avatar trpg-avatar-fallback" aria-hidden="true">' + mark + "</span>"
        role_class = ("user user-" + input_kind) if role == "user" else "system" if speaker == "게임 마스터" else "npc"
        html = ('<div class="trpg-chat-row ' + role_class + '">' + avatar
                + '<div class="trpg-chat-main"><div class="trpg-speaker">'
                + heading + '</div><div class="trpg-message-body">'
                + _render_body(body, mark_actions=input_kind == "mixed") + "</div></div></div>")
        rendered.append({"role": role, "content": _PresentedText(html)})
    return rendered


# ── combat_feedback ──
"""확정된 엔진 사건을 화면 효과용 자료로 바꿉니다.

사용 순서: begin(실행 전) → capture(사건 확정 후·생성 중·완료 시) → markup(화면).
capture를 여러 번 호출해도 이미 읽은 사건은 다시 효과로 만들지 않습니다.
markup은 자료를 소비하지 않습니다. 브라우저는 session·sequence로 중복을 거릅니다.
이 모듈은 주사위를 굴리거나 게임 수치를 바꾸거나 모델을 호출하지 않습니다.
"""
from collections import OrderedDict
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
from secrets import token_hex
from threading import RLock
import weakref


RESET_OPERATIONS = {
    "start", "start_game", "new_game", "load", "load_game", "restore", "restore_data",
    "developer_restore", "developer_restore_checkpoint", "restore_checkpoint",
    "restore_safety_checkpoint", "recover_checkpoint", "safe_restore",
}


def _small_string(value, limit=120):
    return value[:limit] if isinstance(value, str) else ""


def _audit(game):
    value = getattr(game, "audit", [])
    return value if isinstance(value, list) else []


def _tail_signature(rows, position):
    if not position:
        return ""
    # 내용은 비교용 해시만 남깁니다. 엔진 설명·개인 대화는 화면 속성으로 보내지 않습니다.
    text = json.dumps(rows[position - 1], ensure_ascii=False, sort_keys=True, default=str)
    return sha256(text.encode("utf-8")).hexdigest()


def _enemies(game):
    engine = game.engine
    combat = engine.s.combat or {}
    result = {}
    for identifier, enemy in combat.get("enemies", {}).items():
        if not isinstance(enemy, dict):
            continue
        outcome = enemy.get("out")
        wound = {"dead": "쓰러짐", "unconscious": "의식을 잃음", "fled": "달아남"}.get(outcome)
        if not wound:
            wound = engine.wound_text(enemy)
        result[identifier] = {
            "id": _small_string(identifier), "kind": _small_string(enemy.get("kind")),
            "name": _small_string(enemy.get("name"), 80), "wound": _small_string(wound, 40),
        }
    return result


@dataclass
class _ViewState:
    session: str = field(default_factory=lambda: token_hex(10))
    sequence: int = 0
    epoch: int = 0
    effects: list = field(default_factory=list)
    enemies: list = field(default_factory=list)
    events: list = field(default_factory=list)


@dataclass
class FeedbackCapture:
    """한 번의 화면 작업이 읽은 감사 기록 위치입니다. 저장 파일에는 넣지 않습니다."""
    game_id: int
    epoch: int
    audit_id: int
    position: int
    tail_signature: str
    operation: str
    enemies: dict
    action_id: str = ""
    event_id: str = ""
    player_critical: bool = False


class CombatFeedbackTracker:
    """접속별 효과 순서를 관리합니다. 화면 재표시와 실제 새 사건을 구분합니다."""

    def __init__(self, max_sessions=64):
        self.max_sessions = max(1, int(max_sessions))
        self._states = OrderedDict()
        self._lock = RLock()

    def _state(self, game):
        key = id(game)
        entry = self._states.get(key)
        if entry and entry[0]() is game:
            self._states.move_to_end(key)
            return entry[1]
        # 실제 PlaySession은 약한 참조를 사용합니다. 작은 확인용 객체도 지원합니다.
        try:
            owner = weakref.ref(game, lambda _ref: self._discard(key))
        except TypeError:
            owner = lambda: game
        state = _ViewState()
        self._states[key] = (owner, state)
        while len(self._states) > self.max_sessions:
            self._states.popitem(last=False)
        return state

    def _discard(self, key):
        with self._lock:
            self._states.pop(key, None)

    def close(self, game):
        self._discard(id(game))

    def _reset(self, state):
        # 되돌리기는 게임 revision을 낮출 수 있지만 화면 효과 번호는 낮추지 않습니다.
        state.epoch += 1
        state.sequence += 1
        state.effects = []
        state.enemies = []
        state.events = []

    def reset(self, game):
        """저장 불러오기·기록 복구 후 이전 피해 효과를 재생하지 않도록 비웁니다."""
        with self._lock:
            self._reset(self._state(game))
            return self.packet(game)

    def begin(self, game, operation=""):
        with self._lock:
            state, rows = self._state(game), _audit(game)
            pending = getattr(game, "pending", None) or {}
            event = getattr(game, "last_result", None) or {}
            return FeedbackCapture(id(game), state.epoch, id(rows), len(rows),
                _tail_signature(rows, len(rows)), str(operation), _enemies(game),
                _small_string(pending.get("choice")), _small_string(event.get("event_id")))

    def _target(self, identifier, game, known):
        if identifier in known:
            return known[identifier]
        # 전투 시작과 종료가 한 작업에서 끝나도 실제 대상 ID로 종류를 찾습니다.
        # 전체 몬스터 목록을 화면에 보내지 않고, 사건에 나온 대상 하나만 읽습니다.
        monsters = getattr(game.engine.c, "monsters", {})
        for kind in sorted(monsters, key=len, reverse=True):
            if identifier == kind or identifier.startswith(kind + "_"):
                row = {"id": _small_string(identifier), "kind": _small_string(kind),
                       "name": _small_string(monsters[kind].get("name"), 80), "wound": ""}
                known[identifier] = row
                return row
        return None

    def capture(self, game, before, operation=None):
        """새 확정 사건만 읽습니다. 스트리밍 중 반복 호출해도 같은 피해는 한 번입니다."""
        with self._lock:
            if not isinstance(before, FeedbackCapture) or before.game_id != id(game):
                raise ValueError("이 게임에서 시작한 화면 작업인지 확인하세요.")
            state, rows = self._state(game), _audit(game)
            if before.epoch != state.epoch:
                return self.packet(game)
            name = str(operation if operation is not None else before.operation)
            if name in RESET_OPERATIONS:
                self._reset(state)
                return self.packet(game)
            replaced = (id(rows) != before.audit_id or len(rows) < before.position
                        or _tail_signature(rows, before.position) != before.tail_signature)
            if replaced:
                # 불러온 과거 기록 전체를 새 전투로 재생하지 않습니다.
                self._reset(state)
                before.epoch, before.audit_id, before.position = state.epoch, id(rows), len(rows)
                before.tail_signature, before.enemies = _tail_signature(rows, len(rows)), _enemies(game)
                return self.packet(game)

            first_index = before.position
            fresh = rows[first_index:]
            before.position = len(rows)
            before.tail_signature = _tail_signature(rows, before.position)
            if not fresh:
                return self.packet(game)
            after_enemies = _enemies(game)
            known = {**before.enemies, **after_enemies}
            event = getattr(game, "last_result", None) or {}
            # 감사 기록은 확정됐지만 last_result가 아직 이전 턴일 수도 있습니다.
            # 실행 전 판정 대상이 있으면 우선하고, 새 결과의 행동 ID만 보충합니다.
            action_id = before.action_id
            if not action_id and event.get("event_id") != before.event_id:
                action_id = (event.get("engine_delta") or {}).get("executed_action_id")
            action_target = action_id.rsplit(":", 1)[-1] if isinstance(action_id, str) and action_id.startswith("cmb:") else ""
            effects, effect_indices, used_targets = [], [], OrderedDict()
            def emit(effect, audit_index):
                effects.append(effect)
                effect_indices.append(audit_index)
            player_critical = before.player_critical
            hero_id = game.engine.hero.id
            for audit_index, row in enumerate(fresh, first_index):
                if not isinstance(row, dict):
                    continue
                data = row.get("data") or {}
                if not isinstance(data, dict):
                    continue
                kind = row.get("kind")
                if kind == "check" and data.get("side") == "player" and type(data.get("hit")) is bool:
                    player_critical = bool(data.get("crit"))
                    if data["hit"] is False:
                        target = self._target(action_target, game, known)
                        effect = {"kind": "player_miss"}
                        if target:
                            effect["target"] = target["id"]
                            used_targets[target["id"]] = target
                        emit(effect, audit_index)
                if kind != "damage" or type(data.get("amount")) is not int:
                    continue
                amount = data["amount"]
                if data.get("char") == hero_id and amount > 0:
                    # 0HP에서 맞는 별도 사건에는 char 필드가 없습니다. 실제 HP 감소와 구분합니다.
                    # 순수 HP 차이는 회복·죽음 구원과 합쳐질 수 있으므로 판정 기준으로 쓰지 않습니다.
                    emit({"kind": "player_damage", "target": _small_string(hero_id), "amount": amount}, audit_index)
                elif isinstance(data.get("target"), str) and amount >= 0:
                    target = self._target(data["target"], game, known)
                    if not target:
                        continue
                    target = dict(target)
                    if data.get("hp") == 0 and target["id"] not in after_enemies:
                        target["wound"] = "쓰러짐"
                    used_targets[target["id"]] = target
                    emit({"kind": "player_hit" if amount else "player_no_damage",
                          "target": target["id"], "amount": amount, "critical": player_critical}, audit_index)
            before.enemies = known
            # 판정과 실제 피해가 서로 다른 생성 프레임에서 도착해도 유지합니다.
            before.player_critical = player_critical
            if effects:
                state.sequence += 1
                state.effects = effects[-32:]
                state.enemies = list(used_targets.values())[-32:]
                captured_at = datetime.now(timezone.utc).isoformat()
                source_event = event.get("event_id") if event.get("event_id") != before.event_id else None
                for effect, index in zip(effects, effect_indices):
                    state.events.append({"id": f"{state.session}:{state.epoch}:{index}:{effect['kind']}",
                        "engine_event_id": source_event, "audit_index": index, "action_id": action_id,
                        "captured_at": captured_at, "effect": deepcopy(effect),
                        "enemy": deepcopy(used_targets.get(effect.get("target")))})
                state.events = state.events[-32:]
            return self.packet(game)

    finish = capture

    def packet(self, game):
        """이미 전송한 효과도 유지합니다. 브라우저가 sequence로 중복 표시를 막습니다."""
        with self._lock:
            state = self._state(game)
            return {"schema": 1, "session": state.session, "sequence": state.sequence,
                    "epoch": state.epoch, "effects": deepcopy(state.effects), "enemies": deepcopy(state.enemies),
                    "events": deepcopy(state.events)}

    def markup(self, game):
        payload = json.dumps(self.packet(game), ensure_ascii=False, separators=(",", ":"))
        return ('<div class="trpg-combat-feedback" data-combat-feedback="'
                + escape(payload, quote=True) + '" aria-hidden="true"></div>')
