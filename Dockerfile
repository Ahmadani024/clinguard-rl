FROM python:3.12-slim

LABEL org.opencontainers.image.source="https://github.com/Ahmadani024/clinguard-rl"
LABEL org.opencontainers.image.description="ClinGuard clinical medication safety copilot and Pakistani formulary guardrail"
LABEL org.opencontainers.image.licenses="MIT"

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# The app, the formulary it loads (src/rewards/data/pk_brands.json travels with src/), the
# report files and charts its Validation tab reads, and its Streamlit settings (theme, no
# usage statistics, no error details on screen). Secrets and answer keys are held back by
# .dockerignore.
COPY app.py pyproject.toml README.md ./
COPY .streamlit/config.toml ./.streamlit/config.toml
COPY src/ ./src/
COPY reports/ ./reports/
COPY docs/figures/ ./docs/figures/

# Run as an unprivileged user rather than root. /app stays owned by root, so the app can
# read its code and data but cannot change them; it writes only under its own home.
RUN useradd --create-home --uid 10001 clinguard
ENV HOME=/home/clinguard
USER clinguard

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')" || exit 1

CMD ["streamlit", "run", "app.py", "--server.port=8501", "--server.address=0.0.0.0"]
