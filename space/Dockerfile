FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
WORKDIR /home/user/app
COPY --chown=user iceye_web/requirements.txt iceye_web/requirements.txt
RUN pip install --no-cache-dir -r iceye_web/requirements.txt && python -c "import rasterio, cv2, pyproj, flask"
COPY --chown=user . .
RUN chown user iceye_web
USER user
ENV ICEYE_DATA_DIR=/home/user/app/data ICEYE_SYNC_INTERVAL=900 ICEYE_TILE_CACHE_DIR=/tmp/tile_cache OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1
WORKDIR /home/user/app/iceye_web
EXPOSE 7860
# 單一 worker：圖磚快取與要求合併都在同一程序內
# keep-alive：預設 2 秒會與前方代理重用連線衝突，造成零星 502
CMD ["gunicorn", "--bind", "0.0.0.0:7860", "--worker-class", "gthread", "--workers", "1", "--threads", "24", "--timeout", "180", "--keep-alive", "75", "app:create_app()"]
