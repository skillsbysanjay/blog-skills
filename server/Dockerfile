FROM python:3.11-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/chromium
WORKDIR /app

COPY server/requirements.txt /tmp/blog-requirements.txt
RUN pip install --no-cache-dir -r /tmp/blog-requirements.txt \
    && python -m patchright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 delivery \
    && useradd --uid 10001 --gid 10001 --create-home --no-log-init delivery \
    && install -d -m 0700 -o delivery -g delivery /state
ARG ENABLE_MP3=0
RUN if [ "$ENABLE_MP3" = "1" ]; then apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*; fi

COPY LICENSE NOTICE pyproject.toml ./
COPY server/*.py server/
COPY plugins/editorial-pilot/skills/blog-analytics/references/google-quotas.json plugins/editorial-pilot/skills/blog-analytics/references/
COPY scripts/analyze_blog.py scripts/blog_preflight.py scripts/blog_render.py scripts/blog_studio_status.py scripts/style_learn.py scripts/
COPY scripts/content_decay.py scripts/discourse_research.py scripts/
COPY data/language-profiles.json data/
COPY data/nltk_data/ data/nltk_data/
COPY skills/blog/references/quality-scoring.md skills/blog/references/
COPY skills/blog-chart/scripts/generate_chart_svg.py skills/blog-chart/scripts/
COPY skills/blog-audio/scripts/generate_audio.py skills/blog-audio/scripts/

USER 10001:10001
EXPOSE 8765
ENTRYPOINT ["python", "-m", "server.mcp_delivery"]
