FROM python:3.12-slim
RUN pip install --no-cache-dir flask==3.1.*
WORKDIR /app
COPY checker.py coordinator.py helper.py corpus.py dashboard.html ./
CMD ["python", "coordinator.py"]
