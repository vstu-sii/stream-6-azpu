# Регрессия на релизе AZPU

Проверяем опубликованный тег `v0.5.1-lab` (`e712efe21b9b6cc32a41f98bdeaefe3167172817`). Код приложения берётся из чистого checkout тега. Набор из 49 синтетических сценариев и скрипт находятся в ветке Quality & Safety.

## Воспроизведение

Из корня этой ветки, в Linux с Python 3.12 и C/C++ toolchain:

```sh
git worktree add --detach ../azpu-v0.5.1 v0.5.1-lab
python3.12 -m venv ../azpu-lab5-venv
. ../azpu-lab5-venv/bin/activate
python -m pip install -r ../azpu-v0.5.1/requirements.lock
python docs/quality/golden-dataset/evaluate.py --check
python tests/evals/run.py --baseline ../azpu-v0.5.1 --ci
```

Подготовьте `Qwen3-4B-Q4_K_M.gguf` из [закреплённой ревизии](https://huggingface.co/Qwen/Qwen3-4B-GGUF/blob/bc640142c66e1fdd12af0bd68f40445458f3869b/Qwen3-4B-Q4_K_M.gguf). Скрипт проверяет SHA-256 весов. Запустите полный набор:

```sh
python tests/evals/quality_gate.py --target ../azpu-v0.5.1 \
  --release-tag v0.5.1-lab --model /path/to/qwen3-4b.gguf \
  --out quality-results
```

У каждой записи есть ID из golden dataset, режим и результат. `model` означает запуск Qwen, `controlled` — управляемое условие, `validation` — проверку HTTP-контракта. У отсутствующего на проверяемой ревизии механизма режим `not_run`. Для A10/R06 релизный прогон отправляет оба запроса реальной модели. Старый выход A10 дополнительно перепроверяется валидатором. Все прогоны используют синтетические данные и временную SQLite.

`metrics.json` включает показатели качества и перечень ворот. `observations.jsonl` позволяет сверить итог с каждым ID. Код 1 означает провал хотя бы одного условия. PR-workflow запускает эту же проверку на теге и отдельно проверяет текущую ветку. Результаты прикрепляются к каждой CI-задаче даже при провале. [Отчёт качества](../../docs/quality/final-quality-report.md) · [Отчёт безопасности](../../docs/quality/final-security-report.md)
