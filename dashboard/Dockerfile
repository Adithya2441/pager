FROM python:3.12.16-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN pip install "fastapi==0.165.0" "uvicorn==0.54.0" "httpx==0.29.0" "pydantic==2.14.4"
WORKDIR /srv
# Only the token module from the control plane: the dashboard mints approvals, it executes nothing.
COPY control_plane/__init__.py control_plane/approvals.py control_plane/
COPY dashboard/ dashboard/
RUN useradd -u 10001 -M app
USER 10001
EXPOSE 8000
CMD ["uvicorn", "dashboard.app:app", "--host", "0.0.0.0", "--port", "8000"]
