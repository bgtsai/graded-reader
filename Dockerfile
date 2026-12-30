# 跑在 NAS 這類一直開著的主機上（graded_reader/nas.py）。先做好 build/out/dict.db、web/vendor、web-old（CLAUDE.md 的「開發」），再 docker build。
ARG BASE=python:3.13-slim
FROM ${BASE} AS llama
# 跑模型的 llama.cpp：跟 PC 版（graded_reader/download.py 的 ITEMS）同一版。有顯示卡走 Vulkan，沒有就用處理器
RUN python -c "import urllib.request as u, hashlib, io, tarfile; b = u.urlopen('https://github.com/ggml-org/llama.cpp/releases/download/b13418/llama-b13418-bin-ubuntu-vulkan-x64.tar.gz').read(); assert hashlib.sha256(b).hexdigest() == '07d460140ef88c75309d2052c8bf76c85bad5260976e8b1610e94fd4e31cc7f5'; tarfile.open(fileobj=io.BytesIO(b)).extractall('/tmp/llama', filter='data')" && mkdir /opt/llama && cp -a "$(dirname "$(find /tmp/llama -name llama-server)")"/. /opt/llama

FROM ${BASE}
WORKDIR /app
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends libgomp1 libvulkan1 mesa-vulkan-drivers >/dev/null && rm -rf /var/lib/apt/lists/*
COPY --from=llama /opt/llama /opt/llama
COPY requirements.txt .
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt
COPY . .
# 少一個，開起來才發現就太晚了
RUN test -s build/out/dict.db && test -s web/vendor/reader.js && test -s web/vendor/opencc.js && test -s web-old/web/vendor/reader.js && python -m compileall -q graded_reader && mkdir -p /data && chmod 777 /data
ENV GRADED_READER_HOST=1 GRADED_READER_DATA=/data GRADED_READER_BOOKS=/books GRADED_READER_CALIBRE=/calibre GRADED_READER_LLAMA=/opt/llama PYTHONUNBUFFERED=1 HOME=/data
VOLUME /data
EXPOSE 43217
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:43217/pair', timeout=8)"]
CMD ["python", "-m", "graded_reader"]
