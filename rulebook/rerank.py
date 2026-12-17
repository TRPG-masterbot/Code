# 리랭커 (R1) : 질문과 후보를 한 쌍씩 점수 매겨 다시 줄 세우기
import threading

from rulebook import config

model = None                            # 처음 쓸 때 한 번만 불러옴
loaded = None                           # 지금 불러온 모델 이름 (RERANK_MODEL이 바뀌면 다시 불러옴)
LOCK = threading.Lock()


def ready():                            # 리랭커 모델 불러오기 (GPU 있으면 GPU, 절반 정밀도로 메모리 절약)
    global model, loaded
    with LOCK:
        if loaded != config.RERANK_MODEL:
            from sentence_transformers import CrossEncoder   # 리랭커를 켤 때만 torch를 불러옴 (끄면 RAM·시간 그대로)
            if model is not None:                            # 앞 모델을 GPU에서 내림 (실험에서 모델을 바꿀 때)
                import torch
                model = None
                torch.cuda.empty_cache()
            model = CrossEncoder(config.RERANK_MODEL, max_length=512,
                                 model_kwargs={"torch_dtype": "float16"})
            loaded = config.RERANK_MODEL
        return model


def top(question, chunks, k=5):         # 질문 + 후보들 → 리랭커 점수 높은 순 k개
    pairs = [(question, c["text"]) for c in chunks]
    s = ready().predict(pairs)
    order = sorted(range(len(chunks)), key=lambda i: -s[i])
    return [chunks[i] for i in order[:k]]
