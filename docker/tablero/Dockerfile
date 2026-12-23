FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir ".[tablero]"
COPY tablero ./tablero
RUN useradd --no-create-home --uid 10001 tablero
USER tablero
ENV HOME=/tmp
WORKDIR /app/tablero
HEALTHCHECK --interval=30s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "app.py"]
