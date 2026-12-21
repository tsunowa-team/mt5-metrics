FROM python:3.12-slim
WORKDIR /app
COPY app.py ./
COPY data/ ./data/
CMD ["python", "app.py"]
