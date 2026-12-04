FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml README.md ./
COPY gaia_core ./gaia_core
COPY backend ./backend
COPY agents ./agents
COPY memory ./memory
COPY social ./social
COPY simulation ./simulation
COPY evolution ./evolution
COPY distributed ./distributed
COPY security ./security
COPY observability ./observability
COPY infrastructure ./infrastructure
RUN pip install --no-cache-dir .
RUN groupadd --system gaia && useradd --system --gid gaia --home-dir /app --no-create-home gaia \
    && mkdir -p /data /app/.gaia \
    && chown -R gaia:gaia /data /app/.gaia
USER gaia
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

