"""웹 화면(web/)을 팀 게임 진행(gameplay.PlaySessions)에 붙이는 서버. 표준 라이브러리만 쓴다.

  - 판정·이동·대화·추천은 모두 팀 gameplay.PlaySession이 한다. 여기서는 부르고 결과를 JSON으로 바꿀 뿐이다.
  - 화면 파일(index.html, app.js …)은 이 파일과 같은 web/ 폴더에 있다.

main.ipynb에서 쓰는 법:
    from web import server
    server.launch()                 # 팀 출력 준비(app.prepare)를 이미 했으면 server.launch(output_context)
"""

from database import db

import psycopg
import logging

import json
import re
import threading
import traceback
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: F401  (노트북 셀이 같이 쓴다)
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import sys

WEB = Path(__file__).resolve().parent          # 화면 파일이 든 폴더 (이 파일과 같은 web/)
REACT = WEB.parent / "react" / "out"            # React로 옮긴 화면의 빌드 결과 (있으면 이쪽을 보여 준다)
_RUNTIME = Path(__file__).resolve().parents[1] / "outputs" / "_runtime"
if _RUNTIME.is_dir() and str(_RUNTIME) not in sys.path:     # 팀 game·gameplay 모듈을 최상위 이름으로 찾게 한다
    sys.path.insert(0, str(_RUNTIME))

from game.engine import SKILL_KO, fmt_money
from game.model import ABILITIES, ABILITY_KO
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".svg": "image/svg+xml", ".png": "image/png", ".json": "application/json; charset=utf-8", ".ico": "image/x-icon",
        ".webp": "image/webp", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4", ".webm": "video/webm",
        ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav"}
# 저장해 둬도 되는 파일(그림·영상·소리). 코드(html/js/css)는 포함하지 않는다.
MEDIA_SUFFIXES = {".svg", ".png", ".webp", ".jpg", ".jpeg", ".mp4", ".webm", ".mp3", ".ogg", ".wav", ".ico"}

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
MAX_SAVE_BYTES = 10_000_000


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


class BaeWeb:
    """브라우저 요청 하나하나를 팀 PlaySessions의 호출로 바꾼다. sid = PlaySessions 토큰."""

    def __init__(self, sessions):
        self.sessions = sessions
        self.content = sessions.content
        self.ending_flags = _ending_flags(self.content)   # 결말 단서 표시용 (한 번만 계산)
        # 공유 모델 호출은 순서대로 처리하되 다른 게임의 조회와 저장은 기다리지 않는다.
        self._model_turn = threading.RLock() if sessions.api else nullcontext()

    def _guard(self, sid):
        try:
            return self.sessions.session_lock(sid)
        except ValueError as err:
            raise KeyError(str(err)) from err

    # ------------------------------------------------------------ 메타
    def meta(self):
        from gameplay import GameEngine                # 팀 코드 (노트북에서 이미 불러온 것)
        c = self.content
        chars = []
        for ch in c._chars:
            e = GameEngine(content=c, char_id=ch["id"])    # 임시 엔진: HP·AC는 엔진 계산값을 그대로 쓴다
            h = e.hero
            chars.append({
                "id": h.id, "name": h.name, "cls": h.cls, "cls_ko": h.cls_ko, "species": h.species,
                "background": h.background, "hp": h.max_hp, "ac": e.armor_class(h),
                "abilities": [{"id": a, "ko": ABILITY_KO[a], "score": h.score(a), "mod": h.mod(a)} for a in ABILITIES],
                "skills": [SKILL_KO[s] for s in h.skill_profs],
                "weapons": [c.rules["weapons"][w]["name"] for w in h.weapons],
                "spells": [c.rules["spells"][s]["name"] for s in h.cantrips + h.spells],
                "darkvision": h.darkvision})
        return {"characters": chars, "encounters": [], "save_available": True, "max_save_bytes": MAX_SAVE_BYTES, "bae": True,
                "scenes": {str(k): {"title": v, "status": c.scene_status[k]} for k, v in c.scene_titles.items()}}

    # ------------------------------------------------------------ 세션·실행
    def get(self, sid):
        try:
            return self.sessions.get(sid)
        except ValueError as err:                      # 없는 토큰 → 404
            raise KeyError(str(err))

    def _run(self, sid, op, label=None):
        """게임 하나를 잠그고 op(game)을 실행한 뒤 '새로 생긴 글·사건'만 담아 돌려준다."""
        with self._model_turn, self._guard(sid):
            game = self.get(sid)
            mark = (len(game.messages), len(game.audit))
            recorded_turns = len(game.turn_records)
            game.cancel_recommendations()
            try:
                op(game)
            except (ValueError, KeyError):
                # 생성 검사 실패도 ValueError일 수 있습니다. 이번 요청의 실패한 대화만
                # 상태와 함께 돌려주고, 잘못된 행동·오래된 재시도 요청은 그대로 거절합니다.
                if (len(game.turn_records) <= recorded_turns
                        or game.retryable_dialogue_turn_id() is None):
                    raise
                game.last_status = "이야기 생성에 실패했습니다. 질문은 남아 있습니다. 답변만 다시 받아 주세요."
            except Exception as err:                   # 모델·검색 실패: 게임은 계속, 화면에 알린다
                traceback.print_exc()
                game.last_status = "실행 실패: " + str(err)
            self._launch_recommendations(sid, game)
            return self.reply(sid, game, mark)

    def _launch_recommendations(self, sid, game):
        """본문 뒤의 '다음에 할 만한 것' 추천은 따로 만든다 (느림). 화면은 /api/state를 다시 불러 가져간다."""
        job = game.take_recommendation_job()
        if job is None:
            return

        guard = self._guard(sid)
        def run():
            try:
                value = game.generate_recommendations(job)
            except Exception as err:
                value = {"error": repr(err), "suggestions": []}
            with guard:
                game.apply_recommendations(job, value)
        threading.Thread(target=run, name="web-recommendations", daemon=True).start()

    def new(self, body):
        sid = self.sessions.start(body["char"], seed=body.get("seed"))
        with self._guard(sid):
            game = self.get(sid)
            if body.get("dev"):
                game.set_developer(True)
            self._launch_recommendations(sid, game)
            return self.reply(sid, game, (0, 0))

    def choose(self, body):
        cid = body["id"]

        def op(game):
            if cid in ("__method__", "__cancel_plan__"):
                plan = game.action_plan_view()
                rev = body.get("revision")
                if (not plan or plan["status"] not in ("planning", "ready")
                        or body.get("plan_id") != plan["id"] or type(rev) is not int
                        or rev != plan["revision"] or game.pending):
                    raise ValueError("상황이 바뀌었습니다. 하강 방법을 다시 확인하세요.")
                if cid == "__cancel_plan__":
                    game.cancel_action_plan(plan["id"], rev)
                    game.last_status = "하강 계획을 취소했습니다."
                else:
                    method = body.get("method")
                    if not any(m["id"] == method and m["satisfied"] for m in plan["methods"]):
                        raise ValueError("이 방법은 지금 사용할 수 없습니다. 준비물을 확인하세요.")
                    game.commit_action_plan(plan["id"], method, rev)
            elif cid == "__resolve__":
                game.resolve_pending()
            elif cid == "__cancel__":
                game.pending = None
                game.last_status = "행동을 취소했습니다."
                game.refresh_suggestions()
            else:
                if cid.startswith("descend:") and body.get("revision", game.revision) != game.revision:
                    raise ValueError("상황이 바뀌었습니다. 하강 방법을 다시 확인하세요.")
                game.propose(cid, direct=True)
                if game.pending:                      # 주사위가 필요한 행동은 누른 즉시 굴린다 (판정 방법은 추천값)
                    game.resolve_pending()
        return self._run(body["sid"], op)


    def free(self, body):

        raw_text = body.get("text") or ""
        text = raw_text.strip()
        sid = body["sid"]

        def op(game):

            # PostgreSQL 입력 문장 저장
            try:
                if db.is_configured():
                    db.save_input(sid, raw_text)

            except (psycopg.Error, OSError, RuntimeError):
                logging.exception("PostgreSQL 저장 실패")

            # 기존 게임 처리
            game.send(text)

        out = self._run(sid, op)

        out["free"] = {
            "engine": "bae",
            "matched": text,
            "suggestions": [],
            "cards": [],
            "rag_id": None,
            "message": ""
        }

        return out


    def suggest(self, body):
        return self._run(body["sid"], lambda game: game.choose_suggestion(int(body["index"])))

    def talk(self, body):
        return self._run(body["sid"], lambda game: game.talk_to(body.get("name") or ""))

    def retry(self, body):
        """현재 실패한 대사의 답변만 다시 받고, 질문·게임 행동을 반복하지 않습니다."""
        turn = body.get("turn_id")
        if type(turn) is not int or turn <= 0:
            raise ValueError("다시 받을 답변의 번호를 확인하세요.")

        def op(game):
            if game.retryable_dialogue_turn_id() != turn:
                raise ValueError("현재 대화에서 실패한 답변만 다시 받을 수 있습니다.")
            game.retry_failed_dialogue(turn)
        return self._run(body["sid"], op)

    def developer(self, body):
        """화면의 '개발자 보기'를 게임 엔진 개발자 모드(피해 무시·판정 항상 성공·전체 선택지)와 맞춘다."""
        return self._run(body["sid"], lambda game: game.set_developer(bool(body.get("on"))))

    # ── 개발자 패널 (톱니바퀴) ── 모두 게임 엔진의 개발자 모드가 켜져 있을 때만 받는다
    def _developer_game(self, sid):
        """개발자 모드가 켜진 게임만 돌려준다 (꺼져 있으면 거절)."""
        game = self.get(sid)
        game.engine.require_developer()
        return game

    def dev_info(self, body):
        """/api/dev/info: 패널에 그릴 목록 (체크포인트, 대화할 수 있는 NPC와 그 장소)."""
        with self._guard(body["sid"]):
            game = self._developer_game(body["sid"])
            people = []
            for name, card in game.npc_cards().items():
                room = card.get("room")
                if room in game.content.rooms:
                    people.append({"name": name, "room": room, "room_name": game.content.room_name(room)})
            return {"checkpoints": game.developer_checkpoints()[::-1], "npcs": people,   # 최근 것이 위로
                    "monsters": game.developer_monsters()}

    def dev_save(self, body):
        """/api/dev/save: 이름을 붙여 지금 상태를 저장 (자동 저장과 따로 10개)."""
        self._developer_game(body["sid"])
        return self._run(body["sid"], lambda game: game.developer_save_checkpoint(body.get("label") or ""))

    def dev_restore(self, body):
        """/api/dev/restore: 고른 체크포인트로 되돌린다. 대화창은 그 시점 글 전체로 다시 그린다 (reset)."""
        with self._guard(body["sid"]):
            game = self._developer_game(body["sid"])
            game.cancel_recommendations()
            game.developer_restore_checkpoint(body.get("id") or "")
            out = self.reply(body["sid"], game, (0, len(game.audit)))   # 글만 처음부터 (주사위·소리는 다시 안 냄)
            out["reset"] = True
            return out

    def dev_battle(self, body):
        """/api/dev/battle: 고른 몬스터·마릿수로 지금 장소에서 바로 시험 전투."""
        self._developer_game(body["sid"])
        return self._run(body["sid"], lambda game: game.developer_battle(body.get("monster") or "", body.get("count")))

    def dev_engine(self, body):
        """/api/dev/engine: 엔진 개발자 조작 하나 실행 (win: 전투 즉시 승리, heal: HP·자원 완전 회복)."""
        method = {"win": "force_victory", "heal": "full_heal"}.get(body.get("action"))
        if not method:
            raise ValueError("알 수 없는 개발자 조작입니다.")
        self._developer_game(body["sid"])

        def op(game):
            events = getattr(game.engine, method)()
            game.pending = None
            game._record(events)
            game.refresh_suggestions()
            game.last_status = "개발자 조작을 적용했습니다."
        return self._run(body["sid"], op)

    def dev_endings(self, body):
        """/api/dev/endings: 엔딩별 가능 여부와 엔딩 조건(단서) 목록."""
        with self._guard(body["sid"]):
            game = self._developer_game(body["sid"])
            return {**game.developer_endings(), "chapters": game.developer_chapters()}

    def dev_grant(self, body):
        """/api/dev/grant: 엔딩 조건 하나를 바로 갖춘다 (상태 + 이어진 단서 카드 공개)."""
        self._developer_game(body["sid"])
        return self._run(body["sid"], lambda game: game.developer_grant(body.get("key") or ""))

    def dev_go(self, body):
        """/api/dev/go: 방 하나로 바로 이동 (엔딩 선택지가 있는 곳으로 가기)."""
        game = self._developer_game(body["sid"])
        room = body.get("room") or ""
        if room not in game.content.rooms:
            raise ValueError("알 수 없는 장소입니다.")
        return self._run(body["sid"], lambda g: g.developer_jump(room))

    def dev_chapter(self, body):
        """/api/dev/chapter: 장면(챕터) 하나로 바로 이동. 그 장면까지 가는 길의 조건을 채운다."""
        self._developer_game(body["sid"])
        number = body.get("scene")
        if type(number) is not int:
            raise ValueError("장면 번호를 확인하세요.")
        return self._run(body["sid"], lambda game: game.developer_chapter(number))

    def dev_talk(self, body):
        """/api/dev/talk: 고른 NPC가 있는 곳으로 바로 가서 말을 건다."""
        game = self._developer_game(body["sid"])
        name = body.get("name") or ""
        card = game.npc_cards().get(name)
        if not card:
            raise ValueError("대화할 NPC를 다시 고르세요.")
        return self._run(body["sid"], lambda g: g.developer_jump(card["room"], name))

    def restart(self, body):
        """같은 모험가로 새 여정을 시작합니다. 파일 불러오기는 restore가 담당합니다."""
        with self._guard(body["sid"]):
            char = self.get(body["sid"]).engine.hero.id
            sid = self.sessions.start(char, previous=body["sid"])
        with self._guard(sid):
            game = self.get(sid)
            if body.get("dev"):
                game.set_developer(True)
            self._launch_recommendations(sid, game)
            return self.reply(sid, game, (0, 0))

    def save(self, sid):
        """기존 게임 저장 형식 그대로 반환합니다. 저장은 게임 상태를 바꾸지 않습니다."""
        with self._guard(sid):
            value = self.get(sid).save_data()
            if len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_SAVE_BYTES:
                raise ValueError("저장 파일이 너무 큽니다. 지원하는 최대 크기는 10 MB입니다.")
            return value

    def restore(self, body):
        """기존 복원 검사를 통과한 JSON만 적용하고, 실패한 새 세션은 폐기합니다."""
        data = body.get("data")
        if not isinstance(data, dict):
            raise ValueError("저장 파일의 JSON 객체를 확인하세요.")
        if len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_SAVE_BYTES:
            raise ValueError("저장 파일이 너무 큽니다. 지원하는 최대 크기는 10 MB입니다.")

        def apply_saved(game):
            try:
                game.restore_data(data)
            except (IndexError, KeyError, TypeError, OverflowError) as err:
                raise ValueError("저장 파일의 게임 상태가 올바르지 않습니다.") from err

        sid = body.get("sid")
        if sid is not None and (not isinstance(sid, str) or not sid):
            raise ValueError("현재 게임의 접속 정보를 확인하세요.")
        created = False
        if sid is None:
            state = data.get("state")
            party = state.get("party") if isinstance(state, dict) else None
            first = party[0] if isinstance(party, list) and len(party) == 1 else None
            character = first.get("id") if isinstance(first, dict) else None
            if character not in {row["id"] for row in self.content._chars}:
                raise ValueError("저장한 모험가를 확인할 수 없습니다.")
            # 등록 전에 기존 복원 검사로 확인하여 잘못된 파일이 다른 여정을 회수하지 않게 합니다.
            from gameplay import PlaySession
            validator = PlaySession(self.content, None, character)
            try:
                apply_saved(validator)
            finally:
                validator.close()
        try:
            if sid is None:
                sid = self.sessions.start(character)
                created = True
            with self._guard(sid):
                game = self.get(sid)
                # restore_data가 모든 값과 RNG를 먼저 검증한 뒤 현재 게임을 바꿉니다.
                apply_saved(game)
                reply = self.reply(sid, game, (len(game.messages), len(game.audit)))
                if game.engine.s.room == "well_side" and not game.pending and not game.engine.s.ended:
                    reply["notice"] = "우물가에서 이어갑니다. 하강 방법은 다시 선택해 주세요."
                reply["restored_messages"] = [
                    {"content": _web_content(message),
                     **{key: message[key] for key in ("role", "speaker", "kind") if key in message}}
                    for message in game.messages if isinstance(message, dict)]
                return reply
        except BaseException:
            if created:
                self.sessions.close(sid)
            raise

    def transcript(self, sid):
        """/api/transcript: 지금까지의 공개 대화를 글 하나로 (복사·저장용). 진단 정보는 넣지 않는다.
        형식은 BAE의 build_plain_conversation과 같다: 화자 이름 줄 + 내용, 발화 사이는 빈 줄.
        게임 잠금을 잡지 않아 서술 중에도 받을 수 있다(목록만 읽는다)."""
        game = self.get(sid)
        blocks = []
        for m in list(game.messages):
            if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system"):
                continue
            body = _body(_web_content(m))
            if not body:
                continue
            name = "플레이어" if m["role"] == "user" else (m.get("speaker") or "게임 마스터")
            blocks.append(" ".join(str(name).split()) + "\n" + body)
        return {"text": "\n\n".join(blocks), "count": len(blocks)}

    def diagnostics(self, sid):
        """/api/diagnostics: 대화 + 턴별 진단(분류·검색·본문 시간, 토큰, 모델에 간 근거 카드, 검사 결과)을 글 하나로.
        BAE의 '전체 진단 복사'(diagnostic_export.build_copy_report)를 그대로 쓴다. 게임이 턴마다 스스로 쌓는
        game.turn_records를 읽을 뿐이라 게임 상태는 바뀌지 않는다. 완료한 턴 기록을 내보내며 진행 중 요청 정보(live)는 포함하지 않는다."""
        from copy import deepcopy
        from diagnostic_export import build_copy_report            # 팀 코드 (src/ 가 이미 import 경로에 있다)
        game = self.get(sid)
        for attempt in (0, 1):                                      # 서술 중 목록이 바뀌며 복사가 실패하면 한 번 더
            try:
                messages, records = deepcopy(list(game.messages)), deepcopy(list(game.turn_records))
                meta, state = deepcopy(game.diagnostics_meta), deepcopy(game.rag_state())
                break
            except RuntimeError:
                if attempt:
                    raise
        reader = (getattr(game, "api", None) or {}).get("diagnostics_metadata")
        if callable(reader):
            try:
                meta.update(reader())
            except Exception as err:
                meta["runtime_observation_error"] = str(err)
        text = build_copy_report(messages, records, meta, state)
        return {"text": text, "count": len(records)}

    def state(self, sid):
        """/api/state: 새 글 없이 현재 상태만 (추천이 늦게 도착했는지 화면이 다시 읽을 때). 생성 중이면 busy."""
        guard = self._guard(sid)
        if not guard.acquire(timeout=0.3):
            return {"busy": True}
        try:
            game = self.get(sid)
            return self.reply(sid, game, (len(game.messages), len(game.audit)))
        finally:
            guard.release()

    # ------------------------------------------------------------ 응답 만들기
    def reply(self, sid, game, mark):
        events = []
        new_messages = game.messages[mark[0]:]
        for m in new_messages:
            if m.get("role") != "assistant":
                continue
            ev = self._message_event(m)
            if ev and ev["text"].startswith("**행동 확인**") and game.pending is None:
                continue                                # 바로 굴려 끝난 행동의 확인 안내는 필요 없다
            if ev:
                events.append(ev)
            if ev and m.get("response_origin") == "confirmed_action_summary":
                extra = self._engine_result_text(game, new_messages, game.audit[mark[1]:])
                if extra:
                    events.append({"kind": "narr", "text": extra})
        for a in game.audit[mark[1]:]:
            if a.get("kind") in SILENT_KINDS:          # 글은 위 messages로 이미 나갔다. 주사위·소리·결과 창용
                events.append({"kind": a["kind"], "text": a.get("text", ""), "data": _plain(a.get("data") or {}),
                               "silent": True})
        notice = game.last_status if str(game.last_status).startswith(FAIL_PREFIXES) else None
        return {"sid": sid, "mode": "story", "events": events, "narration": None, "notice": notice,
                "state": self.snapshot(game)}

    def _engine_result_text(self, game, new_messages, new_audit):
        """출력 모델이 결과 글을 못 만들어 '행동 반영: …'만 남았을 때, 엔진이 이미 확정한 결과 문장(판정 뒤의 성공·실패 서술 등)을
        그대로 덧붙인다. 모델이 정상으로 글을 썼으면 이 함수는 불리지 않는다. 같은 문장이 이미 화면에 나갔으면 다시 붙이지 않는다."""
        shown = "\n".join(_body(m.get("content", "")) for m in new_messages)
        present = getattr(game, "_presentation_text", lambda t: t)
        rows = [r for r in (game.last_result or {}).get("public_event_records", []) if r.get("kind") in ("say", "scene_cue")]
        rows += [r for r in new_audit if r.get("kind") == "card"]       # 카드 문장은 공개 기록에 없고 감사 기록(audit)에만 남는다
        out = []
        for row in rows:
            if isinstance(row.get("text"), str):
                text = present(row["text"]).strip()
                if row.get("kind") == "card":              # '[단서] (브란만 알아챘다) …' → 앞 꼬리표 '[단서]'만 뗀다
                    text = re.sub(r"^\[[^\]]{1,12}\]\s*", "", text)
                if text and text not in shown and text not in out:
                    out.append(text)
        return "\n\n".join(out)

    def _message_event(self, m):
        text = _body(_web_content(m)).strip()
        speaker = (m.get("speaker") or "").strip() if isinstance(m.get("speaker"), str) else ""
        if speaker and text.startswith("**" + speaker + "**"):
            text = text.split("\n", 1)[1].strip() if "\n" in text else ""
        if not text:
            return None
        if text.startswith("=="):
            return {"kind": "move", "text": text}
        if speaker and speaker != "게임 마스터":
            return {"kind": "say", "text": text, "speaker": PORTRAIT_KEY.get(speaker, ""), "speaker_name": speaker}
        if m.get("kind") == "narration":
            return {"kind": "narr", "text": text}
        return {"kind": "say", "text": text}

    def snapshot(self, game):
        """화면이 그리는 상태 전체. web/app.js renderState()가 읽는다 (우리 서버와 같은 모양 + 추가 칸)."""
        e, c = game.engine, game.content            # 게임별 자료 복사본 (개발자 시험 전투처럼 그 게임에만 있는 조우도 읽힘)
        s, h = e.s, e.hero
        clues = []
        for cid in e.player_known_cards(h.id):
            card = c.cards[cid]
            if card["kind"] in ("clue", "rumor", "npc"):
                text = e._view_text(cid)[0]
                clues.append({"id": cid, "kind": card["kind"], "label": _title(text, card["label"]), "text": text,
                              "room": c.room_name(card["room"]) if card["room"] else "",
                              "ending": card.get("req_flag") in self.ending_flags})
        progress = [FLAG_KO[f] for f in sorted(s.flags) if f in FLAG_KO] + [VAR_KO[k] for k in VAR_KO if s.vars.get(k)]
        combat = None
        if s.combat:
            cb = s.combat
            enemies = []
            for m in cb["enemies"].values():
                md = c.monsters[m["kind"]]
                enemies.append({"id": m["id"], "kind": m["kind"], "name": m["name"],
                                "wound": e.wound_text(m) if not m["out"] else ("쓰러짐" if m["out"] == "dead" else "달아남"),
                                "out": m["out"], "ac": md["ac"], "type": md["type"],
                                "hp": m["hp"], "hp_max": m["hp_max"],
                                "conditions": [CONDITION_KO.get(k, k) for k in m["conditions"]],
                                "bloodied": m["hp"] * 2 <= m["hp_max"]})
            order = [h.name if o == "hero" else cb["enemies"][o]["name"] for o in cb["order"]]
            combat = {"encounter": cb["enc"], "name": c.encounters[cb["enc"]]["name"], "round": cb["round"],
                      "enemies": enemies, "order": order, "turn_index": cb["idx"], "turn": cb["turn"],
                      "dodging": cb["dodging"]}

        pending = game.pending
        plan = game.action_plan_view()
        planning = plan and plan["status"] in ("planning", "ready") and not (s.combat or s.ended)
        if pending:                                    # 확인 대기: 실행 / 취소 두 버튼만
            choices = [{"id": "__resolve__", "key": "1", "label": "실행: " + str(pending.get("label", "")),
                        "check": pending.get("check_text") or "", "group": "pending"},
                       {"id": "__cancel__", "key": "2", "label": "취소", "check": "", "group": "pending"}]
        elif planning:
            ref = {"plan_id": plan["id"], "revision": plan["revision"], "group": "pending"}
            choices = []
            for method in plan["methods"]:
                check = method.get("check") or {}
                needs = " 또는 ".join(method["requirements"])
                risk = f"난이도 {check['dc']} 판정 · 실패 시 추락 위험" if check.get("dc") else "판정 없음"
                if not method["satisfied"]:
                    needs = "준비물 부족 · " + needs
                elif method["id"] == "su_rope_down" and not s.vars.get("rope_anchored"):
                    needs = _rope_cost(s)
                choices.append({**ref, "id": "__method__", "method": method["id"],
                                "label": method["label"], "disabled": not method["satisfied"],
                                "check": " · ".join(filter(None, [needs, risk if method["satisfied"] else "",
                                     ("다음 단계에서 판정" if check else "선택하면 실행") if method["satisfied"] else ""]))})
            choices.append({**ref, "id": "__cancel_plan__", "label": "하강 계획 취소", "check": ""})
        else:
            choices = []
            for i, v in enumerate(game.shown()):
                row = {"id": v.id, "key": v.key or (str(i + 1) if i < 9 else ""), "label": v.label,
                       "check": v.check_text, "group": _group(v.id)}
                if v.id.startswith("descend:"):
                    row["revision"] = game.revision
                    if v.id == "descend:su_rope_down" and not s.vars.get("rope_anchored"):
                        row["check"] = _rope_cost(s) + " · 판정 없음"
                    elif v.check_text:
                        row["confirm"] = "밧줄 없이 내려가면 판정 실패 시 추락할 수 있습니다. 내려갈까요?"
                choices.append(row)
        inv = [{"id": i, "name": c.items[i]["name"], "count": n, "quest": bool(c.items[i].get("quest"))}
               for i, n in s.inventory.items() if n]
        room = c.encounters[s.combat["enc"]]["room"] if s.combat else s.room
        try:
            people = [name for name, _cid in game.nearby_npcs()]
        except Exception:
            people = []
        suggestions = []
        if not (pending or planning or s.combat or s.ended):
            for index, item in enumerate((game.suggestions or [])[:3]):
                if item.get("action_id"):
                    suggestions.append({"index": index, "kind": "action", "label": item.get("label") or item.get("text")})
                elif isinstance(item.get("text"), str):
                    suggestions.append({"index": index, "kind": "dialogue", "label": item["text"]})
        return {
            "scene": s.scene, "scene_title": c.scene_titles[s.scene], "scene_status": c.scene_status.get(s.scene),
            "room": room, "room_name": c.room_name(room), "minutes": s.minutes, "gold": fmt_money(s.gold_cp),
            "ended": s.ended, "checkpoint": e.checkpoint_label,
            # 결말 연출에 필요한 값만 끝난 뒤에 보낸다 (진행 중 비밀 플래그는 보내지 않음)
            "flags": sorted(s.flags & {"ending_toll", "ending_drain", "ending_flee", "answered_the_call"}) if s.ended else [],
            "keeper": (s.vars.get("bell_keeper"), "found_rota" in s.flags) if s.ended else None,
            "hero": {"id": h.id, "name": h.name, "cls": h.cls, "cls_ko": h.cls_ko, "species": h.species, "level": h.level,
                     "hp": h.hp, "max_hp": h.max_hp, "ac": e.armor_class(h),
                     "abilities": [{"id": a, "ko": ABILITY_KO[a], "score": h.score(a), "mod": h.mod(a)} for a in ABILITIES],
                     "conditions": [CONDITION_KO.get(k, k) for k in h.conditions],
                     "hd": f"{h.hd_left}/{h.hd_max} (d{h.hit_die})", "inspiration": h.heroic_inspiration,
                     "resources": _resources_ko(h.resources), "down": h.down,
                     "death_saves": h.conditions.get("dying") if isinstance(h.conditions.get("dying"), dict) else None},
            "inventory": inv, "clues": clues, "progress": progress,
            "visited": [c.room_name(r) for r in sorted(s.visited)], "visited_ids": sorted(s.visited),
            "combat": combat, "choices": choices, "pending": (pending or {}).get("type"),
            # 통합 노트북에서만 있는 칸
            "npc": game.npc, "people": people, "suggestions": suggestions, "status": game.last_status,
            "recommendations_pending": bool(game._active_recommendation_job_id),
            "revision": game.revision, "retry_turn_id": game.retryable_dialogue_turn_id()}


# ---------------------------------------------------------------- HTTP
def make_handler(web, web_dir=None):
    root = Path(web_dir or WEB).resolve()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                print("[연결 끊김] 응답을 보내기 전에 브라우저가 연결을 닫았습니다.", flush=True)

        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path == "/api/meta":
                    return self._send(200, web.meta())
                if url.path == "/api/state":
                    return self._send(200, web.state(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/diagnostics":
                    return self._send(200, web.diagnostics(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/transcript":
                    return self._send(200, web.transcript(parse_qs(url.query).get("sid", [""])[0]))
                if url.path == "/api/save":
                    return self._send(200, web.save(parse_qs(url.query).get("sid", [""])[0]))
            except KeyError as err:
                return self._send(404, {"error": str(err)})
            except (ValueError, RuntimeError, TypeError) as err:
                return self._send(400, {"error": str(err)})
            except RecursionError:
                return self._send(400, {"error": "저장 파일의 중첩 구조가 너무 깊습니다."})
            path = (root / url.path.lstrip("/")).resolve() if url.path != "/" else root / "index.html"
            if not str(path).startswith(str(root)) or not path.is_file():
                return self._send(404, {"error": "not found"})
            return self._send_file(path)

        def _send_file(self, path):
            """화면 파일 전송. 영상·그림·소리는 브라우저가 저장해 두고 구간 요청(Range)도 받는다.
            (전부 no-store에 통째로만 보내면 메인 영상이 반복될 때마다 다시 받느라 터널 위에서 멈춘다.)
            html·js·css는 고친 내용이 바로 보이도록 예전처럼 저장하지 않는다."""
            data = path.read_bytes()
            total = len(data)
            ctype = MIME.get(path.suffix, "application/octet-stream")
            media = path.suffix.lower() in MEDIA_SUFFIXES
            code, start, end = 200, 0, total - 1
            rng = self.headers.get("Range", "")
            if media and rng.startswith("bytes=") and "," not in rng:
                a, _, b = rng[6:].partition("-")
                try:
                    if a == "":                                   # bytes=-N : 끝에서 N바이트
                        start, end = max(total - int(b), 0), total - 1
                    else:
                        start, end = int(a), (int(b) if b else total - 1)
                    end = min(end, total - 1)
                    if start > end or start >= total:
                        raise ValueError
                    code = 206
                except ValueError:
                    try:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{total}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
            body = data[start:end + 1]
            try:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "public, max-age=3600" if media else "no-store")
                if media:
                    self.send_header("Accept-Ranges", "bytes")
                if code == 206:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass                                              # 영상 재생 중 브라우저가 구간 요청을 끊는 건 흔한 일이다

        def do_POST(self):
            url = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length") or 0)
                if length < 0 or (url.path == "/api/restore" and length > MAX_SAVE_BYTES + 4096):
                    raise ValueError("저장 파일이 너무 큽니다. 지원하는 최대 크기는 10 MB입니다.")
                body = json.loads(self.rfile.read(length).decode("utf-8-sig") or "{}")
                if not isinstance(body, dict):
                    raise ValueError("요청 내용을 확인하세요.")
                route = {"/api/new": web.new, "/api/choose": web.choose, "/api/restart": web.restart,
                         "/api/free": web.free, "/api/suggest": web.suggest, "/api/talk": web.talk,
                         "/api/developer": web.developer, "/api/retry": web.retry,
                         "/api/restore": web.restore,
                         "/api/dev/info": web.dev_info, "/api/dev/save": web.dev_save,
                         "/api/dev/restore": web.dev_restore, "/api/dev/talk": web.dev_talk,
                         "/api/dev/battle": web.dev_battle, "/api/dev/engine": web.dev_engine,
                         "/api/dev/endings": web.dev_endings, "/api/dev/grant": web.dev_grant, "/api/dev/go": web.dev_go,
                         "/api/dev/chapter": web.dev_chapter}.get(url.path)
                if not route:
                    return self._send(404, {"error": "not found"})
                return self._send(200, route(body))
            except KeyError as err:
                return self._send(404, {"error": str(err)})
            except (ValueError, RuntimeError, TypeError) as err:
                return self._send(400, {"error": str(err)})
            except RecursionError:
                return self._send(400, {"error": "저장 파일의 중첩 구조가 너무 깊습니다."})

    return Handler


# ---------------------------------------------------------------- 실행 (main.ipynb에서 부르는 함수)
_server = None


def _open_tunnel(port):
    """Colab에서 밖에서도 열리는 주소를 만든다 (cloudflared, 가입·토큰 필요 없음)."""
    import os, re, subprocess, time
    if not os.path.exists("/content/cloudflared"):
        subprocess.run("wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/"
                       "cloudflared-linux-amd64 -O /content/cloudflared && chmod +x /content/cloudflared",
                       shell=True, check=True)
    subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)      # 이전 터널이 있으면 끈다
    time.sleep(1)
    subprocess.Popen(f"/content/cloudflared tunnel --url http://localhost:{port} > /content/tunnel.log 2>&1", shell=True)
    for _ in range(40):
        time.sleep(2)
        found = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", open("/content/tunnel.log").read())
        if found:
            return found.group(0)
    return None


def _screen():
    """보여 줄 화면 폴더: React 빌드(react/out/index.html)가 있으면 그것, 없으면 기존 web/."""
    return REACT if (REACT / "index.html").is_file() else WEB


def launch(context=None, port=8000, tunnel=True, web_dir=None):
    """팀 출력 준비 → 게임 진행 객체 → 웹 서버 켜기. 주소를 돌려준다.
    web_dir: 보여 줄 화면 폴더. 비우면 react/out(빌드돼 있을 때), 없으면 기존 web/."""

    if db.is_configured():
        db.init_db()        # 입력 문장 저장 DB 초기화
        print("[DB] Neon 데이터베이스 초기화 완료")
    else:
        print("[DB] 연결 주소 없음 - DB 저장 기능 비활성화")

    global _server
    from outputs import app
    sessions = (app.create_sessions(context=context, load_model=False) if context is not None
                else app.create_sessions())
    web = BaeWeb(sessions)
    if _server is not None:                                 # 이전에 켠 서버가 있으면 끈다
        _server.shutdown()
        _server.server_close()
    ThreadingHTTPServer.allow_reuse_address = True
    _server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(web, web_dir or _screen()))
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    if tunnel and "google.colab" in sys.modules:
        url = _open_tunnel(port) or url
        print("※ 주소를 아는 사람은 누구나 이 Colab의 모델을 씁니다. 팀 안에서만 공유하세요.")
    print("게임 주소:", url)
    return url
