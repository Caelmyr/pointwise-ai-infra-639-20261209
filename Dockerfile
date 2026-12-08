FROM python:3.11-slim
WORKDIR /app
COPY kernel_rollout kernel_rollout
COPY fixtures fixtures
COPY tests tests
ENTRYPOINT ["python", "-B", "-m", "kernel_rollout"]
CMD ["session"]
