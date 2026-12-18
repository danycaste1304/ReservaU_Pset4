FROM python:3.12-slim

ARG BUILD_SHA=desconocido
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BUILD_SHA=${BUILD_SHA}

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY dominio/ ./dominio/
COPY casos_de_uso/ ./casos_de_uso/
COPY adaptadores/ ./adaptadores/
COPY simulacion.py ./

EXPOSE 8000

CMD ["sh", "-c", "exec uvicorn adaptadores.servidor:app --host 0.0.0.0 --port ${PORT:-8000}"]
