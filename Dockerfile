FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN groupadd --gid 10001 bot && useradd --uid 10001 --gid 10001 --no-create-home bot && mkdir /data && chown bot:bot /data
COPY bot.py setup_ids.py /app/
USER 10001:10001
CMD ["python", "bot.py"]
