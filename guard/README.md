# thula-guard: Gemma privacy guard

It redacts personal data (names, NIC, phone, email, addresses, medical details) and classifies the transfer reason
*inside our project*, before any text reaches Gemini. Only the upload/intake pipeline uses it. Sahaya chat and Live
voice go to Gemini directly; the privacy notice says so.

## Runtime

- **Ollama on Cloud Run, CPU only.** Free Trial accounts can't use GPUs.
- **Model:** `GUARD_MODEL` (default `gemma4:e4b`). Confirm the exact tag with `ollama show` on build day.
- **Output:** constrained to a JSON schema (`format`). The model returns entity strings, and `app.py` finds their
  offsets.
- **Expected latency, 4 vCPU, 4-bit E4B:** roughly 10–30 s per request (prompt processing plus about 100 output
  tokens at about 5–10 tokens/s). Cold start including model load: about 30–60 s. Expect to measure something in
  this range; this is not a measured number.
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
