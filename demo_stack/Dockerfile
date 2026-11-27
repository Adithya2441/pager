# One image for every demo service; SERVICE_NAME selects the role.
FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install "fastapi==0.165.0" "uvicorn==0.54.0" "httpx==0.29.0" "psycopg[binary,pool]==3.3.9"
RUN useradd -u 10001 -M app
WORKDIR /app
COPY app.py loadgen.py ./
USER 10001
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn ${APP_MODULE:-app:app} --host 0.0.0.0 --port 8000 --log-level warning --no-access-log"]
