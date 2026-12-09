# thula-guard: Gemma privacy guard

It redacts personal data (names, NIC, phone, email, addresses, medical details) and classifies the transfer reason
*inside our project*, before any text reaches Gemini. Only the upload/intake pipeline uses it. Sahaya chat and Live
voice go to Gemini directly; the privacy notice says so.

## Runtime

- **Ollama on Cloud Run, CPU only.** Free Trial accounts can't use GPUs.
- **Model:** `GUARD_MODEL` (default `gemma4:e4b`). Confirm the exact tag with `ollama show` on build day.
- **Output:** constrained to a JSON schema (`format`). The model returns entity strings, and `app.py` finds their
  offsets.
- **Thinking is off** (`"think": false`). Gemma 4 otherwise writes several hundred hidden reasoning tokens before
  the JSON. Until 9 Dec 2026 that made every live call time out (60 s), and redaction silently ran on the rules alone.
- **Measured latency** (Cloud Run job on the guard image, 4 vCPU / 16 GiB, 3 synthetic requests en/si/ta, 9 Dec 2026):

  | Model | Thinking | Per request | Output tokens | Load |
  |---|---|---|---|---|
  | gemma4:e4b | on | 96–114 s | 620–734 | 16–22 s |
  | gemma4:e4b | off | 13–15 s | 79–85 | |
  | gemma4:e2b | off | 9–10 s | 114–120 | 9 s |

  With thinking on, an output cap only truncates the JSON. With thinking off, both models found the names and the
  right reason, but missed single-word conditions (asthma, diabetes, heart disease). The rule layer's term lists
  catch those words, so they were still redacted. Recall on an open-vocabulary held-out set is in `eval/guard/`.
- **The model is loaded at startup** (`entrypoint.sh`), so the startup probe waits for it, not the first request.
- **Fallback:** if Ollama is down or slow, the rule layer (`thula.intake.redact`) answers alone and the response
  says `model: "fallback:rules"`.

## LoRA adapters (P3)

1. Generate the synthetic label set: `python guard/train/generate.py` (200 examples, si/ta/en/code-mixed).
2. Train a LoRA on Gemma 4 E4B in Colab: `guard/train/lora_colab.ipynb` (Unsloth/PEFT). Export the adapter
   as safetensors.
3. Create the model with a `Modelfile`:
   ```
   FROM gemma4:e4b
   ADAPTER ./thula-guard-lora
   ```
   Then run `ollama create thula-guard -f Modelfile`, and set `GUARD_MODEL=thula-guard`.
4. Re-run `eval/guard/run.py --guard-url ...` and report the numbers next to the zero-shot ones.
