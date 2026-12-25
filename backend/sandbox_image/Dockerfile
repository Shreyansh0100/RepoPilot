FROM python:3.12-slim
RUN python -m pip install --no-cache-dir pytest==8.4.2
COPY worker.py /opt/worker.py
ENV PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 HOME=/tmp
USER 65534:65534
ENTRYPOINT ["python", "-I", "-B", "-u", "/opt/worker.py"]
