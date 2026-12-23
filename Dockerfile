FROM python:3.12-slim-bookworm

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV VAULT=/data/vault
ENV OPENBLAS_NUM_THREADS=1

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd -g 10001 vault && useradd -u 10001 -g vault vault

RUN mkdir /data && chown vault:vault /data

COPY app.py assistant.py extract.py gateway.py gemini.py indexer.py models.py storage.py ./

COPY static/ ./static/

USER 10001:10001

EXPOSE 5050

CMD ["python","-c","from app import app; from waitress import serve; serve(app,host='0.0.0.0',port=5050,threads=8,connection_limit=100)"]
