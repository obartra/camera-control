FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml requirements.lock ./
COPY camera_control ./camera_control
RUN pip install --no-cache-dir -r requirements.lock && pip install --no-cache-dir --no-deps . && useradd --uid 10001 --create-home viewer && mkdir /data && chown viewer:viewer /data
USER viewer
ENV DATA_DIR=/data
EXPOSE 8091
CMD ["gunicorn","--bind","0.0.0.0:8091","--workers","1","--threads","4","--timeout","60","camera_control.web:create_app()"]
