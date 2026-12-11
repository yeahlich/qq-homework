FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" --timeout 60 --retries 5 -r requirements.txt && useradd --uid 10001 --create-home app && mkdir /data && chown app:app /data
COPY app.py admin.py homework.py qq_http.py web_admin.py notifications.py cache.py admin.html xiaozhi_bridge.py ./
USER app
ENV QQ_STATE_DIR=/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
