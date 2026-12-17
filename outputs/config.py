# AI 모델·생성 설정 관리
# 모델·서버 주소와 출력 길이의 기본값을 관리합니다.
# 출력 — 배준호 · 마지막 수정: 2026-12-16 17:07 (한국시간)
from collections.abc import Mapping
import importlib

OUTPUT_VERSION = "output-installed-gear-combat-help-r19-20261216"
BASELINE_VERSION = "output-structural-fixes-20261207"
LAST_MODIFIED_KST = "2026-12-16 17:07"
RUNTIME_MANIFEST_SHA256 = "53daee21edbc7a2b5c3c0a473a13b59b093d07d9b99264661f3fd4358457bc5e"

# 팀 공통 코드에 없는 출력 설정입니다. 새 모델을 설치하거나 GPU를 변경하지 않습니다.
DEFAULTS = {
    "NUM_CTX": 8192,
    "OLLAMA_KEEP_ALIVE": "30m",
    "MAX_NEW_TOKENS": 384,
    "MAX_INPUT_CHARACTERS": 24000,
    "HISTORY_MESSAGES": 12,
    "SUGGESTION_COUNT": 2,
    "DO_SAMPLE": False,
    "TEMPERATURE": .7,
    "TOP_P": .8,
    "TOP_K": 20,
    # 12-17 본문 생성 모델: "ollama"(GEN_MODEL, 키 없이 무료, 팀 기본) 또는 "gemini"(상용, 키는 준비 때 한 번 입력)
    # Gemini는 노트북에서만 켬: app.prepare(config_overrides={"LLM": "gemini"})
    "LLM": "ollama",
    "GEMINI_MODEL": "gemini-3.1-flash-lite",   # 룰북 실험40~41에서 고른 모델 (버전 박힌 이름)
    "THINK": "low",                            # 생각 정도: minimal은 긴 규칙(없는 인물 지어내지 않기 등)을 흘려서 low로 (12-17)
}
_NAMESPACE_NAMES = {"GEN_MODEL": "MODEL_NAME", "OLLAMA_URL": "OLLAMA_BASE_URL", "NUM_CTX": "OLLAMA_NUM_CTX"}


def resolve(overrides=None):
    """common.config를 읽고 명시한 출력 설정만 덮어씁니다.

    예: resolve({"OLLAMA_URL": "http://127.0.0.1:11444"}).
    이식된 출력 폴더는 팀 Code 저장소 안에서 사용합니다.
    """
    try:
        team = importlib.import_module("common.config")
    except ModuleNotFoundError as error:
        if error.name not in {"common", "common.config"}:
            raise
        raise RuntimeError("팀 Code 폴더에서 실행하세요. common/config.py가 필요합니다.") from error
    values = dict(DEFAULTS)
    for key in (*DEFAULTS, "GEN_MODEL", "OLLAMA_URL"):
        if hasattr(team, key):
            values[key] = getattr(team, key)
    if overrides is not None:
        if not isinstance(overrides, Mapping):
            raise TypeError("출력 설정은 이름과 값의 dict로 전달하세요.")
        unknown = set(overrides) - set(DEFAULTS) - {"GEN_MODEL", "OLLAMA_URL"}
        if unknown:
            raise ValueError("지원하지 않는 출력 설정: " + ", ".join(sorted(unknown)))
        values.update(overrides)
    if not isinstance(values.get("GEN_MODEL"), str) or not values["GEN_MODEL"].strip():
        raise ValueError("common.config.GEN_MODEL에 생성 모델 이름을 지정하세요.")
    if not isinstance(values.get("OLLAMA_URL"), str) or not values["OLLAMA_URL"].startswith(("http://", "https://")):
        raise ValueError("common.config.OLLAMA_URL에 Ollama 주소를 지정하세요.")
    values["GEN_MODEL"] = values["GEN_MODEL"].strip()
    values["OLLAMA_URL"] = values["OLLAMA_URL"].rstrip("/")
    for key in ("NUM_CTX", "MAX_NEW_TOKENS", "MAX_INPUT_CHARACTERS", "HISTORY_MESSAGES", "SUGGESTION_COUNT", "TOP_K"):
        if type(values[key]) is not int or values[key] <= 0:
            raise ValueError(key + "는 양의 정수여야 합니다.")
    if values["NUM_CTX"] <= values["MAX_NEW_TOKENS"]:
        raise ValueError("NUM_CTX는 MAX_NEW_TOKENS보다 커야 합니다.")
    if type(values["DO_SAMPLE"]) is not bool:
        raise ValueError("DO_SAMPLE은 True 또는 False여야 합니다.")
    if not 1 <= values["SUGGESTION_COUNT"] <= 3:
        raise ValueError("SUGGESTION_COUNT는 1~3이어야 합니다.")
    if values["LLM"] not in ("gemini", "ollama"):
        raise ValueError('LLM은 "gemini" 또는 "ollama"여야 합니다.')
    if not isinstance(values["OLLAMA_KEEP_ALIVE"], str) or not values["OLLAMA_KEEP_ALIVE"].strip():
        raise ValueError("OLLAMA_KEEP_ALIVE에 유지 시간을 지정하세요.")
    for key in ("TEMPERATURE", "TOP_P"):
        if isinstance(values[key], bool) or not isinstance(values[key], (int, float)):
            raise ValueError(key + "는 숫자여야 합니다.")
    if not 0 <= values["TEMPERATURE"] <= 2 or not 0 < values["TOP_P"] <= 1:
        raise ValueError("TEMPERATURE는 0~2, TOP_P는 0보다 크고 1 이하여야 합니다.")
    return values


def namespace_values(settings):
    """공통 설정 이름을 기존 출력 함수가 쓰는 이름과 연결합니다."""
    values = dict(settings)
    values.update({_NAMESPACE_NAMES[key]: settings[key] for key in _NAMESPACE_NAMES})
    values["OUTPUT_VERSION"] = OUTPUT_VERSION
    return values
