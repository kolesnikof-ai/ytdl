import unittest

from ytdl.search import highlight, normalize, rank, score_title
from ytdl.sources import Video


def video(n: int, title: str, video_id: str | None = None) -> Video:
    video_id = video_id or f"id{n}"
    return Video(n=n, id=video_id, title=title, published=None)


class SearchTests(unittest.TestCase):
    def test_empty_query_keeps_catalog_order(self) -> None:
        videos = [video(30, "Later"), video(10, "Earlier")]
        ranked = [item.id for item, _spans in rank(videos, "  ")]
        self.assertEqual(ranked, ["id30", "id10"])

    def test_russian_titles_rank_by_relevance(self) -> None:
        videos = [
            video(22, "Загадочное убийство генерала Скобелева / Уроки истории / МИНАЕВ", "skobelev"),
            video(27, "ТАМЕРЛАН: Самый жестокий завоеватель в истории человечества?", "tamerlane"),
            video(34, "Николай II: Почему империя рухнула?", "nicholas-late"),
            video(37, "Николай II: Начало правления и ошибки последнего императора", "nicholas-early"),
        ]
        self.assertEqual(rank(videos, "тамерлан")[0][0].id, "tamerlane")
        self.assertEqual(rank(videos, "скобелев")[0][0].id, "skobelev")
        nicholas = [item.id for item, _spans in rank(videos, "николай ii")]
        self.assertEqual(nicholas[0], "nicholas-late")
        self.assertNotIn("tamerlane", nicholas)

    def test_yo_casefold_and_phrase_beats_scattered_words(self) -> None:
        self.assertEqual(normalize("  Ёлка\tII "), "елка ii")
        videos = [
            video(1, "Ёлка"),
            video(2, "red blue"),
            video(3, "redblue green"),
            video(4, "r e d only"),
        ]
        self.assertEqual(rank(videos, "елка")[0][0].id, "id1")
        self.assertEqual(rank(videos, "RED BLUE")[0][0].id, "id2")
        red = [item.id for item, _spans in rank(videos, "red")]
        self.assertIn("id4", red)
        self.assertNotIn("id1", [item.id for item, _spans in rank(videos, "zzzqqq")])

    def test_phrase_earlier_in_the_title_scores_higher(self) -> None:
        early = score_title("hello", "hello world")
        late = score_title("hello", "say hello")
        self.assertIsNotNone(early)
        self.assertIsNotNone(late)
        assert early is not None and late is not None
        self.assertGreater(early[0], late[0])

    def test_highlight_uses_original_yo(self) -> None:
        parts = highlight("Ёлка", score_title("елка", "Ёлка")[1])  # type: ignore[index]
        self.assertEqual("".join(text for _style, text in parts), "Ёлка")
        self.assertTrue(any(style == "class:match" for style, _text in parts))


if __name__ == "__main__":
    unittest.main()
