FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY yt_seo_agent.py notify.py dashboard_users.py yt_api.py ai_writer.py pipeline.py web_app.py AGENT_RULES.md ./
COPY .streamlit/config.toml .streamlit/config.toml
ENV SEO_DATA_DIR=/data PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 SEO_NO_POPUP=1
VOLUME /data
EXPOSE 8501
CMD ["streamlit", "run", "web_app.py", "--server.address=0.0.0.0", "--server.port=8501"]
