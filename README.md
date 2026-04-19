# Upbit → Phemex Listing Delta Backtest

Мини-бэктест: измеряем движение фьючерсной цены на **Phemex** в момент анонса листинга на **Upbit**.

---

## Идея стратегии

1. Upbit объявляет новый листинг → парсим дату/время анонса.
2. Смотрим цену фьючерса на Phemex в T₀ (момент анонса).
3. Смотрим цену в T₀ + **N** минут (параметр `delta_minutes`).
4. Считаем Δ% = `((P_end − P_start) / P_start) × 100`.
5. Оставляем монеты с `|Δ%| ≥ min_delta_pct`.
6. Для них досчитываем **RSI** и **тренд (EMA-кросс)**.
7. Выгружаем в `results/backtest_results.json`.

---

## Структура файлов

```
upbit_phemex_backtest/
├── main.py                # ← точка входа, здесь правишь параметры
├── config.py              # dataclass-конфиги (UpbitConfig, PhemexConfig, …)
├── models.py              # DTO: ListingEvent, DeltaResult, MetricsResult
├── c_log.py               # UnifiedLogger
├── upbit_parser.py        # парсер истории листингов Upbit (notice API)
├── phemex_adapter.py      # адаптер Phemex (свечи last / by_time)
├── delta_analyzer.py      # вычисление Δ%, фильтрация по порогу
├── metrics.py             # RSI(Wilder) + TrendSignal (EMA-кросс)
├── backtest_engine.py     # оркестратор пайплайна
├── result_exporter.py     # сериализация в JSON
├── requirements.txt
└── results/               # автосоздаётся при запуске
    └── backtest_results.json
```

---

## Быстрый старт

```bash
pip install -r requirements.txt
python main.py
```

---

## Параметры (правятся в `main.py → build_config()`)

| Параметр | По умолчанию | Описание |
|---|---|---|
| `delta.delta_minutes` | `15` | T+N минут для замера Δ цены (1–60) |
| `delta.min_delta_pct` | `2.0` | Минимальный `\|Δ%\|` чтобы попасть в результат |
| `phemex.rsi_timeframe` | `"5m"` | Таймфрейм для RSI/тренда (`1m`, `5m`, `15m`, …) |
| `phemex.rsi_window` | `14` | Окно RSI |
| `phemex.klines_limit` | `100` | Количество свечей для RSI/тренда |
| `trend.fast_ema` | `10` | Быстрая EMA для тренда |
| `trend.slow_ema` | `30` | Медленная EMA для тренда |
| `upbit.max_pages` | `20` | Сколько страниц нотисов парсить (×100 = кол-во нотисов) |

---

## Формат результата

```json
{
  "meta": {
    "generated_at_utc": "2024-06-01 12:00:00 UTC",
    "generated_at_ms": 1717243200000,
    "config_summary": { "delta_minutes": 15, "min_delta_pct": 2.0, ... },
    "total_results": 37
  },
  "results": [
    {
      "rank": 1,
      "symbol": "ORDI",
      "phemex_symbol": "ORDIUSDT",
      "listing_ts_ms": 1700000000000,
      "listing_ts_str": "2023-11-14 20:00:00 UTC",
      "price_at_listing": 12.34,
      "price_at_delta": 15.67,
      "delta_pct": 26.9770,
      "delta_minutes": 15,
      "rsi_14": 72.11,
      "trend": "UP",
      "klines_count": 95
    }
  ]
}
```

---

## Архитектурные слои

```
main.py
  └── BacktestEngine          ← оркестратор, async
        ├── UpbitListingParser   ← слой источника данных
        ├── PhemexAdapter        ← слой источника данных
        ├── DeltaAnalyzer        ← вычислительный слой
        ├── TrendSignal          ← вычислительный слой
        └── compute_rsi()        ← вычислительный слой
              ↓
        ResultExporter           ← слой вывода
```

---

## Известные ограничения

- **Phemex historical klines**: данные доступны только с момента, когда монета появилась на Phemex. Если листинг на Upbit произошёл до листинга на Phemex — свечей не будет.
- **Upbit notice API** (`api-manager.upbit.com`) — неофициальный внутренний эндпоинт. При изменении схемы ответа может потребоваться правка `upbit_parser.py`.
- Точность T₀ ограничена гранулярностью 1-минутной свечи (±1 мин).
