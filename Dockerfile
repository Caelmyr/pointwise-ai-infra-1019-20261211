FROM python:3.11-slim
WORKDIR /srv/vectorquay
COPY src /srv/vectorquay/src
ENV PYTHONPATH=/srv/vectorquay/src PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
ENTRYPOINT ["python3", "-m", "vectorquay", "--store", "/state/quay.db"]
CMD ["serve", "--listen", "0.0.0.0", "--port", "8080"]
