FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt
COPY . .
EXPOSE 8000 8501
# default = API; docker-compose overrides this for the dashboard
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
