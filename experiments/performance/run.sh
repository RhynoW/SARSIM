#!/bin/bash
# 依序執行、交錯場景，讓網路狀況變化平均影響兩景
export PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
for i in $(seq 1 ${1:-15}); do for s in 10552272 10574230; do timeout 400 python measure.py $s $i raw.jsonl; done; done
