FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
WORKDIR /home/user/app
COPY --chown=user iceye_web/requirements.txt iceye_web/requirements.txt
RUN pip install --no-cache-dir -r iceye_web/requirements.txt && python -c "import rasterio, cv2, pyproj, flask"
COPY --chown=user . .
RUN chown user iceye_web
USER user
ENV ICEYE_DATA_DIR=/home/user/app/data ICEYE_SYNC_INTERVAL=900 ICEYE_TILE_CACHE_DIR=/tmp/tile_cache OPENBLAS_NUM_THREADS=1 PYTHONUNBUFFERED=1 ICEYE_SIMULATOR=public WARP_CACHE_PATH=/home/user/warp_cache
# 先編譯模擬核心，訪客第一次模擬就不必等；失敗時網站其他功能不受影響
RUN python -c "import sys; sys.path.insert(0, 'simulator'); import numpy as np, sar; v = np.array([[0,0,0],[1,0,0],[0,1,0],[0,0,1]], float); f = np.array([[0,2,1],[0,1,3],[1,2,3],[0,3,2]]); print(sar.simulate(v, f, [20,20,20])['info']['device'])" || echo "SAR simulator is not available"
WORKDIR /home/user/app/iceye_web
EXPOSE 7860
# 單一 worker：圖磚快取與要求合併都在同一程序內
# keep-alive：預設 2 秒會與前方代理重用連線衝突，造成零星 502
CMD ["gunicorn", "--bind", "0.0.0.0:7860", "--worker-class", "gthread", "--workers", "1", "--threads", "24", "--timeout", "180", "--keep-alive", "75", "app:create_app()"]
