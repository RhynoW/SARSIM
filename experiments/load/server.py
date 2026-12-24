"""以 24 個執行緒提供服務，模擬公開版 Gunicorn 設定：python server.py <埠>"""
import sys, logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "iceye_web"))
from werkzeug.serving import make_server
from app import create_app
logging.getLogger("werkzeug").setLevel(logging.ERROR)
s = make_server("127.0.0.1", int(sys.argv[1]), create_app(), threaded=True)
pool = ThreadPoolExecutor(24)
s.process_request = lambda request, address: pool.submit(s.process_request_thread, request, address)
s.serve_forever()
