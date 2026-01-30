import scrapy


class MovieItem(scrapy.Item):
    title = scrapy.Field()
    genre = scrapy.Field()
    director = scrapy.Field()
    country = scrapy.Field()
    year = scrapy.Field()
    wikipedia_url = scrapy.Field()
    imdb_id = scrapy.Field()
    imdb_rating = scrapy.Field()
