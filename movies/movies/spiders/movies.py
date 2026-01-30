import re
import scrapy

from ..items import MovieItem


CATEGORY_URL = "https://ru.wikipedia.org/wiki/%D0%9A%D0%B0%D1%82%D0%B5%D0%B3%D0%BE%D1%80%D0%B8%D1%8F:%D0%A4%D0%B8%D0%BB%D1%8C%D0%BC%D1%8B_%D0%BF%D0%BE_%D0%B0%D0%BB%D1%84%D0%B0%D0%B2%D0%B8%D1%82%D1%83"


def clean_text(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"\[\d+\]", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def uniq_keep_order(seq):
    seen = set()
    out = []
    for x in seq:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


class WikiMoviesAlphaSpider(scrapy.Spider):
    """
    Парсит ru.wikipedia.org категорию "Фильмы по алфавиту":
    - берёт ссылки на страницы фильмов из блока #mw-pages
    - переходит на "Следующая страница" (a.mw-nextlink) и продолжает
    - на странице фильма читает инфобокс (table.infobox) и достаёт нужные поля
    """
    name = "wiki_movies_alpha"
    allowed_domains = ["ru.wikipedia.org"]
    start_urls = [CATEGORY_URL]

    custom_settings = {
        "ROBOTSTXT_OBEY": True,
        "AUTOTHROTTLE_ENABLED": True,
        "AUTOTHROTTLE_START_DELAY": 0.5,
        "AUTOTHROTTLE_MAX_DELAY": 10.0,
        "AUTOTHROTTLE_TARGET_CONCURRENCY": 1.0,
        "DOWNLOAD_DELAY": 0.25,
        "CONCURRENT_REQUESTS": 4,
        "RETRY_TIMES": 3,

        "FEED_EXPORT_ENCODING": "utf-8-sig",

        "LOG_LEVEL": "INFO",
    }

    LABELS = {
        "genre": {"Жанр", "Жанры"},
        "director": {"Режиссёр", "Режиссер", "Режиссёры", "Режиссеры"},
        "country": {"Страна", "Страны"},
        "year": {"Год", "Дата выхода", "Премьера"},
    }

    def parse(self, response: scrapy.http.Response):
        self.logger.info("Открыта категория: %s", response.url)

        subcats = response.css("#mw-subcategories a::attr(href)").getall()
        self.logger.info("Подкатегорий найдено: %d", len(subcats))
        for href in subcats:
            if href and href.startswith("/wiki/"):
                self.logger.info("Переход в подкатегорию: %s", href)
                yield response.follow(href, callback=self.parse)
        next_subcat = self.find_next_link(response, "mw-subcategories")
        if next_subcat:
            self.logger.info("Следующая страница подкатегорий: %s", next_subcat)
            yield response.follow(next_subcat, callback=self.parse)

        movie_links = response.css("#mw-pages li a::attr(href)").getall()
        self.logger.info("Ссылок на фильмы на странице: %d", len(movie_links))
        for href in movie_links:
            if not href or not href.startswith("/wiki/"):
                continue

            title_part = href.split("/wiki/", 1)[1]
            if ":" in title_part:
                continue

            self.logger.info("Ссылка на фильм: %s", href)
            yield response.follow(href, callback=self.parse_movie)

        next_href = self.find_next_link(response, "mw-pages")
        if next_href:
            self.logger.info("Следующая страница категории: %s", next_href)
            yield response.follow(next_href, callback=self.parse)
        else:
            self.logger.info("Следующей страницы категории нет: %s", response.url)

    def parse_movie(self, response: scrapy.http.Response):
        title = self.extract_title(response)
        self.logger.info("Парсю фильм: %s", title)
        infobox = response.css("table.infobox")

        genre = self.extract_by_labels(infobox, self.LABELS["genre"])
        director = self.extract_by_labels(infobox, self.LABELS["director"])
        country = self.extract_by_labels(infobox, self.LABELS["country"])

        year_raw = self.extract_by_labels(infobox, self.LABELS["year"])
        year = self.extract_year(year_raw)

        item = MovieItem(
            title=title,
            genre=genre,
            director=director,
            country=country,
            year=year,
            wikipedia_url=response.url,
        )
        self.logger.info(
            "Данные фильма собраны: title=%s, genre=%s, director=%s, country=%s, year=%s",
            title,
            genre,
            director,
            country,
            year,
        )
        yield item

    def extract_title(self, response: scrapy.http.Response) -> str:
        title = clean_text(
            response.css("#firstHeading .mw-page-title-main::text").get()
        )
        if title:
            return title

        title = clean_text(" ".join(response.css("#firstHeading *::text").getall()))
        if title:
            return title

        raw_title = response.css("title::text").get() or ""
        raw_title = raw_title.split("— Википедия")[0]
        return clean_text(raw_title)

    def extract_by_labels(self, infobox_sel, labels_set) -> str:
        if not infobox_sel:
            return ""

        labels_norm = {self.norm_label(x) for x in labels_set}

        for row in infobox_sel.css("tr"):
            th = clean_text(" ".join(row.css("th *::text, th::text").getall()))
            if not th:
                continue

            if self.norm_label(th) in labels_norm:
                td = row.css("td")
                if not td:
                    return ""

                links = [clean_text(x) for x in td.css("a::text").getall()]
                links = [x for x in links if x]
                links = uniq_keep_order(links)

                if links:
                    return ", ".join(links)

                value = td.xpath("string(.)").get()
                return clean_text(value)

        return ""

    @staticmethod
    def norm_label(s: str) -> str:
        s = s.replace("ё", "е")
        s = re.sub(r"\s+", " ", s).strip().lower()
        return s

    @staticmethod
    def extract_year(s: str) -> str:
        if not s:
            return ""
        m = re.search(r"(18|19|20)\d{2}", s)
        return m.group(0) if m else ""

    def find_next_link(self, response: scrapy.http.Response, container_id: str) -> str:
        container_sel = response.css(f"div#{container_id}")
        if not container_sel:
            return ""

        href = container_sel.css("a.mw-nextlink::attr(href)").get()
        if href:
            return href

        href = container_sel.css("a[rel='next']::attr(href)").get()
        if href:
            return href

        href = container_sel.xpath(
            './/a[contains(normalize-space(.), "Следующая")]/@href'
        ).get()
        return href or ""
