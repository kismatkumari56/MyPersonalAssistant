# Request context packing

`pack_request_context` accepts a system/persona prompt, stored messages, a model name, explicit context and output budgets, and an optional token estimator. The default estimator uses UTF-8 bytes divided by three plus framing overhead, with an additional 128-token reserve. It is a conservative estimate, not an exact tokenizer count. Image messages reserve 1,024 estimated tokens per image; real multimodal model accounting can differ.

The active question is mandatory. Only complete older user/assistant turns are selected, newest first. Attachment blocks already composed into the active message share the remaining budget and may be truncated or omitted. The returned receipt lists included/omitted turns and attachment ranges. A too-large persona/question raises a recoverable `ContextTooLarge` message. The stored history is never changed. Model and persona changes recompute the package for the next request. Desktop's Ollama path uses the same packer and displays the receipt in its status line.

Run `python -m pytest tests/test_context_packing.py tests/test_jugnu_core.py -q` without Ollama or a downloaded model.
