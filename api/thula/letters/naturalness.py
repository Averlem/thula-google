"""Rank Sinhala wordings by how natural they read, with SinLlama (a Sinhala language model).

Why: a native speaker said the app's Sinhala read as artificial. SinLlama (polyglots/SinLlama_v01, Llama-3-8B
extended with Sinhala; paper: arXiv 2508.09115) is a base model, not a chat model, so it is not asked to translate.
It is used as a judge: a wording that ordinary Sinhala text makes likely gets a low per-character loss, and a
stiff or word-for-word one a high loss. Given several candidates for one string, the lowest loss is the most
natural. It is a hint for the reviewer, never an automatic choice: placeholders and meaning are still checked by
fewshot.check and by a person.

Run it only on a cloud GPU (for example Colab), never on a laptop: the team runs no models locally.
Needs a GPU (about 16 GB in bf16, or 4-bit on a free Colab T4) and access to meta-llama/Meta-Llama-3-8B on
Hugging Face (the adapter's base; Llama 3 licence). Extra packages: torch, transformers, peft (and bitsandbytes for
4-bit). They are imported only when scoring, so the API never needs them.

    python -m thula.letters.naturalness --in candidates.json --out ranked.json [--four-bit]

candidates.json: {"key": ["wording 1", "wording 2", ...], ...}, or the output of thula.letters.fewshot, whose
items' "current" and "candidate" become the two wordings to compare.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

BASE = "meta-llama/Meta-Llama-3-8B"
ADAPTER = "polyglots/SinLlama_v01"
TOKENIZER = "polyglots/Extended-Sinhala-LLaMA"

Scorer = Callable[[list[str]], list[float]]


def sinllama_scorer(*, four_bit: bool = False) -> Scorer:  # pragma: no cover - needs a GPU and model access
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(TOKENIZER)
    kw: dict[str, Any] = {"torch_dtype": torch.bfloat16, "device_map": "auto"}
    if four_bit:
        from transformers import BitsAndBytesConfig

        kw["quantization_config"] = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_compute_dtype=torch.bfloat16)
    base = AutoModelForCausalLM.from_pretrained(BASE, **kw)
    base.resize_token_embeddings(len(tok))
    model = PeftModel.from_pretrained(base, ADAPTER).eval()

    @torch.no_grad()
    def score(texts: list[str]) -> list[float]:
        out = []
        for t in texts:
            ids = tok(t, return_tensors="pt").input_ids.to(model.device)
            loss = model(ids, labels=ids).loss.item()  # mean loss per predicted token
            out.append(loss * (ids.shape[1] - 1) / max(1, len(t)))  # per character, so length doesn't decide
        return out

    return score


def rank(candidates: dict[str, Iterable[str]], scorer: Scorer) -> dict[str, list[dict[str, Any]]]:
    """For each key, its wordings from most to least natural, with the loss per character (lower is better)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for key, texts in candidates.items():
        uniq = [t for t in dict.fromkeys(t.strip() for t in texts) if t]
        if not uniq:
            continue
        scores = scorer(uniq)
        out[key] = sorted(({"text": t, "loss_per_char": round(s, 4)} for t, s in zip(uniq, scores) if math.isfinite(s)),
                          key=lambda r: r["loss_per_char"])
    return out


def load_candidates(path: Path) -> dict[str, list[str]]:
    data = json.loads(path.read_text("utf-8"))
    if isinstance(data, dict) and "items" in data:  # thula.letters.fewshot output
        return {it["key"]: [x for x in (it.get("current"), it.get("candidate")) if x] for it in data["items"]}
    return {k: list(v) for k, v in data.items()}


def main(argv: list[str] | None = None) -> None:  # pragma: no cover - CLI wrapper
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--in", dest="src", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--four-bit", action="store_true", help="load in 4-bit (fits a free Colab T4)")
    a = ap.parse_args(argv)
    ranked = rank(load_candidates(a.src), sinllama_scorer(four_bit=a.four_bit))
    a.out.write_text(json.dumps({"model": ADAPTER, "note": "lower loss_per_char reads more natural; a hint, not a decision",
                                 "items": ranked}, ensure_ascii=False, indent=2), "utf-8")
    print(f"ranked {len(ranked)} strings -> {a.out}")


if __name__ == "__main__":  # pragma: no cover
    main()
