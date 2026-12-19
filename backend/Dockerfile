FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Madrid
WORKDIR /app

COPY pyproject.toml ./
COPY inversio ./inversio
RUN pip install --no-cache-dir .

RUN useradd --create-home inversio
USER inversio

EXPOSE 8000
CMD ["uvicorn", "inversio.main:app", "--host", "0.0.0.0", "--port", "8000"]
