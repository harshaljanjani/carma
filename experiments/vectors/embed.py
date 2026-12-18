import argparse
import time
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from pipelines.nhtsa import complaints

OUT = Path("data/vectors")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="Qwen/Qwen3-Embedding-0.6B")
    parser.add_argument("--latest", type=int, help="only the most recently received N complaints")
    parser.add_argument("--dry-run", type=int, help="time N random documents and save nothing")
    parser.add_argument("--batch", type=int, default=128)
    parser.add_argument("--max-tokens", type=int, default=256)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    df = complaints().df()
    if args.latest:
        df = df.sort_values(["received", "doc_id"]).tail(args.latest)
    if args.dry_run:
        df = df.sample(args.dry_run, random_state=0)
    model = SentenceTransformer(args.model, device="cuda", model_kwargs={"dtype": torch.float16})
    model.max_seq_length = args.max_tokens
    start = time.perf_counter()
    vectors = model.encode(
        df["text"].tolist(), batch_size=args.batch, normalize_embeddings=True, show_progress_bar=True
    )
    took = time.perf_counter() - start
    print(f"{len(df)} documents in {took:.0f}s = {len(df) / took:.0f}/s, shape {vectors.shape}")
    if not args.dry_run:
        np.save(OUT / "complaints.npy", vectors.astype(np.float16))
        df.drop(columns=["text"]).to_parquet(OUT / "complaints_meta.parquet")
