# 출력 기능 실행 관리
# 핵심 소스의 모델·대화 기록·잠금을 같은 실행 공간에서 관리합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-18 09:58 (한국시간)
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from threading import RLock
import hashlib
import importlib
import json
import linecache
import re
import subprocess
import sys
import time
import types

from . import config

_SINGLETON = None
_LOCK = RLock()
_MODULE_NAME = "play._shared_execution_context"
# 한 이름 공간에 이 순서대로 실행한다 (대화 맥락 4개 → 응답 생성 5개 순서가 원래 conversation.py → generation.py)
_ROLES = ("configuration.py", "connection.py",
          "disclosure.py", "framing.py", "messages.py", "npcmessages.py",
          "responses.py", "answers.py", "results.py", "information.py", "bridge.py",
          "recommendations.py")


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


@contextmanager
def _without_bytecode():
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = previous


def _verified_runtime(root):
    raw = (root / "runtime-manifest.json").read_bytes()
    if _sha(raw) != config.RUNTIME_MANIFEST_SHA256:
        raise RuntimeError("출력 실행 파일 목록의 버전이 다릅니다. 같은 play 묶음을 사용하세요.")
    manifest = json.loads(raw)
    for name, expected in manifest["files"].items():
        path = (root / name).resolve()
        if not path.is_relative_to(root):
            raise RuntimeError("출력 폴더 밖을 가리키는 실행 파일입니다.")
        value = path.read_bytes()
        if len(value) != expected["bytes"] or _sha(value) != expected["sha256"]:
            raise RuntimeError("출력 실행 파일 검증 실패: " + name)
    return manifest, _sha(raw)


def _verified_sources(root):
    data = json.loads((root / "source-manifest.json").read_text(encoding="utf8"))
    for name in _ROLES:
        expected = data["files"]["_core/" + name]
        raw = (root / name).read_bytes()
        if len(raw) != expected["bytes"] or _sha(raw) != expected["sha256"]:
            raise RuntimeError("역할별 출력 소스의 버전이 다릅니다: " + name)
    return data


def _roots(manifest):
    """목록에 있는 최상위 모듈·패키지 이름 (gameplay, playsession, game …)."""
    names = {Path(name).stem for name in manifest["files"] if "/" not in name and name.endswith(".py")}
    names |= {name.split("/")[0] for name in manifest["files"] if name.count("/") == 1 and name.endswith("/__init__.py")}
    names.add("game")
    return names


def _assert_runtime_ownership(root, manifest):
    names = _roots(manifest)
    for name, module in tuple(sys.modules.items()):
        if name.split(".", 1)[0] not in names:
            continue
        filename = getattr(module, "__file__", None)
        if filename and not Path(filename).resolve().is_relative_to(root):
            raise RuntimeError("다른 출력 버전의 모듈이 이미 실행 중입니다. 새 런타임에서 연결하세요: " + name)


class OutputContext:
    """한 실행 프로세스의 출력 함수·모델·팀 연결을 보관합니다.

    게임별 상태와 기억은 기존 PlaySessions가 분리합니다. 프로세스 안에서 다른
    버전의 출력 컨텍스트를 섞거나 실행 중인 모델 설정을 바꾸지는 않습니다.
    """

    def __init__(self, settings):
        self.settings = dict(settings)
        self.package_path = Path(__file__).resolve().parent
        self.runtime_path = (self.package_path / "_runtime").resolve()
        self.source_path = self.package_path / "_core"
        self.manifest, manifest_sha = _verified_runtime(self.runtime_path)
        self.source_manifest = _verified_sources(self.source_path)
        _assert_runtime_ownership(self.runtime_path, self.manifest)
        if _MODULE_NAME in sys.modules:
            raise RuntimeError("출력 실행 컨텍스트가 이미 있습니다. get_context()를 사용하세요.")
        self._lock = RLock()
        self._bound = False
        self._api = None
        self._model_prepared = False
        module = types.ModuleType(_MODULE_NAME)
        module.__file__ = str(self.source_path / "configuration.py")
        self.namespace = module.__dict__
        self.namespace.update(config.namespace_values(self.settings))
        self.namespace.update(json=json, re=re, time=time,
                              BAE_TEAM_BINDINGS={"json": json, "re": re, "time": time},
                              BAE_RUNTIME_PATH=str(self.runtime_path),
                              BAE_RUNTIME_PREPARE_INFO={
                                  "source": "Code/play/_runtime", "network_download": False,
                                  "files_fetched": 0, "verified_files": len(self.manifest["files"]),
                                  "manifest_sha256": manifest_sha,
                                  "baseline_version": config.BASELINE_VERSION,
                              })
        sys.modules[_MODULE_NAME] = module
        runtime_text = str(self.runtime_path)
        added_path = runtime_text not in sys.path
        if added_path:
            sys.path.insert(0, runtime_text)
        try:
            with _without_bytecode():
                for role in _ROLES:
                    self._execute(self.source_path / role)
                    if role == "configuration.py":
                        self.namespace.update(config.namespace_values(self.settings))
        except BaseException:
            sys.modules.pop(_MODULE_NAME, None)
            if added_path:
                sys.path.remove(runtime_text)
            raise

    def _execute(self, path):
        source = path.read_text(encoding="utf8")
        linecache.cache[str(path)] = (len(source), None, source.splitlines(True), str(path))
        exec(compile(source, str(path), "exec"), self.namespace)


    def bind(self, search_rag, handoff_builder, scenario_cards=None, can_search=None, *, settings=None):
        """현재 팀의 검색·전달 JSON·공개 조건 함수를 명시적으로 연결합니다."""
        if not callable(search_rag) or not callable(handoff_builder) or not callable(can_search):
            raise TypeError("팀 검색·JSON 생성·공개 조건 함수가 필요합니다.")
        if not isinstance(scenario_cards, dict) or not scenario_cards:
            raise TypeError("scenario.store.card_by_id를 준비해 전달하세요.")
        selected = self.settings if settings is None else config.resolve(settings)
        if selected != self.settings:
            raise ValueError("구성된 출력 설정과 팀 연결 설정이 다릅니다. 새 런타임에서 연결하세요.")
        with self._lock:
            if self._bound:
                ns = self.namespace
                if (ns["search_rag"] is not search_rag or ns["build_llm_handoff"] is not handoff_builder
                        or ns["can_search"] is not can_search or ns["card_by_id"] != scenario_cards):
                    raise ValueError("실행 중인 출력에 다른 팀 연결을 섞을 수 없습니다.")
                return ns["get_handoff"]
            self.namespace.update(search_rag=search_rag, build_llm_handoff=handoff_builder,
                                  card_by_id=scenario_cards, can_search=can_search)
            result = self.namespace["bind_team_backend"](
                search_rag, handoff_builder, scenario_cards=scenario_cards,
                can_search=can_search, settings=self.settings)
            self._bound = True
            return result

    def build_api(self):
        """게임·웹 서버가 쓸 출력 API를 만듭니다. 모델 로딩이나 서버 실행은 하지 않습니다."""
        with self._lock:
            if not self._bound:
                raise RuntimeError("play.connect에서 팀 입력·시나리오 자료를 먼저 연결하세요.")
            if self._api is not None:
                return self._api
            existing_guard = sys.modules.get("response_guard")
            if existing_guard is not None and getattr(existing_guard, "_outputs_context", None) is not self:
                raise RuntimeError("다른 출력 버전의 응답 검사기가 있습니다. 새 런타임에서 연결하세요.")
            self.namespace["_define_api_bridge"]()
            self._api = self.namespace["_bae_build_api"](self.namespace)
            sys.modules["response_guard"]._outputs_context = self
            return self._api

    def import_runtime(self, name):
        """확인한 출력 패키지에서 화면·게임 모듈을 불러옵니다."""
        roots = _roots(self.manifest)
        if name.split(".", 1)[0] not in roots:
            raise ValueError("출력 실행 모듈이 아닙니다: " + name)
        _assert_runtime_ownership(self.runtime_path, self.manifest)
        with _without_bytecode():
            module = importlib.import_module(name)
        filename = getattr(module, "__file__", None)
        if filename and not Path(filename).resolve().is_relative_to(self.runtime_path):
            raise RuntimeError("다른 경로에서 실행 모듈을 불러왔습니다: " + name)
        return module

    def prepare_model(self):
        """설치된 실제 Ollama 모델과 GPU 상태를 확인합니다. pull은 하지 않습니다."""
        with self._lock:
            api = self.build_api()
            if self._model_prepared:
                return self.namespace["output_model"]
            info = {"gpu": None}
            try:
                detected = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                    capture_output=True, text=True, timeout=5)
                if detected.returncode == 0:
                    info["gpu"] = detected.stdout.strip() or None
            except (OSError, subprocess.TimeoutExpired):
                pass
            environment = self.import_runtime("execution_environment")
            in_colab = "google.colab" in sys.modules
            info.update(environment.validate_execution_target(info["gpu"], in_colab=in_colab))
            with _without_bytecode():
                backend = self.namespace["load_output_model"]()
            info.update(model=backend.model, model_digest=backend.digest,
                        quantization=backend.details.get("quantization_level"))
            try:
                loaded_models = backend._json("/api/ps")
            except Exception:
                loaded_models = None
            info.update(environment.validate_model_gpu_placement(
                loaded_models, model=backend.model, digest=backend.digest, in_colab=in_colab))
            self.namespace["_OUTPUT_RUNTIME_INFO"].update(info)
            api["output_model"] = backend
            self._model_prepared = True
            print("출력 연결 준비 | 모델:", info["model"], "| 양자화:", info["quantization"],
                  "| 실제 GPU:", info["gpu"] or "확인할 수 없음", flush=True)
            return backend


def get_context(config_overrides=None):
    """프로세스당 하나의 출력 컨텍스트를 가져옵니다. 호출만으로 모델은 로딩되지 않습니다."""
    global _SINGLETON
    with _LOCK:
        if _SINGLETON is None:
            _SINGLETON = OutputContext(config.resolve(config_overrides))
        elif config_overrides is not None and config.resolve(config_overrides) != _SINGLETON.settings:
            raise ValueError("이미 준비된 출력 설정과 다릅니다. 새 런타임에서 연결하세요.")
        return _SINGLETON
