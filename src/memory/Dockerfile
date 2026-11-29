FROM public.ecr.aws/lambda/python:3.12

ENV HOME=/opt/home \
    ANONYMIZED_TELEMETRY=False

# Layers ordered from least to most frequently changed, so code edits
# re-upload only the small handler layer (not the 475 MB deps or 175 MB model).
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Download the embedding model now, because the Lambda has no internet at runtime.
COPY embedding.py ${LAMBDA_TASK_ROOT}/
RUN python -c "from embedding import get_embedding_function as g; g()(['warm up'])" \
    && chmod -R a+rX /opt/models

COPY handler.py ${LAMBDA_TASK_ROOT}/

CMD ["handler.handler"]
