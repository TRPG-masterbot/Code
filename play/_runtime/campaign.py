# 출력 — 배준호 · 마지막 수정: 2026-12-11 18:05 (한국시간)
"""의뢰·소개·탐사·보고에 따른 캠페인 진행 상태를 관리합니다."""
from campaignparts.base import *  # noqa: F401,F403  (예전처럼 from campaign import ... 가 되게 다시 내보냄)
from campaignparts.rules import ChapterRulesMixin
from campaignparts.flow import ChapterFlowMixin


class CampaignProgressionMixin(ChapterRulesMixin, ChapterFlowMixin):
    """원본 엔진에 없는 시나리오 연결만 보조합니다. 규칙 계산은 원본 함수를 씁니다."""


