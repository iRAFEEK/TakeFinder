import unittest

from search import search


class SearchReviewRegressions(unittest.TestCase):
    def test_not_only_is_still_positive_with_extra_whitespace(self):
        plain = {"visual": "desk", "speech": ""}
        exact = {"visual": "desk only notebook", "speech": "not only a notebook"}
        self.assertEqual(search("desk, not  only a notebook", [plain, exact]), [exact, plain])

    def test_quoted_negation_is_speech_and_outer_exclusion_is_visual(self):
        notebook = {"visual": "red notebook", "speech": "not ready"}
        desk = {"visual": "desk", "speech": "not ready, bring the red notebook"}
        self.assertEqual(search('Find "not\nready" without the red notebook',
                                [notebook, desk]), [desk])


if __name__ == "__main__":
    unittest.main()
