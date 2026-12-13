FROM python:3.11-slim

# Install system dependencies (ffmpeg, build tools)
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements FIRST so Docker can cache this layer
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy the rest of the project
COPY . .

# Expose port (Render uses $PORT)
EXPOSE 8080

# Start Gunicorn
CMD gunicorn -w 2 --threads 4 --timeout 300 app:app --bind 0.0.0.0:$PORT
