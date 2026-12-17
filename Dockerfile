FROM node:24-bookworm-slim AS web
WORKDIR /src
COPY package*.json tsconfig.json index.html ./
RUN npm ci --no-audit --no-fund
COPY src ./src
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DESK_DATA=/var/lib/desk DESK_WORKERS=2
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 libgomp1 libxcb1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 desk \
    && install -d -o desk -g desk /var/lib/desk
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && python -c "from rapidocr_onnxruntime import RapidOCR; RapidOCR()"
COPY desk ./desk
COPY --from=web /src/dist ./dist
USER desk
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','8000')+'/api/health',timeout=3)"
CMD ["sh","-c","exec python -m uvicorn desk.api:app --no-access-log --host 0.0.0.0 --port ${PORT:-8000}"]
