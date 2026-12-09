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
