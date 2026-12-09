"""Optional offline CPU embeddings. Model acquisition is an explicit separate step."""

import hashlib
import json
import math
import threading
from pathlib import Path

from app.services.rag import ProviderError

MODEL = "BAAI/bge-small-en-v1.5"
REVISION = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
IDENTITY = f"{MODEL}@{REVISION}:onnx-fp32:cls:l2:512:qprefix-v1"
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
DEFAULT_DIR = Path(__file__).resolve().parents[2] / ".models" / f"bge-small-{REVISION}"
_runtime_lock = threading.Lock()
_runtimes: dict[str, object] = {}


class _Runtime:
    def __init__(self, directory: Path):
        import onnxruntime as ort
        from tokenizers import Tokenizer

        manifest = json.loads((directory / "manifest.json").read_text())
        if manifest["model"] != MODEL or manifest["revision"] != REVISION:
            raise ValueError("Model identity mismatch")
        for name in ("onnx/model.onnx", "tokenizer.json"):
            path = directory / name
            if path.stat().st_size > 200_000_000:
                raise ValueError("Model file exceeds size bound")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != manifest["files"][name]["sha256"]:
                raise ValueError("Model file integrity failure")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        self.session = ort.InferenceSession(str(directory / "onnx/model.onnx"),
                                            sess_options=options, providers=["CPUExecutionProvider"])

    def encode(self, texts):
        import numpy as np

        encodings = self.tokenizer.encode_batch(texts)
        arrays = {"input_ids": [e.ids for e in encodings],
                  "attention_mask": [e.attention_mask for e in encodings],
                  "token_type_ids": [e.type_ids for e in encodings]}
        feeds = {item.name: np.asarray(arrays[item.name], dtype=np.int64)
                 for item in self.session.get_inputs()}
        # BGE's documented CLS pooling, followed by L2 normalization below.
        return self.session.run(None, feeds)[0][:, 0, :].tolist()


class LocalEmbeddingProvider:
    embedding_model = IDENTITY
    dimensions = 384

    def __init__(self, directory: str | Path | None = None):
        self.directory = Path(directory) if directory else DEFAULT_DIR

    def load(self):
        key = str(self.directory.resolve())
        with _runtime_lock:
            if key not in _runtimes:
                if _runtimes:
                    raise ProviderError("Only one local model runtime may be loaded per process.")
                try:
                    _runtimes[key] = _Runtime(self.directory)
                except Exception as exc:
                    raise ProviderError("Local embedding model is unavailable or invalid.") from exc
            return _runtimes[key]

    def _encode(self, texts, *, query=False):
        if not texts or len(texts) > 64 or any(not isinstance(t, str) or len(t) > 16000 for t in texts):
            raise ProviderError("Local embedding input exceeds bounds.")
        try:
            runtime = self.load()
            result = []
            # Serialize inference as well as tokenization to bound concurrent memory use.
            with _runtime_lock:
                for start in range(0, len(texts), 4):
                    batch = texts[start:start + 4]
                    if query:
                        batch = [QUERY_PREFIX + text for text in batch]
                    vectors = runtime.encode(batch)
                    if len(vectors) != len(batch):
                        raise ValueError("Vector count mismatch")
                    for vector in vectors:
                        if len(vector) != self.dimensions or any(not math.isfinite(v) for v in vector):
                            raise ValueError("Vector dimensions or values invalid")
                        norm = math.sqrt(sum(v * v for v in vector))
                        if norm <= 0:
                            raise ValueError("Zero vector")
                        result.append([float(v / norm) for v in vector])
            return result
        except ProviderError:
            raise
        except Exception as exc:
            raise ProviderError("Local embedding inference failed.") from exc

    async def embed(self, texts):
        from app.saas.bounded import run_native
        return await run_native(self._encode, list(texts))

    def encode_documents(self, texts):
        return self._encode(texts)

    async def embed_query(self, text):
        from app.saas.bounded import run_native
        return [await run_native(self.encode_query, text)]

    def encode_query(self, text):
        return self._encode([text], query=True)[0]
