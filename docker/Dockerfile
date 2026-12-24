# 게임 서버 이미지 (모델은 ollama 컨테이너가 돌리고, 여기는 CPU만 씀)
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    ANONYMIZED_TELEMETRY=False \
    HF_HOME=/data/hf

# e5 임베딩은 CPU로 충분 → CPU용 torch를 먼저 깔아 CUDA 패키지(수 GB)를 피함
COPY requirements.txt .
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir -r requirements.txt \
 && pip install --no-cache-dir python-dotenv "psycopg[binary]>=3.2,<3.4"   # database/db.py (main.ipynb와 같은 버전)

COPY common common
COPY database database
COPY auth auth
COPY rulebook rulebook
COPY scenario scenario
COPY inputs inputs
COPY outputs outputs
COPY web web
COPY react/out react/out
COPY docker/run.py run.py

EXPOSE 8000
CMD ["python", "run.py"]
