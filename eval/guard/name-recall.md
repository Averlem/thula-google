# Name recall on the held-out guard set

The 9 December Cloud Run result scored all 80 synthetic requests with Gemma 4 e4b. It detected 93 of 126 gold NAME spans at the same-label, half-coverage threshold. Name precision was 0.9894. Overall any-label recall was 0.8604 against the 0.98 target. [Saved result](results/guard-heldout_guard_v1-2026-12-09.json)

That result contains aggregate counts. The 33 missed names cannot be assigned retrospectively to a language or a position. The generator includes signatures, sender lines, relatives, initials and mixed-script requests. These are candidate failure cases. The prompt change asks for people's names in their own list immediately after medical details and gives positional instructions without adding examples or name dictionaries.

The service test checks repeated name offsets, medical spans and compatibility with older responses. The effect on Gemma recall is unmeasured until Janidu deploys the reviewed change. On that revision, run the existing held-out evaluation once through the authenticated guard proxy:

```sh
python eval/guard/run.py --mode guard --guard-url http://localhost:8081 --data guard/train/data/heldout_guard_v1.jsonl
```

Compare each label's recall and precision, reason accuracy, latency and answering-model counts with the saved result. For each new NAME miss, the evaluator records the synthetic row ID and zero-based index in its gold span list. Those indices allow a position and language review without duplicating request text. Keep the previous score in the handoff until a new cloud measurement is available.
