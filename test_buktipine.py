#!/usr/bin/env python3
import unittest
from pathlib import Path

from buktipine import (Document, answer_question, guard_answer, load_corpus,
                       numbers_in, search_local)

HERE = Path(__file__).parent
DOCS = load_corpus(HERE / "data" / "dokumen-sintetis.json")


def ask(q):
    return answer_question(q, search_local(DOCS, q))


class Numbers(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(numbers_in("$2,500"), {2500.0})
        self.assertEqual(numbers_in("2.500 dolar"), {2500.0})
        self.assertEqual(numbers_in("Rp300.000"), {300000.0})
        self.assertEqual(numbers_in("2,50 GB"), {2.5})
        self.assertEqual(numbers_in("1.000.000 unit"), {1000000.0})


class Guard(unittest.TestCase):
    def test_supported_number_passes(self):
        v = guard_answer("Hadiahnya 2500 dolar.", [DOCS[0]])
        self.assertEqual(v.status, "ANSWER")

    def test_unsupported_number_blocked(self):
        v = guard_answer("Hadiahnya 9999 dolar.", [DOCS[0]])
        self.assertEqual(v.status, "BLOCKED_NUMBER")
        self.assertEqual(v.unsupported_numbers, [9999.0])
        self.assertNotIn("9999", v.answer)

    def test_partial_support_blocks_whole(self):
        v = guard_answer("Pool 5000, juara pertama 7777.", [DOCS[0]])
        self.assertEqual(v.status, "BLOCKED_NUMBER")

    def test_empty_evidence_abstains(self):
        self.assertEqual(guard_answer("Apa pun 123.", []).status, "ABSTAIN_EMPTY")


class Agent(unittest.TestCase):
    def test_cited_answer(self):
        v = ask("Berapa hadiah juara pertama?")
        self.assertEqual(v.status, "ANSWER")
        self.assertIn("doc-hadiah", v.citations)
        self.assertIn("2500", v.answer)

    def test_total_pool_not_first_prize(self):
        v = ask("Berapa hadiah juara pertama?")
        self.assertNotIn("5000", v.answer)

    def test_conflict_abstains(self):
        v = ask("Berapa harga tiket masuk acara sintetis?")
        self.assertEqual(v.status, "ABSTAIN_CONFLICT")
        self.assertEqual(set(v.citations), {"doc-konflik-a", "doc-konflik-b"})

    def test_unknown_abstains(self):
        self.assertEqual(ask("Siapa presiden planet Mars?").status, "ABSTAIN_EMPTY")

    def test_missing_rank_abstains(self):
        self.assertEqual(ask("Berapa hadiah juara ketiga?").status, "ABSTAIN_EMPTY")

    def test_no_key_in_code(self):
        src = (HERE / "buktipine.py").read_text()
        self.assertNotIn("Api-Key", src)
        self.assertNotIn("PINECONE_API_KEY", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
