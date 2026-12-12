"""The Advisor tab's "what the model can do" list (fleet/hub/model_tools.py) must match what the code really allows."""
import unittest

from fleet import common as C
from fleet.hub import chat_tools as CT
from fleet.hub import model_tools as MT
from fleet.hub import tier3 as T


class Listing(unittest.TestCase):
    def setUp(self):
        self.d = MT.listing(T.PROPOSABLE, T.SETTINGS)

    def test_every_chat_tool_is_listed_and_nothing_else(self):
        self.assertEqual({x["name"] for x in self.d["look"]}, set(CT.TOOLS))

    def test_log_tools_say_operators_and_admins(self):
        who = {x["name"]: x["who"] for x in self.d["look"]}
        self.assertEqual(who["list_logs"], "operators and admins")
        self.assertEqual(who["read_log"], "operators and admins")
        self.assertEqual(who["fleet"], "everyone")

    def test_proposals_and_settings_match_the_code(self):
        self.assertEqual([x["name"] for x in self.d["propose"]], list(T.PROPOSABLE))
        self.assertEqual([x["name"] for x in self.d["settings"]], list(T.SETTINGS))
        for x in self.d["propose"]:
            self.assertEqual(x["what"], C.ACTIONS[x["name"]].label)

    def test_says_what_it_cannot_do(self):
        text = " ".join(self.d["cannot"]).lower()
        for word in ("start", "shell", "approval"):
            self.assertIn(word, text)

    def test_advisor_view_carries_it(self):
        self.assertIn("MT.listing", open(T.__file__).read())


if __name__ == "__main__":
    unittest.main()
