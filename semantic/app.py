import asyncio
import os
from contextlib import asynccontextmanager
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import torch
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

EMBEDDING_MODEL = 'BAAI/bge-m3'
RERANKER_MODEL = 'BAAI/bge-reranker-v2-m3'
EMBEDDING_REVISION = os.getenv('BGE_M3_REVISION', '5617a9f61b028005a4858fdac845db406aefb181')
RERANKER_REVISION = os.getenv(
    'BGE_RERANKER_REVISION', '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e',
)
_IGNORED_MODEL_FILES = ['onnx/**', 'imgs/**', '*.onnx', 'README.md', '.gitattributes']


class RankingRequest(BaseModel):
    query: str = Field(min_length=1, max_length=1500)
    documents: list[str] = Field(min_length=1, max_length=32)

    @field_validator('documents')
    @classmethod
    def validate_documents(cls, documents):
        if any(not document.strip() or len(document) > 2000 for document in documents):
            raise ValueError('Documents must contain 1-2000 characters')
        return documents


def load_models():
    """Download and initialize both CPU models on the inference worker."""
    from FlagEmbedding import BGEM3FlagModel, FlagReranker
    from huggingface_hub import snapshot_download

    torch.set_num_threads(max(1, int(os.getenv('OMP_NUM_THREADS', '4'))))
    embedding_path = snapshot_download(
        repo_id=EMBEDDING_MODEL,
        revision=EMBEDDING_REVISION,
        ignore_patterns=_IGNORED_MODEL_FILES,
        max_workers=4,
    )
    reranker_path = snapshot_download(
        repo_id=RERANKER_MODEL,
        revision=RERANKER_REVISION,
        ignore_patterns=_IGNORED_MODEL_FILES,
        max_workers=4,
    )
    embedder = BGEM3FlagModel(
        embedding_path,
        use_fp16=False,
        devices='cpu',
        normalize_embeddings=True,
        trust_remote_code=False,
    )
    reranker = FlagReranker(
        reranker_path,
        use_fp16=False,
        devices='cpu',
        trust_remote_code=False,
    )
    return embedder, reranker


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One worker serializes model access even if a waiting HTTP task is cancelled.
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='semantic-inference')
    app.state.ready = False
    app.state.executor = executor
    try:
        app.state.embedder, app.state.reranker = await asyncio.get_running_loop().run_in_executor(
            executor, load_models,
        )
        app.state.ready = True
        yield
    finally:
        app.state.ready = False
        # Already running inference must finish before the models can be released.
        await asyncio.to_thread(executor.shutdown, wait=True, cancel_futures=True)
        for name in ('embedder', 'reranker', 'executor'):
            if hasattr(app.state, name):
                delattr(app.state, name)


def compute_ranking(embedder, reranker, request: RankingRequest):
    """Synchronous model APIs run only on the dedicated inference worker."""
    encoded = embedder.encode(
        [request.query, *request.documents],
        batch_size=8,
        max_length=512,
        return_dense=True,
        return_sparse=False,
        return_colbert_vecs=False,
    )['dense_vecs']
    embedding_scores = np.asarray(encoded[1:]) @ np.asarray(encoded[0])
    pairs = [[request.query, document] for document in request.documents]
    reranker_scores = np.atleast_1d(reranker.compute_score(
        pairs,
        batch_size=8,
        normalize=True,
    ))
    return {
        'scores': [
            {
                'embedding_score': float(embedding_score),
                'reranker_score': float(reranker_score),
            }
            for embedding_score, reranker_score in zip(
                embedding_scores, reranker_scores, strict=True,
            )
        ],
    }


async def health(request: Request):
    return {'status': 'ok' if getattr(request.app.state, 'ready', False) else 'loading'}


async def rank(data: RankingRequest, request: Request):
    state = request.app.state
    if not getattr(state, 'ready', False):
        raise HTTPException(status_code=503, detail='Models are loading')
    try:
        return await asyncio.get_running_loop().run_in_executor(
            state.executor, compute_ranking, state.embedder, state.reranker, data,
        )
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=500, detail='Semantic ranking failed') from exc


def create_app():
    app = FastAPI(title='UrbexFinder local semantic ranking', lifespan=lifespan)
    app.add_api_route('/health', health, methods=['GET'])
    app.add_api_route('/rank', rank, methods=['POST'])
    return app


app = create_app()
