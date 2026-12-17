"""rules.json, the rulebook http-arena.com/mcp serves: built from the docs, every rule citable."""

import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import gen_leaderboard_data as g  # noqa: E402


def heading_ids():
    """Every doc id and the ids its headings get on the site."""
    ids = {}
    for p in g.DOCS.rglob("*.md"):
        rel = p.relative_to(g.DOCS)
        cur = "" if rel.parent.as_posix() == "." else rel.parent.as_posix()
        did = cur if p.name == "_index.md" else rel.with_suffix("").as_posix()
        # headings only: a comment line in a fenced code block is no heading
        body = re.sub(r"^```.*?^```", "", g._strip_frontmatter(p.read_text(encoding="utf-8")), flags=re.S | re.M)
        ids[did] = {g._slug(h) for h in re.findall(r"^#{1,6}\s+(.*?)\s*$", body, flags=re.M)}
    return ids


class RulebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = g.build_rulebook()

    def test_every_rule_has_one_id_that_links_to_its_heading(self):
        ids = heading_ids()
        seen = set()
        for page in self.book["pages"]:
            self.assertIn(page["scope"], g.RULE_SCOPES)
            for rule in page["rules"]:
                self.assertNotIn(rule["id"], seen)
                seen.add(rule["id"])
                path, _, anchor = rule["url"][len(g.SITE + "/docs/"):].partition("#")
                self.assertIn(path.strip("/"), ids, rule["url"])
                if anchor:
                    self.assertIn(anchor, ids[path.strip("/")], rule["url"])

    def test_the_rule_pages_cover_every_type_and_mode(self):
        scopes = {page["scope"] for page in self.book["pages"]}
        self.assertEqual(scopes, set(g.RULE_SCOPES))
        # which rules apply first, then the rules for every entry
        self.assertEqual([(p["key"], p["scope"]) for p in self.book["pages"][:2]],
                         [("implementation-rules", "all"), ("all-entries", "all")])

    def test_every_profile_states_its_rules_and_contract(self):
        self.assertEqual({p["id"] for p in self.book["profiles"]}, set(g.PROFILE_DOC))
        for profile in self.book["profiles"]:
            with self.subTest(profile=profile["id"]):
                for key in ("standard", "tuned", "engine"):
                    self.assertTrue(profile["rules"].get(key), f"no {key} rule")
                self.assertTrue(profile["implementation"].strip())
                self.assertNotIn("{{<", profile["implementation"])
                # the box is the rules; the contract does not repeat it
                self.assertNotIn("**Standard:**", profile["implementation"])

    def test_every_link_is_absolute_and_lands_on_a_page_and_heading(self):
        ids = heading_ids()
        texts = [r["markdown"] for p in self.book["pages"] for r in p["rules"]]
        profiles = self.book["profiles"] + [self.book["spec"]]
        texts += [p["implementation"] + p["validation"] + "\n".join(p["rules"].values()) for p in profiles]
        texts.append(self.book["review"]["markdown"])
        for text in texts:
            outside_code = re.sub(r"^```.*?^```", "", text, flags=re.S | re.M)
            for label, url in re.findall(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)", outside_code):
                self.assertTrue(url.startswith(("https://", "http://", "mailto:")), f"{label}: {url}")
                if url.startswith(g.SITE + "/docs/"):
                    path, _, anchor = url[len(g.SITE + "/docs/"):].partition("#")
                    self.assertIn(path.strip("/"), ids, url)
                    if anchor:
                        self.assertIn(anchor, ids[path.strip("/")], url)

    def test_the_spec_route_has_its_rules_and_contract(self):
        spec = self.book["spec"]
        self.assertTrue(spec["url"].endswith("/docs/test-profiles/compliance/implementation/"))
        for key in ("standard", "tuned", "engine", "infrastructure"):
            self.assertTrue(spec["rules"].get(key), f"no {key} rule")

    def test_links_inside_code_are_left_alone(self):
        md = g._agent_md("See `[a](b)` and ``[c](d)`` and [e](/docs/f/).", "x", "x/y", {"f"})
        self.assertIn("`[a](b)`", md)
        self.assertIn("``[c](d)``", md)
        self.assertIn("[e](https://http-arena.com/docs/f/)", md)

    def test_the_benchmark_command_is_never_served(self):
        # pr-commands.yml starts a run on the command anywhere in a comment; an agent quoting the
        # rules must never quote it. The gRPC path and the database URL hold the word, not the command.
        text = json.dumps(self.book)
        self.assertEqual(re.findall(r"(?<![\w:/.])/benchmark\b(?!\.)", text), [])

    def test_scoped_and_reference_pages(self):
        pages = {p["key"]: p for p in self.book["pages"]}
        self.assertEqual(pages["static-files"]["profiles"], ["static-tls", "static-h2", "static-h3"])
        self.assertTrue(pages["meta-json"]["index"])
        self.assertFalse(pages["all-entries"]["index"])

    def test_meta_json_fields_come_from_its_page(self):
        keys = self.book["meta"]["keys"]
        for key in ("display_name", "type", "mode", "tests", "spec", "completeness", "maintainers"):
            self.assertIn(key, keys)
        self.assertEqual(self.book["meta"]["axes"], list(g.CMP_AXES))

    def test_the_review_procedure_is_there(self):
        self.assertTrue(self.book["review"]["url"].endswith("/docs/add-framework/reviewing/"))
        self.assertIn("## Writing findings", self.book["review"]["markdown"])

    def test_sections_split_at_h2_outside_code(self):
        md = "Intro.\n\n## One\n\nText.\n\n```\n## not a heading\n```\n\n## Two: it's\n\nMore."
        rules = g._rule_sections("page", "Page", md, "https://x/docs/page/")
        self.assertEqual([r["id"] for r in rules], ["page", "page#one", "page#two-it-s"])
        self.assertIn("## not a heading", rules[1]["markdown"])

    def test_shortcodes_are_written_out_and_links_made_absolute(self):
        body = ('{{< type-rules standard="S rule" tuned="T rule" engine="E rule" >}}\n\n'
                "See [Tuned](../frameworks/tuned/#what-is-allowed) and [the API](/openapi.json).\n\n"
                "```\n[kept](as/is)\n```")
        ids = {"add-framework/implementation-rules/frameworks/tuned"}
        md = g._agent_md(body, "add-framework/implementation-rules/engine", "add-framework/implementation-rules/engine", ids)
        self.assertIn("**Standard:** S rule", md)
        self.assertIn("(https://http-arena.com/docs/add-framework/implementation-rules/frameworks/tuned/#what-is-allowed)", md)
        self.assertIn("(https://http-arena.com/openapi.json)", md)
        self.assertIn("[kept](as/is)", md)


if __name__ == "__main__":
    unittest.main()
