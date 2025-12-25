FROM python:3.12-slim

RUN apt-get update -qq \
    && apt-get install -y -qq --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir --quiet -r requirements.txt

COPY . .

CMD uvicorn worker:app --host 0.0.0.0 --port $PORT
