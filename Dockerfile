FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Hugging Face Spaces run the container as uid 1000; the SQLite database is created
# under data/ on first start, so that directory must be writable by any user.
RUN mkdir -p /app/data && chmod -R a+rwX /app/data

EXPOSE 8501

CMD ["streamlit", "run", "app.py", "--server.address=0.0.0.0", "--server.port=8501"]
