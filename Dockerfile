FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py auth.py chores.py db.py forms.py households.py ./
COPY templates ./templates
COPY static ./static
COPY fonts ./fonts

EXPOSE 5000
CMD ["python", "app.py"]
