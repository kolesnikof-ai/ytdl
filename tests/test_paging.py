import unittest

from ytdl.paging import paginate


class PagingTests(unittest.TestCase):
    def test_pages_of_ten(self) -> None:
        items = list(range(25))
        first, page, pages = paginate(items, 0)
        second, _, _ = paginate(items, 1)
        last, last_page, _ = paginate(items, 9)
        self.assertEqual(first, list(range(10)))
        self.assertEqual(second, list(range(10, 20)))
        self.assertEqual(last, list(range(20, 25)))
        self.assertEqual((page, pages, last_page), (0, 3, 2))

    def test_empty_list_is_one_blank_page(self) -> None:
        chunk, page, pages = paginate([], 4)
        self.assertEqual((chunk, page, pages), ([], 0, 1))


if __name__ == "__main__":
    unittest.main()
