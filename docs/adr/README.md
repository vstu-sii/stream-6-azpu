# Ревью архитектурных решений

Лабораторная №2 · команда AZPU · Product / VO

Ревью опирается на [проектирование AI Engineer](https://github.com/vstu-sii/stream-6-azpu/pull/2) и [C4 и заглушки Delivery](https://github.com/vstu-sii/stream-6-azpu/pull/6). Записи ниже описывают решения по границам и ответственности частей системы, видимые в этих артефактах. Общая нумерация продолжается после ADR-001 из ЛР1, где AI Engineer описал прямой запрос к модели и принцип проверки цитат. ADR-003 уточняет, за какой частью системы закреплена проверка. [ADR-001 в отчёте ЛР1](https://github.com/vstu-sii/stream-6-azpu/blob/lab1-ai-engineer-initiation/docs/research.md#решение-adr-001)

## 1. Архитектурные решения

| Решение | Статус | Проверка по сценариям |
| --- | --- | --- |
| [ADR-002. Вызов модели через шлюз](ADR-002-model-gateway.md) | Проверено Product по проектным артефактам. Командное согласование ожидается. | Подготовка данных, ограничение зависимости от провайдера и переход к UC-03 при отказе. |
| [ADR-003. Проверка свидетельств в API оценки](ADR-003-evidence-validation.md) | Проверено Product по проектным артефактам. Командное согласование ожидается. | Связь цитаты с источником в UC-01, вопрос по пробелу в UC-02 и ручная проверка в UC-03. |

## 2. Что сверить при согласовании

1. C4 ЛР2 показывает шлюз отдельным контейнером. В прототипе ЛР3 FastAPI вызывает локальную модель внутри приложения. При согласовании нужно закрепить схему размещения и отразить её в C4. [C4 Delivery](https://github.com/vstu-sii/stream-6-azpu/blob/codex/lab2-delivery/architecture.puml) · [API прототипа](https://github.com/vstu-sii/stream-6-azpu/blob/codex/lab3-delivery/backend/routers/ai.py)
2. В ЛР3 SQLite хранит JSON результата с ID оценки. В ERD ЛР2 отдельно описаны ревизия рубрики, результат и очищенные фрагменты. Для хранения истории нужно согласовать состав данных, владельца и срок хранения. [Хранилище прототипа](https://github.com/vstu-sii/stream-6-azpu/blob/codex/lab3-delivery/backend/storage.py) · [ERD](https://github.com/vstu-sii/stream-6-azpu/blob/lab2-ai-engineer-design/docs/architecture/ai-data-model.md)

Маршрут API согласуется с обеими схемами запуска. В ЛР2 конфиг Nginx снимает префикс `/api/` перед передачей запроса. В ЛР3 FastAPI отдаёт интерфейс и принимает запросы напрямую на `POST /v1/ai/assessments`. [Конфиг Nginx](https://github.com/vstu-sii/stream-6-azpu/blob/codex/lab2-delivery/dev/web.conf) · [Описание запуска ЛР3](https://github.com/vstu-sii/stream-6-azpu/blob/codex/lab3-delivery/README.md#лабораторная-3-рабочий-прототип)

Решение о модели и её цене лежит в [сравнении моделей AI Engineer](https://github.com/vstu-sii/stream-6-azpu/blob/lab2-ai-engineer-design/docs/model-candidates.md). Продуктовые пороги описаны в [PRD](../prd.md), границы MVP — в [роадмапе](../roadmap.md).
