# 키워드 검색 BM25 (v1.9 Ex08): 임베딩은 뜻, BM25는 글자 그대로의 단어를 비교
import re
import math
from collections import Counter
import numpy as np

# 불용어: 너무 흔해서 검색에 도움이 안 되는 단어
STOP = set("a an the of to in on and or is are be can you your it its as at by for with that this if when how what do does".split())


def tokenize(text):                 # 글 → 단어 목록: "How does Prone work?" → ["prone", "work"]
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if w not in STOP]


class BM25:
    # 점수가 높아지는 경우: 단어가 많이 나옴(tf) + 드문 단어(idf) + 짧은 청크(len)
    # k1: 단어가 많이 나올 때 점수가 얼마나 오를지, b: 긴 청크를 얼마나 깎을지
    def __init__(self, docs, k1=1.5, b=0.75):      # 청크들의 단어 통계 미리 계산
        self.k1 = k1
        self.b = b
        self.tf = [Counter(d) for d in docs]       # 청크마다 단어별 등장 횟수
        self.len = np.array([len(d) for d in docs], dtype="float32")   # 청크마다 단어 수
        self.avg = self.len.mean()                 # 평균 단어 수

        df = Counter()                             # 단어별로 그 단어가 나오는 청크 수
        for d in docs:
            for w in set(d):
                df[w] += 1

        total = len(docs)                          # idf: 드문 단어일수록 큰 값
        self.idf = {}
        for w, n in df.items():
            self.idf[w] = math.log(1 + (total - n + 0.5) / (n + 0.5))

        self.scale = 1 - self.b + self.b * self.len / self.avg   # 길이 보정 (긴 청크일수록 큼), 청크마다 미리 계산
        self.post = {}                             # 단어 → [(청크 번호, 등장 횟수)]: 그 단어가 있는 청크만 바로 찾기
        for i, tf in enumerate(self.tf):
            for w, f in tf.items():
                self.post.setdefault(w, []).append((i, f))

    def scores(self, query):                       # 질문 → 청크마다 점수
        s = np.zeros(len(self.tf), dtype="float32")
        for w in set(tokenize(query)):
            if w not in self.idf:                  # 룰북에 없는 단어는 건너뜀
                continue
            for i, f in self.post[w]:              # 그 단어가 나온 청크만 (전체 청크를 다 돌지 않음)
                s[i] += self.idf[w] * f * (self.k1 + 1) / (f + self.k1 * self.scale[i])
        return s
