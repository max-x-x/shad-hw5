# Movies Scraper (Wikipedia)

Scrapy‑парсер фильмов из категории «Фильмы по алфавиту» на русской Википедии.  
Достаёт основные поля из инфобокса; год при необходимости пытается извлечь из текста страницы.

## Что собирается
- `title` — название
- `genre` — жанр(ы)
- `director` — режиссёр(ы)
- `country` — страна(ы)
- `year` — год
- `wikipedia_url` — ссылка на страницу фильма

## Как запустить
Из корня Scrapy‑проекта:
```
cd movies
scrapy crawl wiki_movies_alpha -O movies.csv
```

## Структура проекта
- `movies/movies/spiders/movies.py` — основной паук
- `movies/movies/items.py` — описание полей
- `movies/movies/settings.py` — настройки экспорта/скорости

## Примечания
- Экспорт CSV: `utf-8-sig` (удобно для Excel).
- Порядок колонок задан через `FEEDS` в настройках.

## Пример
В `movies/movies.csv` можно посмотреть пример результата.