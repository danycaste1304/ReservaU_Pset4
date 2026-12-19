FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

COPY web/requirements.txt ./web/requirements.txt
RUN pip install --no-cache-dir -r web/requirements.txt

COPY web/ ./web/

EXPOSE 8501

CMD ["sh", "-c", "exec streamlit run web/app.py --server.address=0.0.0.0 --server.port=${PORT:-8501} --server.headless=true"]
