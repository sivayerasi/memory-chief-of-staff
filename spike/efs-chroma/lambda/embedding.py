"""Embedding model loaded from inside the image (the VPC has no internet)."""
from pathlib import Path

from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

MODEL_DIR = Path("/opt/models/all-MiniLM-L6-v2")


def get_embedding_function() -> ONNXMiniLM_L6_V2:
    # Point Chroma at the copy baked in at build time instead of ~/.cache.
    ONNXMiniLM_L6_V2.DOWNLOAD_PATH = MODEL_DIR
    return ONNXMiniLM_L6_V2()
