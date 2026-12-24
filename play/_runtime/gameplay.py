# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
"""게임 상태·행동·AI 대화를 연결합니다.

규칙 판정은 game.Engine, 대사 생성은 전달받은 출력 모듈이 담당합니다.
자연어로 제안된 행동은 확인을 받고, 버튼이나 **행동** 선언은 직접 실행합니다.
"""
from playsession.base import *  # noqa: F401,F403  (예전처럼 from gameplay import ... 가 되게 다시 내보냄)
from playsession.diagnostics import DiagnosticsMixin
from playsession.recommend import RecommendMixin
from playsession.requests import RequestsMixin
from playsession.developer import DeveloperMixin
from playsession.story import StoryMixin
from playsession.context import ContextMixin
from playsession.discovery import DiscoveryMixin
from playsession.record import RecordMixin
from playsession.render import RenderMixin
from playsession.choices import ChoicesMixin
from playsession.checks import ChecksMixin
from playsession.navigation import NavigationMixin
from playsession.routing import RoutingMixin
from playsession.sending import SendingMixin
from playsession.dialogue import DialogueMixin
from playsession.saving import SavingMixin


class PlaySession(DiagnosticsMixin, RecommendMixin, RequestsMixin, DeveloperMixin, StoryMixin, ContextMixin, DiscoveryMixin, RecordMixin, RenderMixin, ChoicesMixin, ChecksMixin, NavigationMixin, RoutingMixin, SendingMixin, DialogueMixin, SavingMixin):
    """접속자 한 명의 게임과 대화. 다른 접속자의 상태를 공유하지 않습니다."""


    def __init__(self, content, api, character, seed=None):
        content = extend_campaign(content)
        self.content, self.api = content, api
        self.engine = GameEngine(content=content, char_id=character, seed=seed)
        self.messages, self.histories, self.audit = [], {}, []
        self.engine._public_observation_messages = self.messages
        # 채팅 원문과 별도로 턴별 측정값을 보존합니다. 미측정 값은 None입니다.
        self.turn_records = []
        self._active_route_diagnostics = None
        self._failed_dialogue = None
        self.diagnostics_meta = {"schema": "trpg_output_diagnostics_1",
            "model": api.get("MODEL_NAME") if api else None, "code_sha256": None,
            "version_hash": api.get("_bae_loaded_runtime_fingerprint") if api else None,
            "model_digest": None, "quantization": None, "options": None, "output_version": None,
            "runtime_info": {}, "gpu": None}
        self._refresh_diagnostics_meta()
        self.npc = ""
        self.scene_focus_explicit = False  # 장면/게임 마스터를 직접 고른 상태
        self.pending = None
        self.revision = 0
        self.last_result = None
        self.debug = {}
        self.last_status = "게임을 시작했습니다."
        self.rule_mode = "available"
        self.suggestions = []
        self._recommendation_epoch = 0
        self._recommendation_cancel = CancellationEvent()
        self._pending_recommendation = None
        self._active_recommendation_job_id = None
        self.last_generation_seconds = 0.0
        self.action_generation_calls = 0
        self.turn_intent = None
        self.transaction_ledger = new_ledger()
        self.turn_needs_information = False
        self.turn_needs_state = False
        self.last_input_kind = None
        self.action_plan = None
        self.disclosure_obligations = []
        self.disclosure_state = {}
        self._current_input_before = None
        self._travel_transit = False
        # 되돌리기 기록은 현재 게임과 불러오기 이후의 이력에만 속합니다.
        self._game_id = token_urlsafe(12)
        self._history_epoch = 0
        self._developer_snapshots = []
        self._developer_snapshot_serial = 0
        self._restoring_developer_snapshot = False
        self.memory_session = api["create_memory_session"]() if api else None
        self._record(self.engine.opening, player_input="게임을 시작한다", opening_scene=True)
        auto = self.content.rooms[self.engine.s.room].get("auto_meet")
        if auto and auto in self.content.cards:
            card = self.content.cards[auto]
            approach = self._approach(card)
            if approach in {choice.id for choice in self.choices()}:
                self._record(self.engine.choose(approach), choice_id=approach,
                             player_input=self.content.choices[approach]["label"])
            else:
                self.talk_to(npc_name(card))
        self.refresh_suggestions()
        self._capture_developer_checkpoint("게임 시작")


    def close(self):
        self.cancel_recommendations()
        if self.api and self.memory_session:
            self.api["close_memory_session"](self.memory_session)


class PlaySessions:
    """목록 접근과 플레이어별 게임 변경을 서로 다른 잠금으로 보호합니다.

    lock은 짧은 등록·조회에만 사용합니다. 대화 생성이나 상태 변경을 실행하는
    호출자는 session_lock(token)을 사용하므로 다른 플레이어의 조회를 막지 않습니다.
    """

    def __init__(self, api=None, content=None):
        self.api = api
        # 화면과 각 게임이 같은 확장 정의를 읽고, 게임별 자료는 따로 복사합니다.
        self.content = extend_campaign(content or Content())
        self.games = OrderedDict()
        self.lock = RLock()
        self._session_locks = {}
        self._pins = {}

    def start(self, character, previous=None, seed=None):
        # 인물 준비·메모리 세션 생성은 목록 잠금 밖에서 진행합니다.
        game = PlaySession(self.content, self.api, character, seed)
        # 새 게임을 준비하지 못해도 진행 중인 이전 게임은 유지합니다.
        self.close(previous)
        retired = None
        full = False
        with self.lock:
            if len(self.games) >= 32:
                # 진행 중인 플레이어를 강제로 닫지 않습니다. 비어 있는 가장 오래된
                # 세션만 회수하며, 32개가 모두 처리 중이면 새 접속에 명확히 알립니다.
                for candidate in list(self.games):
                    if self._pins.get(candidate, 0):
                        continue
                    guard = self._session_locks[candidate]
                    if guard.acquire(blocking=False):
                        retired = (self.games.pop(candidate), guard)
                        self._session_locks.pop(candidate, None)
                        self._pins.pop(candidate, None)
                        break
                if retired is None:
                    full = True
            if not full:
                token = token_urlsafe(24)
                self.games[token] = game
                self._session_locks[token] = RLock()
                self._pins[token] = 0
        if full:
            game.close()
            raise ValueError("현재 처리 중인 여정이 많습니다. 잠시 후 다시 시작하세요.")
        if retired is not None:
            try:
                retired[0].close()
            finally:
                retired[1].release()
        return token

    def session_lock(self, token):
        """한 게임의 읽기·변경에 사용할 재진입 잠금을 반환합니다."""
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            return self._session_locks[token]

    def pin(self, token):
        """스트림의 화면 전송 사이에도 접속 회수 대상이 되지 않게 합니다."""
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            self._pins[token] += 1

    def unpin(self, token):
        with self.lock:
            if token in self._pins:
                self._pins[token] = max(0, self._pins[token] - 1)

    def get(self, token):
        with self.lock:
            if token not in self.games:
                raise ValueError("캐릭터를 선택하고 게임을 시작하세요.")
            self.games.move_to_end(token)
            return self.games[token]

    def close(self, token):
        with self.lock:
            guard = self._session_locks.get(token)
        if guard is None:
            return
        with guard:
            with self.lock:
                game = self.games.pop(token, None)
                self._session_locks.pop(token, None)
                self._pins.pop(token, None)
            if game:
                game.close()
