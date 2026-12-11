ARG BASE_IMAGE=pytorch/pytorch:2.6.0-cuda12.4-cudnn9-runtime
FROM ${BASE_IMAGE}

WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN python3 -m pip install --no-cache-dir -r /app/requirements.txt

COPY pipeline/ /app/pipeline/
COPY upstream/MOSS-Image/ /app/upstream/MOSS-Image/
COPY runtime/ /app/runtime/
COPY web/ /app/web/
COPY library/ /app/library/
COPY server.py config.example.json /app/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1 \
    MOSS_MODELS=/models \
    MOSS_LIBRARY=/app/library \
    MOSS_HOST=0.0.0.0 \
    MOSS_OUTPUT=/output \
    MOSS_DATA=/data \
    MOSS_CONFIG=/data/config.json

RUN MOSS_CPU=1 python3 -c "import sys; sys.path.insert(0, 'pipeline'); import bootstrap; from moss_native import loaders; import flask, requests, PIL; print('MOSS runtime imports verified')"

EXPOSE 8804
CMD ["python3", "server.py"]
