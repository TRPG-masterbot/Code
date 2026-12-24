"""화면에 보여 줄 한국어 이름표와 표시용 작은 함수들 (게임 상태 → 화면 글자).

  - 게임 규칙·진행은 outputs/의 팀 엔진이 하고, 여기서는 이름을 바꾸고 묶기만 한다.
"""
import json
import re
import sys
from pathlib import Path

_RUNTIME = Path(__file__).resolve().parents[1] / "outputs" / "_runtime"
if _RUNTIME.is_dir() and str(_RUNTIME) not in sys.path:     # 팀 game·gameplay 모듈을 최상위 이름으로 찾게 한다
    sys.path.insert(0, str(_RUNTIME))

from game.engine import SKILL_KO, fmt_money  # noqa: E402,F401  (service.py가 같이 쓴다)
from game.model import ABILITIES, ABILITY_KO  # noqa: E402,F401

# ---------------------------------------------------------------- 화면 표시용 정리 (규칙 아님)
CONDITION_KO = {"poisoned": "중독", "antitoxin": "해독제 효과", "restrained": "포박", "grappled": "붙잡힘",
                "dying": "빈사", "stable": "안정(의식 없음)", "dead": "사망", "in_pit": "구덩이에 빠짐",
                "protection_from_evil_and_good": "보호의 결계(집중)", "incapacitated": "행동 불능",
                "frightened": "겁에 질림", "turned": "퇴치됨", "hidden": "숨음"}
FLAG_KO = {"got_rina_doll": "리나의 인형을 받았다", "opened_chest": "할빅 서재의 서랍을 열었다",
           "heard_lullaby": "메라의 자장가를 끝까지 들었다", "well_entrance_known": "우물 입구를 확인했다",
           "bell_chamber_known": "종실의 존재를 알았다", "tracked_rats": "쥐 떼의 흔적을 쫓았다",
           "ooze_noticed": "물속의 점액을 알아챘다",
           # 장면 3 (chapter3/scene3.json)
           "opened_infirmary": "수도원 약품실의 문을 열었다", "found_quarry_passage": "약품실 뒤의 보급 통로를 찾았다",
           "got_wax_plugs": "밀랍 귀마개를 얻었다", "took_garen_tools": "가렌의 도구를 챙겼다",
           "got_gloves": "헤엄·등반용 가죽 장갑을 얻었다", "got_luckstone": "행운의 돌 조각을 얻었다",
           "got_periapt_health": "건강의 펜던트를 얻었다"}
VAR_KO = {"quest_accepted": "할빅의 의뢰를 받았다", "halvik_lie_noticed": "할빅의 말이 어딘가 어긋난다고 느꼈다",
          "ev_body_marks": "할빅의 손에서 수상한 흔적을 보았다", "needle_found": "서랍 자물쇠의 독침을 발견했다",
          "well_recently_opened": "우물 뚜껑이 최근에 열린 흔적을 찾았다", "rope_anchored": "갱도에 밧줄과 피톤을 고정했다",
          "water_cut_noticed": "측면 물길이 누군가 뚫은 것임을 알아챘다", "rats_driven": "측면 통로의 쥐 떼를 몰아냈다",
          "shrieker_resolved": "100피트 지점의 버섯 무리를 지나왔다", "shrieker_alerted": "버섯의 비명이 갱도 아래까지 울려 퍼졌다",
          # 장면 3 (chapter3/scene3.json)
          "crabs_resolved": "회랑 입구의 거대 게를 지나왔다", "ooze_resolved": "회랑 중간의 점액을 따돌렸다",
          "moss_door_found": "서쪽 벽의 이끼 문을 찾았다", "bodies_identified": "물속 시신이 실종자 셋임을 확인했다",
          "has_infirmary_key": "약품실 열쇠를 얻었다", "got_clapper": "닳은 종채를 얻었다",
          "zombies_resolved": "수도사 숙소의 시신을 쓰러뜨렸다", "pit_safe": "약품실 바닥의 구덩이를 피했다",
          "scriptorium_door_open": "필사실 문을 열었다", "roof_trap_disarmed": "회랑 천장의 붕괴 장치를 풀었다",
          "bodies_not_drowned": "시신들이 익사한 것이 아님을 확인했다"}
# 화자 이름 → 우리 화면의 초상화 키 (assets/portraits/<키>.svg). 없는 인물은 그림 없이 이름만 나온다.
PORTRAIT_KEY = {"할빅": "halvik", "메라": "mera", "세라": "sera", "그란": "gran", "오단": "odan"}
FAIL_PREFIXES = ("실행 실패", "이야기 생성에 실패", "응답 대기", "응답 처리")
# 엔진 사건 중 화면에 글로는 이미 messages로 나가고, 주사위·효과음·결과 창 판단에만 쓰는 종류
SILENT_KINDS = {"check", "damage", "status", "combat", "end", "item", "trap"}


def _plain(d):
    try:
        json.dumps(d)
        return d
    except TypeError:
        return {k: str(v) for k, v in d.items()}


def _title(text, fallback):
    head = re.split(r"[.。]", text or "", maxsplit=1)[0]
    if head.startswith("소문 —"):
        return head[:24]
    head = head.split(" — ")[0]
    return head[:24] if head else fallback


def _flags(cond, out):
    """조건 묶음(all·any 중첩)에서 꼭 있어야 하는 flag 이름을 모은다. not 안쪽은 '없어야 하는' 조건이라 뺀다."""
    if isinstance(cond, list):
        for row in cond:
            _flags(row, out)
    elif isinstance(cond, dict):
        if "flag" in cond:
            out.add(cond["flag"])
        for key, value in cond.items():
            if key != "not":
                _flags(value, out)
    return out


def _ending_flags(content):
    """결말 행동(출처에 결말 카드가 있는 행동)의 조건에 들어 있는 flag들. 이 flag로 열리는 단서를 '결말 단서'로 표시한다."""
    flags = set()
    for row in content.choices.values():
        cards = (row.get("source") or {}).get("cards") or []
        if any(content.cards.get(cid, {}).get("kind") == "ending" for cid in cards):
            _flags(row.get("requires"), flags)
    return flags


def _resources_ko(r):
    names = {"second_wind": "숨 고르기 (체력 회복)", "action_surge": "행동 연쇄", "channel_divinity": "신성 전달",
             "arcane_recovery": "비전 회복"}
    out = []
    for k, v in r.items():
        if k == "slots":
            out.append("주문 슬롯 " + " / ".join(f"{i + 1}레벨 {n}" for i, n in enumerate(v)))
        else:
            out.append(f"{names.get(k, k)} {v}회")
    return out


def _group(cid):
    """선택지 id → 화면 구역 (web/app.js GROUP_ORDER·GROUP_LABEL과 짝)."""
    kind = cid.split(":")[0]
    if kind == "cmb":
        sub = cid.split(":")[1] if ":" in cid else ""
        if sub in ("use", "wind") or cid.endswith(":healing_word:self"):
            return "bonus"
        if sub in ("option", "end", "surge"):
            return "combat_other"
        return "combat_action"
    return {"move": "move", "travel": "move", "meet": "move", "buy": "shop", "use": "item", "rest": "rest",
            "talk": "talk", "offer": "talk", "revisit": "action", "inspire": "pending", "hd": "pending",
            "wake": "pending", "kit": "pending", "aid": "pending"}.get(kind, "action")


def _body(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
    return ""


def _web_content(message):
    # 웹에서는 판정이 없는 하강을 한 번에 실행한다. 저장 원본은 유지한다.
    content = message.get("content", "")
    if message.get("response_origin") == "controller_action_plan" and isinstance(content, str):
        return content.replace("방법을 고른 뒤 실행을 확정하세요.",
                               "밧줄 하강은 선택 즉시 실행됩니다. 암벽 하강은 한 번 더 확인한 뒤 주사위를 굴립니다.")
    return content


def _rope_cost(state):
    return "밧줄과 쐐기 각 1개 사용" if state.has_item("iron_spikes") else "밧줄 1개 사용 · 등반 장비 유지"


