import json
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
    allowed_domains = ["ru.wikipedia.org", "www.imdb.com", "imdb.com", "www.wikidata.org"]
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
        "DEFAULT_REQUEST_HEADERS": {
            "Accept-Language": "en-US,en;q=0.9",
        },
        "USER_AGENT": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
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
            imdb_id="",
            imdb_rating="",
        )
        self.logger.info(
            "Данные фильма собраны: title=%s, genre=%s, director=%s, country=%s, year=%s",
            title,
            genre,
            director,
            country,
            year,
        )
        imdb_id = self.extract_imdb_id(response)
        if imdb_id:
            item["imdb_id"] = imdb_id
            imdb_url = f"https://www.imdb.com/title/{imdb_id}/"
            self.logger.info("Нашел IMDb id: %s (%s)", imdb_id, imdb_url)
            yield self.build_imdb_request(imdb_url, item)
            return

        qid = self.extract_wikidata_qid(response)
        if qid:
            wikidata_url = f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json"
            self.logger.info("IMDb id не найден, иду в Wikidata: %s", wikidata_url)
            yield response.follow(
                wikidata_url,
                callback=self.parse_wikidata,
                cb_kwargs={"item": item, "qid": qid},
                headers={"Referer": response.url},
                dont_filter=True,
            )
            return

        self.logger.info("IMDb не найден для: %s", title)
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

    def extract_imdb_id(self, response: scrapy.http.Response) -> str:
        for href in response.css("a::attr(href)").getall():
            imdb_id = self._match_imdb_id(href)
            if imdb_id:
                return imdb_id
        return ""

    def extract_wikidata_qid(self, response: scrapy.http.Response) -> str:
        href = response.css("li#t-wikibase a::attr(href)").get()
        qid = self._match_wikidata_qid(href or "")
        if qid:
            return qid

        href = response.css('a[href*="wikidata.org/wiki/"]::attr(href)').get()
        qid = self._match_wikidata_qid(href or "")
        if qid:
            return qid

        return self._match_wikidata_qid(response.text) or ""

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

    @staticmethod
    def _match_imdb_id(text: str) -> str:
        if not text or "imdb" not in text:
            return ""
        match = re.search(r"(tt\d{6,10})", text)
        return match.group(1) if match else ""

    @staticmethod
    def _match_wikidata_qid(text: str) -> str:
        if not text:
            return ""
        match = re.search(r"\bQ\d+\b", text)
        return match.group(0) if match else ""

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

    def parse_imdb_rating(self, response: scrapy.http.Response, item: MovieItem):
        self.logger.info(
            "Парсю рейтинг IMDb: %s (status=%s, bytes=%s)",
            response.url,
            response.status,
            len(response.text),
        )
        rating = ""

        scripts = response.xpath('//script[@type="application/ld+json"]/text()').getall()
        for raw in scripts:
            raw = (raw or "").strip()
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue

            rating = self._find_rating_in_json(data)
            if rating:
                break

        if not rating:
            rating = response.css(
                'div[data-testid="hero-rating-bar__aggregate-rating__score"] span::text'
            ).get() or ""
            rating = rating.strip()

        if not rating:
            match = re.search(r'"ratingValue"\s*:\s*"([^"]+)"', response.text)
            if match:
                rating = match.group(1).strip()

        item["imdb_rating"] = rating or ""
        self.logger.info("IMDb рейтинг: %s", item["imdb_rating"] or "не найден")
        yield item

    def parse_wikidata(self, response: scrapy.http.Response, item: MovieItem, qid: str):
        imdb_id = ""
        try:
            data = json.loads(response.text)
        except json.JSONDecodeError:
            self.logger.info("Wikidata: не смог распарсить JSON для %s", qid)
            yield item
            return

        entity = (data.get("entities") or {}).get(qid, {})
        claims = entity.get("claims") or {}
        p345 = claims.get("P345")
        if isinstance(p345, list) and p345:
            imdb_id = (
                p345[0]
                .get("mainsnak", {})
                .get("datavalue", {})
                .get("value", "")
            )

        if imdb_id:
            item["imdb_id"] = imdb_id
            imdb_url = f"https://www.imdb.com/title/{imdb_id}/"
            self.logger.info("Wikidata нашел IMDb id: %s", imdb_id)
            yield self.build_imdb_request(imdb_url, item)
            return

        self.logger.info("Wikidata не содержит IMDb id для %s", qid)
        yield item

    def _find_rating_in_json(self, data) -> str:
        if isinstance(data, dict):
            agg = data.get("aggregateRating")
            if isinstance(agg, dict) and agg.get("ratingValue"):
                return str(agg.get("ratingValue")).strip()
            graph = data.get("@graph")
            if isinstance(graph, list):
                for node in graph:
                    rating = self._find_rating_in_json(node)
                    if rating:
                        return rating
            for value in data.values():
                rating = self._find_rating_in_json(value)
                if rating:
                    return rating
        elif isinstance(data, list):
            for item in data:
                rating = self._find_rating_in_json(item)
                if rating:
                    return rating
        return ""

    def build_imdb_request(self, imdb_url: str, item: MovieItem) -> scrapy.Request:
        return scrapy.Request(
            imdb_url,
            callback=self.parse_imdb_rating,
            cb_kwargs={"item": item},
            headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Referer": item.get("wikipedia_url") or "",
            },
            dont_filter=True,
        )
