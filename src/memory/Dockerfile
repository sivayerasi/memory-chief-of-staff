FROM public.ecr.aws/lambda/python:3.12

ENV HOME=/opt/home \
    ANONYMIZED_TELEMETRY=False

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY embedding.py handler.py ${LAMBDA_TASK_ROOT}/

# Download the embedding model now, because the Lambda has no internet at runtime.
RUN python -c "from embedding import get_embedding_function as g; g()(['warm up'])" \
    && chmod -R a+rX /opt/models

CMD ["handler.handler"]
