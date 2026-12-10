# 리랭커 (R1) : 질문과 후보를 한 쌍씩 점수 매겨 다시 줄 세우기
import threading

from rulebook import config

model = None                            # 처음 쓸 때 한 번만 불러옴
LOCK = threading.Lock()


def ready():                            # 리랭커 모델 불러오기 (GPU 있으면 GPU, 절반 정밀도로 메모리 절약)
    global model
    with LOCK:
        if model is None:
            from sentence_transformers import CrossEncoder   # 리랭커를 켤 때만 torch를 불러옴 (끄면 RAM·시간 그대로)
            model = CrossEncoder(config.RERANK_MODEL, max_length=512,
                                 model_kwargs={"torch_dtype": "float16"})
        return model


def top(question, chunks, k=5):         # 질문 + 후보들 → 리랭커 점수 높은 순 k개
    pairs = [(question, c["text"]) for c in chunks]
    s = ready().predict(pairs)
    order = sorted(range(len(chunks)), key=lambda i: -s[i])
    return [chunks[i] for i in order[:k]]
