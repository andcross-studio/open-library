import unittest

from build import project


class ProjectTest(unittest.TestCase):
    def test_keeps_edition_neutral_links_and_excludes_unsupported_fields(self):
        files = {
            "people": {"a": {"displayTitle": "Anna", "birthYear": -18, "father": ["b"], "eastons": ["e"]},
                       "b": {"displayTitle": "Phanuel"}},
            "places": {"p": {"displayTitle": "Jerusalem", "latitude": 50, "openBibleLat": 31, "openBibleLong": 35}},
            "events": {"ev": {"title": "Temple visit", "startDate": "7", "participants": ["a"], "locations": ["p"]}},
            "peopleGroups": {},
            "easton": {"e": {"termLabel": "Anna", "dictText": "A prophetess."}},
            "verses": {"v": {"osisRef": "Luke.2.36", "verseText": "Text", "people": ["a", "missing"], "event": ["ev"]}},
        }
        nodes, links, mentions, dangling = project(files)
        by_id = {n["id"]: n for n in nodes}
        self.assertNotIn("birthYear", by_id["theographic:person:a"])
        self.assertNotIn("startDate", by_id["theographic:event:ev"])
        self.assertEqual(by_id["theographic:place:p"]["coordinates"]["latitude"], 31)
        self.assertIn(("theographic:person:a", "father", "theographic:person:b"), links)
        self.assertIn(("Luke.2.36", "theographic:event:ev"), mentions)
        self.assertEqual(dangling, {"verses.people": 1})
