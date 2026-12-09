# 임베딩 + Chroma 저장 (v5 ##5)
# ready()를 한 번 부르면 아래 값들이 채워짐. 다른 파일은 store.chunks처럼 꺼내 씀
import chromadb
from sentence_transformers import SentenceTransformer

from scenario import config, cards, split, chunks as chunkmaker

model = None        # 임베딩 모델 (처음 쓸 때 한 번 불러옴)
allcards = []       # 카드 전체 166장
rooms = {}          # 방 id → 한글 이름표
searchcards = []    # 검색 대상 카드 (player_text가 있는 카드)
chunks = []         # 검색용 청크 (카드 1장 = 1개)
card_by_id = {}     # id로 카드 원본을 바로 찾기 위한 사전
collection = None   # Chroma 컬렉션
client = None       # Chroma 클라이언트 (입력 파트의 의도 인덱스도 같은 클라이언트를 씀)


def embed(texts, kind="passage"):   # 글 여러 개 → 벡터 여러 개. 모델을 바꾸려면 이 함수만 고치면 됨
    global model                    # kind: 저장할 글은 "passage", 질문은 "query" (e5 모델이 요구하는 머리말)
    if model is None:
        model = SentenceTransformer(config.EMBED_NAME)
    vectors = model.encode([kind + ": " + t for t in texts],
                           normalize_embeddings=True, show_progress_bar=False,
                           batch_size=config.BATCH)
    return vectors.tolist()


def ready():                        # 카드 읽기 → 나누기 → 청크 → 임베딩 → Chroma (메모리에만 저장)
    global allcards, rooms, searchcards, chunks, card_by_id, collection, client

    allcards, rooms = cards.load()
    searchcards = split.split(allcards)
    chunks = chunkmaker.make(searchcards, rooms)
    card_by_id = {c["id"]: c for c in allcards}

    vectors = embed([ch["text"] for ch in chunks], "passage")

    client = chromadb.Client()      # 메모리에만 저장 (런타임을 끄면 사라짐)
    collection = client.get_or_create_collection(
        name=config.COLLECTION,
        metadata={"hnsw:space": "cosine"},
    )
    collection.upsert(
        ids=[ch["id"] for ch in chunks],
        documents=[ch["text"] for ch in chunks],
        embeddings=vectors,
    )
    print("시나리오 준비 완료: 카드", len(allcards), "장 / 검색 청크", len(chunks), "개")
