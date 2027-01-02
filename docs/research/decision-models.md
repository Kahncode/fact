# Decision models

Read on 24 December 2026. Nothing here is measured on fact's inputs.

## On OpenRouter

[OpenRouter's public model list](https://openrouter.ai/api/v1/models?output_modalities=all), which needs no key, marks
them with the output modality `decisions`: about 60 ids, versions and aliases included, from many vendors. The default
list, without `output_modalities=all`, leaves them out.

Context goes from 8,000 tokens to over 1,000,000. A few, in dollars per million input tokens:

| Model | Context | Input |
| --- | --- | --- |
| `typesafe/jev-1.16` | 262,144 | 0.021 |
| `perplexity/pplx-decider-v1.2` | 262,144 | 0.02 |
| `openai/gpt-6-luna-decisions` | 1,050,000 | 0.10 |
| `google/gemini-decision-2` | 262,144 | 0.10 |
| `cloudflare/clef` | 65,537 | 0.24 |

## Jev

From third-party pages, read on 23 December 2026, not TypeSafe's own docs:

- Jev answers yes/no, a choice or a score, with probabilities, and writes no explanation ([OpenRouter
  tutorial](https://openrouter.ai/docs/guides/community/jev-tutorial)).
- Text it classifies can steer it ([The
  Register](https://www.theregister.com/ai-and-ml/2026/10/15/jev-and-other-decision-models-can-still-be-tricked-with-prompt-injection/5303184)),
  and small character edits can get text past it
  ([HiddenLayer](https://www.hiddenlayer.com/insight/jev-security-risks-ai-decision-models)).
