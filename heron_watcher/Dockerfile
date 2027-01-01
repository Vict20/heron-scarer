FROM python:3.12-slim

# Set WITH_CLIP=false (build.yaml or --build-arg) for a small image that relies
# only on Frigate's own bird classification.
ARG WITH_CLIP=true

ENV PYTHONUNBUFFERED=1 \
    HF_HOME=/data/hf \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY requirements.txt requirements-clip.txt ./
RUN pip install -r requirements.txt \
 && if [ "$WITH_CLIP" = "true" ]; then \
      pip install torch --index-url https://download.pytorch.org/whl/cpu \
      && pip install -r requirements-clip.txt; \
    fi

COPY app ./app
CMD ["python", "-m", "app.main"]
