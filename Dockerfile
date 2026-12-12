FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements-ground.txt .
RUN python -m pip install --no-cache-dir -r requirements-ground.txt
COPY ground_segment/*.py ground_segment/
RUN chmod 0755 ground_segment && chmod 0644 ground_segment/*.py

USER 10001:10001
CMD ["python", "-m", "ground_segment"]
