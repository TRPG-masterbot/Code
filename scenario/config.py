# 시나리오 RAG 설정값 (서버·모델은 common/config.py)
# 노트북에서 바꿀 때: from scenario import config → config.ROOM_ONLY = False

CARDS = "outputs/_runtime/game/data/cards.json"   # Code 저장소 안 카드 파일 (게임 엔진과 같은 파일 하나만 씀)
                                                  # 시나리오 카드 166장 + 방 이름표

EMBED_NAME = "intfloat/multilingual-e5-small"   # 시나리오 임베딩 모델 (가벼운 기본 모델, 골든셋 평가를 거친 설정)
                                                # 다른 모델로 바꿀 때는 store.py의 embed()만 고치면 됨
COLLECTION = "scenario_cards"     # Chroma 컬렉션 이름
BATCH = 32                        # 임베딩 한 번에 보낼 글 수

ROOM_ONLY = True                  # True: 지금 서 있는 방의 카드와 방 없는 카드(엔딩)만 검색 / False: 가 본 방 전체
