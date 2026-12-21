FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    docker.io \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/sandboxd
COPY runners/environment_check/multi_turn.py /opt/sandboxd/environment_check/multi_turn.py
COPY runners/environment_check/one_reply.py /opt/sandboxd/environment_check/one_reply.py
COPY runners/sandboxd/ /opt/sandboxd/sandboxd/

ENV PYTHONPATH=/opt/sandboxd/sandboxd:/opt/sandboxd/environment_check
EXPOSE 8787

CMD ["python3", "-u", "/opt/sandboxd/sandboxd/server.py", "--host", "0.0.0.0", "--port", "8787"]
