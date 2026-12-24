"""게임 세션 서비스: 화면 요청 하나를 팀 게임 진행(gameplay.PlaySession) 호출로 바꾸고 결과를 화면용 JSON으로 만든다.

  - HTTP는 모른다 (web/server.py가 경로를 보고 여기 함수를 부른다).
  - 판정·이동·대화·추천은 모두 팀 PlaySession이 한다.
"""
import json
import logging
import re
import threading
import traceback
from contextlib import nullcontext

import psycopg

from database import db
from web.view import (ABILITIES, ABILITY_KO, CONDITION_KO, FAIL_PREFIXES, FLAG_KO, PORTRAIT_KEY, SILENT_KINDS,
                      SKILL_KO, VAR_KO, _body, _ending_flags, _group, _plain, _resources_ko, _rope_cost,
                      _title, _web_content, fmt_money)

MAX_SAVE_BYTES = 10_000_000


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

