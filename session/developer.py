"""개발자 패널(톱니바퀴) 기능. 모두 게임 엔진의 개발자 모드가 켜져 있을 때만 받는다.

  GameService가 이 클래스를 물려받아 _guard · get · _run · reply를 같이 쓴다.
"""


class Developer:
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
